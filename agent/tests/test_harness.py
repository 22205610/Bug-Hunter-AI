"""The evaluation run (FR-33): configurations on the buggy and the clean shop, reports kept per
run, results written after every run, cancellation, and the misuse it refuses."""

import json
from pathlib import Path

import pytest

from bughunter_agent import harness
from bughunter_agent.llm.fake import ScriptedProvider
from bughunter_agent.loop import AgentLoop, RunResult
from bughunter_agent.models import RunStatus
from bughunter_agent.sinks import EventCancel
from tests.helpers import TRUTH, Tour

RANDOM = harness.CONFIGS["random"]
AI = harness.CONFIGS["ai-no-judges"]


def test_configurations() -> None:
    assert list(harness.CONFIGS) == ["ai", "ai-visual", "ai-no-judges", "random"]
    assert not RANDOM.llm
    assert not RANDOM.logic_judge
    assert harness.CONFIGS["ai"].logic_judge
    assert not harness.CONFIGS["ai"].visual_judge
    assert harness.CONFIGS["ai-visual"].visual_judge


def test_truth_version(tmp_path: Path) -> None:
    assert harness.truth_version(TRUTH) == json.loads(TRUTH.read_text())["version"]
    (tmp_path / "t.json").write_text('{"bugs": []}')
    assert harness.truth_version(tmp_path / "t.json") == "?"


async def test_llm_configurations_need_a_provider(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="LLM provider is needed"):
        await harness.evaluate(
            target="http://x.test", truth_path=TRUTH, configs=[AI], runs=1, steps=1,
            minutes=1, seed=1, out_dir=tmp_path, llm=None,
        )  # fmt: skip


async def test_clean_runs_need_a_clean_target(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="clean target"):
        await harness.evaluate(
            target="http://x.test", truth_path=TRUTH, configs=[RANDOM], runs=1, steps=1,
            minutes=1, seed=1, out_dir=tmp_path, llm=None, clean_runs=1,
        )  # fmt: skip


async def test_random_baseline_on_both_shops(shop: str, clean_shop: str, tmp_path: Path) -> None:
    said: list[str] = []
    outcome = await harness.evaluate(
        target=shop, truth_path=TRUTH, configs=[RANDOM], runs=2, steps=4, minutes=1,
        seed=7, out_dir=tmp_path, llm=None, clean_target=clean_shop, clean_runs=1,
        say=said.append,
    )  # fmt: skip
    records = outcome["records"]
    assert [(r.target, r.run) for r in records] == [("buggy", 1), ("buggy", 2), ("clean", 1)]
    assert all(r.llm_calls == 0 for r in records)  # the baseline costs no LLM calls
    dirs = ["random/buggy-01", "random/buggy-02", "random/clean-01"]
    assert [r.report_dir for r in records] == dirs
    for r in records:
        assert (tmp_path / r.report_dir / "report.json").is_file()
    assert said[0] == "[1/3] random on the buggy shop, run 1..."
    assert any("false positive(s)" in line for line in said)

    (summary,) = outcome["summaries"]
    assert summary.config == "random"
    assert summary.runs == 2
    assert summary.clean_runs == 1
    assert outcome["meta"]["llm"] is None
    assert outcome["meta"]["truth_version"] == harness.truth_version(TRUTH)

    data = json.loads(outcome["paths"]["results.json"].read_text())
    assert len(data["runs"]) == 3
    assert data["meta"]["seed"] == 7
    assert "# Bug Hunter evaluation" in outcome["paths"]["summary.md"].read_text()
    assert "<svg" in outcome["paths"]["summary.html"].read_text()


async def test_the_same_seed_repeats_the_random_run(shop: str, tmp_path: Path) -> None:
    async def actions(out: Path) -> list[str]:
        outcome = await harness.evaluate(
            target=shop, truth_path=TRUTH, configs=[RANDOM], runs=1, steps=4, minutes=1,
            seed=3, out_dir=out, llm=None, say=lambda _: None,
        )  # fmt: skip
        report = json.loads((out / outcome["records"][0].report_dir / "report.json").read_text())
        return [s["action"]["type"] for s in report["steps"]]

    assert await actions(tmp_path / "a") == await actions(tmp_path / "b")


