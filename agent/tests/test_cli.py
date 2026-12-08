"""``bughunter scan``: arguments, exit codes, reports on disk, Ctrl-C, settings (FR-36, US-32)."""

import io
import json
import os
import signal
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from bughunter_agent import cli, providers
from bughunter_agent.llm.base import LLMRequest, ProviderUnavailableError
from bughunter_agent.llm.chain import ProviderChain
from bughunter_agent.llm.fake import ScriptedProvider
from bughunter_agent.loop import RunConfig, RunResult
from bughunter_agent.models import BugCategory, BugRecord, RunStatus, Severity
from tests.helpers import TRUTH, Move, Tour

ENV_KEYS = (
    "LLM_PROVIDER",
    "GEMINI_RPM",
    "LLM_FALLBACK_PROVIDERS",
    "GEMINI_API_KEY",
    "GEMINI_MODEL",
    "OLLAMA_BASE_URL",
    "OLLAMA_MODEL",
    "OLLAMA_NUM_CTX",
)


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Tests must not see the developer's real LLM settings, and .env loading is undone."""
    for key in ENV_KEYS:
        monkeypatch.setenv(key, "x")
        monkeypatch.delenv(key)


def scripted(monkeypatch: pytest.MonkeyPatch, llm: ScriptedProvider) -> list[Any]:
    """Make the CLI use ``llm``; return the settings it asked for."""
    seen: list[Any] = []

    def build(settings: providers.LLMSettings, **_: Any) -> tuple[ProviderChain, list[str]]:
        seen.append(settings)
        return ProviderChain([llm]), ["gemini skipped: GEMINI_API_KEY is not set"]

    monkeypatch.setattr(providers, "build_chain", build)
    return seen


def run(*argv: str) -> tuple[int, str]:
    out = io.StringIO()
    code = cli.main(list(argv), stdout=out)
    return code, out.getvalue()


def tour(*moves: Move, then: str = "finish") -> ScriptedProvider:
    return ScriptedProvider(then=Tour(list(moves), then))


