"""Run the evaluation (FR-33): every configuration N times on the buggy shop (and optionally
on the clean shop), each run's full report kept, results rewritten after every run so a long
evaluation that stops early still has its numbers."""

import asyncio
import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from bughunter_agent import report
from bughunter_agent.baseline import RandomProvider
from bughunter_agent.eval_html import summary_html
from bughunter_agent.evaluation import (
    ConfigSummary,
    PlantedBug,
    RunRecord,
    load_truth,
    records_from_json,
    results_json,
    score,
    summarise,
    summary_markdown,
)
from bughunter_agent.llm.base import LLMProvider
from bughunter_agent.loop import AgentLoop, RunConfig, RunResult
from bughunter_agent.models import RunStatus
from bughunter_agent.sinks import CancelToken, NeverCancel

RETRIES = 2  # a run that fails before its first step (browser or LLM unavailable) is retried


@dataclass(frozen=True)
class EvalConfig:
    name: str
    description: str
    llm: bool  # False: the random-click baseline chooses the actions
    visual_judge: bool = False
    logic_judge: bool = True


CONFIGS = {
    c.name: c
    for c in (
        EvalConfig("ai", "LLM chooses actions; detectors and the logic judge", llm=True),
        EvalConfig("ai-visual", "as ai, plus the LLM visual judge", llm=True, visual_judge=True),
        EvalConfig(
            "ai-no-judges",
            "LLM chooses actions; deterministic detectors only",
            llm=True,
            logic_judge=False,
        ),
        EvalConfig(
            "random",
            "random clicks and edge-case values; deterministic detectors only",
            llm=False,
            logic_judge=False,
        ),
    )
}


def truth_version(path: Path) -> str:
    return str(json.loads(path.read_text(encoding="utf-8")).get("version", "?"))


async def evaluate(
    *,
    target: str,
    truth_path: Path,
    configs: Sequence[EvalConfig],
    runs: int,
    steps: int,
    minutes: float,
    seed: int,
    out_dir: Path,
    llm: LLMProvider | None,
    clean_target: str | None = None,
    clean_runs: int = 0,
    say: Callable[[str], None] = print,
    cancel: CancelToken | None = None,
) -> dict[str, Any]:
    """Run the evaluation and write results.json, summary.md and summary.html into ``out_dir``.
    Returns the paths and summaries. ``llm`` is needed for configurations with ``llm=True``."""
    if any(c.llm for c in configs) and llm is None:
        raise ValueError("an LLM provider is needed for the configurations that use one")
    if clean_runs and not clean_target:
        raise ValueError("clean runs need a clean target")
    token = cancel or NeverCancel()
    truth = await asyncio.to_thread(load_truth, truth_path)
    version = await asyncio.to_thread(truth_version, truth_path)
    meta = {
        "target": target,
        "clean_target": clean_target,
        "truth": str(truth_path),
        "truth_version": version,
        "runs": runs,
        "clean_runs": clean_runs,
        "steps": steps,
        "minutes": minutes,
        "seed": seed,
        "configs": {c.name: c.description for c in configs},
        "llm": getattr(llm, "name", None),
        "started_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    records: list[RunRecord] = []
    plan = [
        (config, shop, url, i)
        for config in configs
        for shop, url, count in (("buggy", target, runs), ("clean", clean_target, clean_runs))
        for i in range(1, count + 1)
        if url
    ]
    paths = {name: out_dir / name for name in ("results.json", "summary.md", "summary.html")}
    for n, (config, shop, url, i) in enumerate(plan, 1):
        if await token.is_cancelled():
            say("Evaluation cancelled; results so far are kept.")
            break
        provider: LLMProvider = (
            llm if config.llm and llm is not None else RandomProvider(f"{seed}/{shop}/{i}")
        )
        run_config = RunConfig(
            base_url=url,
            max_steps=steps,
            max_duration_s=minutes * 60,
            visual_judge=config.visual_judge,
            logic_judge=config.logic_judge,
        )
        say(f"[{n}/{len(plan)}] {config.name} on the {shop} shop, run {i}...")
        result = await AgentLoop(run_config, provider, cancel=token).run()
        for _ in range(RETRIES):
            if not failed_at_start(result) or await token.is_cancelled():
                break
            say(f"    failed before the first step ({result.message}); retrying...")
            result = await AgentLoop(run_config, provider, cancel=token).run()
        relative = f"{config.name}/{shop}-{i:02d}"
        await asyncio.to_thread(report.write, result, out_dir / relative)
        bugs = report.build(result)["bugs"]
        run_score = score(bugs, truth if shop == "buggy" else [])
        records.append(
            RunRecord(
                config=config.name,
                run=i,
                target=shop,
                status=result.status.value,
                duration_s=result.stats.duration_s,
                steps=len(result.steps),
                llm_calls=result.stats.llm_calls + result.stats.judge_calls if config.llm else 0,
                score=run_score,
                report_dir=relative,
            )
        )
        found = ", ".join(run_score.found) or "nothing planted"
        say(
            f"    {result.status.value} in {result.stats.duration_s:.0f} s: "
            f"{run_score.reported} reported, found {found}, "
            f"{len(run_score.false_positives)} false positive(s)"
        )
        summaries = [summarise(c.name, records, truth) for c in configs]
        await asyncio.to_thread(write_outputs, paths, meta, truth, records, summaries)
    summaries = [summarise(c.name, records, truth) for c in configs]
    return {"paths": paths, "summaries": summaries, "records": records, "meta": meta}


def rescore(out_dir: Path) -> dict[str, Any]:
    """Summarise a finished evaluation again from its ``results.json`` with the current scoring
    rules, and rewrite its summaries; the runs themselves are not repeated."""
    paths = {name: out_dir / name for name in ("results.json", "summary.md", "summary.html")}
    data = json.loads(paths["results.json"].read_text(encoding="utf-8"))
    meta = data["meta"]
    truth = load_truth(Path(meta["truth"]))
    records = records_from_json(data)
    summaries = [summarise(name, records, truth) for name in meta["configs"]]
    write_outputs(paths, meta, truth, records, summaries)
    return {"paths": paths, "summaries": summaries, "records": records, "meta": meta}


def failed_at_start(result: RunResult) -> bool:
    return result.status is RunStatus.FAILED and not result.steps


def write_outputs(
    paths: dict[str, Path],
    meta: dict[str, Any],
    truth: Sequence[PlantedBug],
    records: Sequence[RunRecord],
    summaries: Sequence[ConfigSummary],
) -> None:
    next(iter(paths.values())).parent.mkdir(parents=True, exist_ok=True)
    paths["results.json"].write_text(results_json(meta, truth, records, summaries), "utf-8")
    paths["summary.md"].write_text(summary_markdown(meta, truth, records, summaries), "utf-8")
    paths["summary.html"].write_text(summary_html(meta, truth, records, summaries), "utf-8")