async def test_an_ai_configuration_uses_the_llm(shop: str, tmp_path: Path) -> None:
    llm = ScriptedProvider(then=Tour([("go", "/products/4")]))
    outcome = await harness.evaluate(
        target=shop, truth_path=TRUTH, configs=[AI], runs=1, steps=5, minutes=1,
        seed=1, out_dir=tmp_path, llm=llm, say=lambda _: None,
    )  # fmt: skip
    (record,) = outcome["records"]
    assert record.config == "ai-no-judges"
    assert record.llm_calls == 2  # one move, then "finish"
    assert "NET-2" in record.score.found  # HTTP 500 on /products/4
    assert outcome["meta"]["llm"] == "scripted"


async def test_a_cancelled_evaluation_keeps_nothing_running(tmp_path: Path) -> None:
    cancel = EventCancel()
    cancel.cancel()
    said: list[str] = []
    outcome = await harness.evaluate(
        target="http://x.test", truth_path=TRUTH, configs=[RANDOM], runs=3, steps=1,
        minutes=1, seed=1, out_dir=tmp_path, llm=None, say=said.append, cancel=cancel,
    )  # fmt: skip
    assert outcome["records"] == []
    assert said == ["Evaluation cancelled; results so far are kept."]
    assert outcome["summaries"][0].recall is None


def failing_loops(monkeypatch: pytest.MonkeyPatch, failures: int) -> list[int]:
    """Make the first ``failures`` runs fail before their first step, as when the browser does
    not start; return the step count of every run."""
    real_run = AgentLoop.run
    runs: list[int] = []

    async def run(self: AgentLoop) -> RunResult:
        result = await real_run(self)
        if len(runs) < failures:
            result.status = RunStatus.FAILED
            result.message = "browser error: launch timed out"
            result.steps.clear()
        runs.append(len(result.steps))
        return result

    monkeypatch.setattr(AgentLoop, "run", run)
    return runs


async def test_a_run_that_fails_at_start_is_retried(
    clean_shop: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runs = failing_loops(monkeypatch, failures=1)
    said: list[str] = []
    outcome = await harness.evaluate(
        target=clean_shop, truth_path=TRUTH, configs=[RANDOM], runs=1, steps=2, minutes=1,
        seed=1, out_dir=tmp_path, llm=None, say=said.append,
    )  # fmt: skip
    assert len(runs) == 2
    assert "    failed before the first step (browser error: launch timed out); retrying..." in said
    (record,) = outcome["records"]
    assert record.status == "completed"
    assert outcome["summaries"][0].failed_runs == 0


async def test_a_run_that_keeps_failing_is_recorded_as_failed(
    clean_shop: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runs = failing_loops(monkeypatch, failures=99)
    outcome = await harness.evaluate(
        target=clean_shop, truth_path=TRUTH, configs=[RANDOM], runs=1, steps=2, minutes=1,
        seed=1, out_dir=tmp_path, llm=None, say=lambda _: None,
    )  # fmt: skip
    assert len(runs) == 1 + harness.RETRIES
    (summary,) = outcome["summaries"]
    assert summary.failed_runs == 1
    assert summary.runs == 0
    assert summary.recall is None  # a failed run says nothing about detection


async def test_rescore_rewrites_the_summaries_from_the_stored_runs(
    shop: str, tmp_path: Path
) -> None:
    first = await harness.evaluate(
        target=shop, truth_path=TRUTH, configs=[RANDOM], runs=1, steps=2, minutes=1,
        seed=1, out_dir=tmp_path, llm=None, say=lambda _: None,
    )  # fmt: skip
    (tmp_path / "summary.md").unlink()
    again = harness.rescore(tmp_path)
    assert again["records"] == first["records"]
    assert again["summaries"] == first["summaries"]
    assert (tmp_path / "summary.md").is_file()