# --------------------------------------------------------------------------- arguments


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        (["scan", "shop.test"], "is not an http(s) URL"),
        (["scan", "ftp://shop.test"], "is not an http(s) URL"),
        (["scan", "http://shop.test", "--steps", "0"], "must be at least 1"),
        (["scan", "http://shop.test", "--minutes", "-1"], "must be greater than 0"),
        (["scan", "http://shop.test", "--categories", "console,typo"], "choose from"),
        (["scan", "http://shop.test", "--categories", ","], "at least one category"),
        (["scan", "http://shop.test", "--deny-list", "("], "invalid regular expression"),
        (["scan", "http://shop.test", "--report", "r.pdf"], "must end in .json, .md, .html"),
        (["scan", "http://shop.test", "--provider", "openai"], "invalid choice"),
        (["scan", "http://shop.test", "--visual-judge", "--no-judges"], "not allowed with"),
        ([], "required: command"),
    ],
)
def test_bad_arguments_exit_with_2(
    argv: list[str], message: str, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as exc:
        cli.main(argv)
    assert exc.value.code == 2
    assert message in capsys.readouterr().err


def test_defaults() -> None:
    args = cli.parser().parse_args(["scan", "http://shop.test"])
    assert (args.steps, args.minutes, args.fail_on) == (30, 5.0, "critical")
    assert args.categories == tuple(BugCategory)
    assert not args.no_judges
    assert not args.visual_judge
    assert not args.headed


def test_default_out_dir_is_named_after_host_and_time() -> None:
    when = datetime(2026, 12, 5, 9, 30, 1, tzinfo=UTC)
    assert cli.default_out_dir("http://127.0.0.1:8080/x", when) == Path(
        "reports/127.0.0.1-8080-20261205-093001"
    )


def result_with(status: RunStatus, *severities: Severity) -> RunResult:
    bugs = [
        BugRecord(
            fingerprint=str(i),
            category=BugCategory.NETWORK,
            severity=s,
            title="t",
            description="d",
            url="http://shop.test",
            detector="x",
            confidence=1.0,
            evidence={},
            reproduction_steps=[],
            first_step=1,
        )
        for i, s in enumerate(severities)
    ]
    return RunResult(status, None, RunConfig(base_url="http://shop.test"), bugs=bugs)


@pytest.mark.parametrize(
    ("status", "severities", "fail_on", "code"),
    [
        (RunStatus.COMPLETED, (), "critical", 0),
        (RunStatus.COMPLETED, (Severity.HIGH,), "critical", 0),
        (RunStatus.COMPLETED, (Severity.HIGH,), "high", 1),
        (RunStatus.TIMED_OUT, (Severity.CRITICAL,), "critical", 1),
        (RunStatus.COMPLETED, (Severity.CRITICAL,), "never", 0),
        (RunStatus.COMPLETED, (Severity.LOW,), "low", 1),
        (RunStatus.FAILED, (Severity.CRITICAL,), "critical", 3),
        (RunStatus.CANCELLED, (), "critical", 130),
    ],
)
def test_exit_codes(
    status: RunStatus, severities: tuple[Severity, ...], fail_on: str, code: int
) -> None:
    assert cli.exit_code(result_with(status, *severities), fail_on) == code


# --------------------------------------------------------------------------- scans


def test_scan_of_the_buggy_shop_writes_reports_and_fails_on_critical(
    shop: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scripted(monkeypatch, tour(("go", "/products/4")))
    out = tmp_path / "run"
    extra = tmp_path / "ci" / "summary.md"
    code, text = run(
        "scan", shop, "--no-judges", "--out", str(out), "--report", str(extra),
        "--env-file", str(tmp_path / "none.env"),
    )  # fmt: skip
    assert code == cli.EXIT_BUGS  # NET-2 is critical
    assert "note: gemini skipped: GEMINI_API_KEY is not set" in text
    assert f"Scanning {shop} with scripted (up to 30 steps, 5 min)" in text
    assert "step  1 success" in text
    assert "BUG [critical/network] Page returns HTTP 500: GET /products/4" in text
    assert "Run completed: the agent finished" in text
    assert f"Reports: {out / 'report.html'}" in text
    data = json.loads((out / "report.json").read_text())
    assert data["run"]["status"] == "completed"
    assert data["run"]["llm"] == "scripted"
    assert data["run"]["config"]["logic_judge"] is False
    assert data["run"]["config"]["visual_judge"] is False
    assert data["summary"]["by_severity"]["critical"] == 1
    assert all((out / b["screenshot"]).is_file() for b in data["bugs"] if b["screenshot"])
    assert extra.read_text() == (out / "report.md").read_text()


def test_scan_of_the_clean_shop_passes_quietly(
    clean_shop: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scripted(monkeypatch, tour(("click", "Deals")))
    code, text = run(
        "scan", clean_shop, "-q", "--no-judges", "--steps", "5", "--minutes", "1",
        "--categories", "console,network", "--fail-on", "low", "--out", str(tmp_path),
    )  # fmt: skip
    assert code == cli.EXIT_OK
    assert "step  1" not in text  # quiet: no per-step log, only the summary
    assert "0 bug(s) in 2 steps" in text
    data = json.loads((tmp_path / "report.json").read_text())
    assert data["run"]["config"]["detectors"] == ["console", "network"]
    assert data["run"]["config"]["max_steps"] == 5
    assert data["run"]["config"]["max_duration_s"] == 60


def test_scan_reports_a_failed_run_with_3(
    clean_shop: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scripted(monkeypatch, ScriptedProvider(then=ProviderUnavailableError("down")))
    code, text = run("scan", clean_shop, "-q", "--no-judges", "--out", str(tmp_path))
    assert code == cli.EXIT_FAILED
    assert "Run failed: no LLM available" in text
    assert (tmp_path / "report.html").is_file()  # partial results are still written


def test_ctrl_c_stops_after_the_current_step(
    clean_shop: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    moves = Tour([("click", "Deals")], then="scroll")

    def interrupt_then_move(request: LLMRequest) -> str:
        os.kill(os.getpid(), signal.SIGINT)  # as if the user pressed Ctrl-C now
        return moves(request)

    scripted(monkeypatch, ScriptedProvider(then=interrupt_then_move))
    code, text = run("scan", clean_shop, "--no-judges", "--out", str(tmp_path))
    assert code == cli.EXIT_CANCELLED
    assert "Stopping after the current step" in text
    assert "Run cancelled: cancelled by the user" in text
    assert "0 bug(s) in 2 steps" in text  # the step in progress was finished and kept
    assert (tmp_path / "report.json").is_file()


def test_settings_come_from_env_file_and_flags(
    clean_shop: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env_file = tmp_path / "test.env"
    env_file.write_text("LLM_PROVIDER=ollama\nOLLAMA_MODEL=llava:7b\nGEMINI_MODEL=g-1\n")
    seen = scripted(monkeypatch, tour())
    run(
        "scan", clean_shop, "-q", "--no-judges", "--env-file", str(env_file),
        "--provider", "gemini", "--fallback", "none", "--out", str(tmp_path / "r"),
    )  # fmt: skip
    settings = seen[0]
    assert settings.order == ["gemini"]  # flags beat the file
    assert settings.ollama_model == "llava:7b"
    assert settings.gemini_model == "g-1"


def test_unusable_settings_exit_with_2(clean_shop: str, tmp_path: Path) -> None:
    code, text = run(
        "scan", clean_shop, "--provider", "gemini", "--fallback", "none",
        "--env-file", str(tmp_path / "none.env"),
    )  # fmt: skip
    assert code == cli.EXIT_USAGE
    assert "error: no usable LLM provider: gemini skipped: GEMINI_API_KEY is not set" in text


def test_python_dash_m_entry_point() -> None:
    done = subprocess.run(
        [sys.executable, "-m", "bughunter_agent", "scan", "--help"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0
    assert "usage: bughunter scan" in done.stdout
    assert "--fail-on" in done.stdout


def test_visual_judge_is_opt_in(
    clean_shop: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scripted(monkeypatch, tour())
    run("scan", clean_shop, "-q", "--visual-judge", "--out", str(tmp_path))
    config = json.loads((tmp_path / "report.json").read_text())["run"]["config"]
    assert config["visual_judge"] is True
    assert config["logic_judge"] is True


# --------------------------------------------------------------------------- evaluate


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        (["evaluate", "--runs", "0"], "must be at least 1"),
        (["evaluate", "--clean-runs", "-1"], "must be 0 or more"),
        (["evaluate", "--config", "best"], "invalid choice"),
        (["evaluate", "--target", "localhost"], "is not an http(s) URL"),
    ],
)
def test_bad_evaluate_arguments_exit_with_2(
    argv: list[str], message: str, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as exit_info:
        cli.main(argv)
    assert exit_info.value.code == cli.EXIT_USAGE
    assert message in capsys.readouterr().err


def test_evaluate_defaults() -> None:
    args = cli.parser().parse_args(["evaluate"])
    assert args.target == "http://localhost:8080"
    assert args.truth == Path("demo-site/planted_bugs.json")
    assert args.configs is None  # ai and random
    assert (args.runs, args.steps, args.minutes, args.seed) == (3, 30, 5.0, 1)
    assert (args.clean_target, args.clean_runs) == (None, 0)


@pytest.mark.parametrize(
    ("extra", "message"),
    [
        (["--truth", "missing.json"], "error: ground truth missing.json not found"),
        (["--truth", str(TRUTH), "--clean-runs", "1"], "error: --clean-runs needs --clean-target"),
    ],
)
def test_evaluate_refuses_what_cannot_work(extra: list[str], message: str) -> None:
    code, text = run("evaluate", "--config", "random", *extra)
    assert code == cli.EXIT_USAGE
    assert message in text


def test_evaluate_without_a_usable_llm_exits_with_2(tmp_path: Path) -> None:
    code, text = run(
        "evaluate", "--truth", str(TRUTH), "--provider", "gemini", "--fallback", "none",
        "--env-file", str(tmp_path / "none.env"), "--out", str(tmp_path / "e"),
    )  # fmt: skip
    assert code == cli.EXIT_USAGE
    assert "no usable LLM provider" in text
    assert not (tmp_path / "e").exists()


def test_evaluate_compares_ai_and_random(
    shop: str, clean_shop: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scripted(monkeypatch, tour(("go", "/products/4")))
    code, text = run(
        "evaluate", "--target", shop, "--truth", str(TRUTH), "--config", "ai-no-judges",
        "--config", "random", "--config", "random", "--runs", "1", "--steps", "3",
        "--minutes", "1", "--clean-target", clean_shop, "--clean-runs", "1",
        "--env-file", str(tmp_path / "none.env"), "--out", str(tmp_path),
    )  # fmt: skip
    assert code == cli.EXIT_OK
    assert f"Evaluating ai-no-judges, random on {shop}: 1 run(s) each" in text
    assert "LLM scripted" in text
    assert "[4/4] random on the clean shop, run 1..." in text
    assert "ai-no-judges: recall " in text
    assert "random: recall " in text
    assert f"Results: {tmp_path / 'summary.html'}" in text
    data = json.loads((tmp_path / "results.json").read_text())
    assert [s["config"] for s in data["summaries"]] == ["ai-no-judges", "random"]
    assert len(data["runs"]) == 4


def test_ctrl_c_stops_the_evaluation_and_keeps_results(
    clean_shop: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def interrupt(request: LLMRequest) -> str:
        os.kill(os.getpid(), signal.SIGINT)
        return Tour([], then="scroll")(request)

    scripted(monkeypatch, ScriptedProvider(then=interrupt))
    code, text = run(
        "evaluate", "--target", clean_shop, "--truth", str(TRUTH), "--config", "ai-no-judges",
        "--runs", "3", "--env-file", str(tmp_path / "none.env"), "--out", str(tmp_path),
    )  # fmt: skip
    assert code == cli.EXIT_CANCELLED
    assert "Stopping the evaluation" in text
    assert "Evaluation cancelled; results so far are kept." in text
    assert len(json.loads((tmp_path / "results.json").read_text())["runs"]) == 1


def test_rescore_runs_nothing_and_rewrites_the_summaries(clean_shop: str, tmp_path: Path) -> None:
    code, _ = run(
        "evaluate", "--target", clean_shop, "--truth", str(TRUTH), "--config", "random",
        "--runs", "1", "--steps", "2", "--minutes", "1", "--out", str(tmp_path),
    )  # fmt: skip
    assert code == cli.EXIT_OK
    (tmp_path / "summary.html").unlink()
    code, text = run("evaluate", "--rescore", str(tmp_path))
    assert code == cli.EXIT_OK
    assert "random: recall " in text
    assert "on the" not in text  # no run was started
    assert (tmp_path / "summary.html").is_file()


def test_rescore_needs_a_finished_evaluation(tmp_path: Path) -> None:
    code, text = run("evaluate", "--rescore", str(tmp_path))
    assert code == cli.EXIT_USAGE
    assert "results.json not found" in text


def test_a_bad_request_limit_exits_with_2(
    clean_shop: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GEMINI_RPM", "fast")
    code, text = run("scan", clean_shop, "--env-file", str(tmp_path / "none.env"))
    assert code == cli.EXIT_USAGE
    assert "error: GEMINI_RPM must be a number, not 'fast'" in text
