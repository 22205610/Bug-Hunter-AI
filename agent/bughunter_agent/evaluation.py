"""Evaluation harness (FR-33, US-29, NFR-1, NFR-7, NFR-19): run configurations of the agent
several times against the demo shop, match the reported bugs with the planted ones and
compute recall, precision, false alarms, time and LLM calls, overall, per category and for
the holdout bugs separately.

Matching (``planted_bugs.json``, ``match``): a reported bug is a planted bug when its
category is one of ``categories``, one of its paths (the page, or the request, image or
script it is about) matches ``path_regex``, and, if ``keywords`` are given, one of them
appears in its title or description. A report that matches no planted bug is a false
positive; a second report of an already found bug is a duplicate (still a true positive).

A run that failed before its first step (no browser, no LLM) measures the environment, not
detection: it is left out of recall, precision and time. A run that failed part-way is scored
on what it found before it stopped, which can only count against it. Both are counted under
``failed_runs``."""

import json
import re
import statistics
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

CATEGORIES = ("console", "network", "performance", "visual", "validation")
TIME_LIMIT_S = 300.0  # NFR-1: 30 steps in at most 5 minutes
FAILED = "failed"
EVIDENCE_URL_KEYS = ("request_url", "src", "source", "linked_from")


# --------------------------------------------------------------------------- truth


@dataclass(frozen=True)
class PlantedBug:
    id: str
    title: str
    category: str
    holdout: bool
    categories: tuple[str, ...]
    path_regex: str
    keywords: tuple[str, ...] = ()

    def matches(self, report: Mapping[str, Any]) -> bool:
        if report["category"] not in self.categories:
            return False
        pattern = re.compile(self.path_regex)
        if not any(pattern.search(path) for path in report_paths(report)):
            return False
        if not self.keywords:
            return True
        text = f"{report['title']} {report['description']}".lower()
        return any(k.lower() in text for k in self.keywords)


def load_truth(path: Path) -> list[PlantedBug]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return [
        PlantedBug(
            id=b["id"],
            title=b["title"],
            category=b["category"],
            holdout=b["holdout"],
            categories=tuple(b["match"]["categories"]),
            path_regex=b["match"]["path_regex"],
            keywords=tuple(b["match"].get("keywords", ())),
        )
        for b in data["bugs"]
    ]


def report_paths(report: Mapping[str, Any]) -> list[str]:
    """The page of a reported bug and the URLs its evidence is about, as paths."""
    evidence = report.get("evidence") or {}
    urls = [report["url"], *(evidence.get(k) for k in EVIDENCE_URL_KEYS)]
    return [urlparse(u).path or "/" for u in urls if isinstance(u, str) and u]


# --------------------------------------------------------------------------- one run


@dataclass
class RunScore:
    reported: int = 0
    found: list[str] = field(default_factory=list)  # planted IDs, in order of first report
    true_positives: int = 0  # reports that match a planted bug (duplicates included)
    duplicates: int = 0
    false_positives: list[str] = field(default_factory=list)  # titles of unmatched reports

    def recall(self, truth: Sequence[PlantedBug], holdout: bool | None = None) -> float:
        pool = [b.id for b in truth if holdout is None or b.holdout is holdout]
        return sum(i in self.found for i in pool) / len(pool) if pool else 0.0

    @property
    def precision(self) -> float | None:
        return self.true_positives / self.reported if self.reported else None


def score(reports: Sequence[Mapping[str, Any]], truth: Sequence[PlantedBug]) -> RunScore:
    result = RunScore(reported=len(reports))
    for report in reports:
        ids = [b.id for b in truth if b.matches(report)]
        if not ids:
            result.false_positives.append(report["title"])
            continue
        result.true_positives += 1
        new = [i for i in ids if i not in result.found]
        if new:
            result.found += new
        else:
            result.duplicates += 1
    return result


@dataclass
class RunRecord:
    config: str
    run: int
    target: str  # "buggy" or "clean"
    status: str
    duration_s: float
    steps: int
    llm_calls: int
    score: RunScore
    report_dir: str = ""


# --------------------------------------------------------------------------- aggregate


def empty_failure(record: RunRecord) -> bool:
    """The run failed before its first step, so it says nothing about detection."""
    return record.status == FAILED and record.steps == 0


def mean(values: Sequence[float]) -> float | None:
    return statistics.fmean(values) if values else None


def stdev(values: Sequence[float]) -> float | None:
    return statistics.stdev(values) if len(values) >= 2 else None


@dataclass
class ConfigSummary:
    config: str
    runs: int  # scored runs on the buggy shop (failed runs left out)
    recall: float | None
    recall_stdev: float | None
    recall_seen: float | None  # bugs that were known while tuning
    recall_holdout: float | None
    precision: float | None  # all true-positive reports / all reports
    false_positives_per_run: float | None
    duplicates_per_run: float | None
    clean_runs: int
    false_alarms_per_clean_run: float | None
    duration_s: float | None
    within_time_limit: float | None  # share of runs finishing in <= TIME_LIMIT_S
    llm_calls: float | None
    by_category: dict[str, float]  # mean recall per category
    detection_rate: dict[str, float]  # planted ID -> share of runs that found it
    statuses: dict[str, int]
    failed_runs: int = 0  # on either shop


def summarise(
    config: str, records: Sequence[RunRecord], truth: Sequence[PlantedBug]
) -> ConfigSummary:
    own = [r for r in records if r.config == config]
    scored = [r for r in own if not empty_failure(r)]
    buggy = [r for r in scored if r.target == "buggy"]
    clean = [r for r in scored if r.target == "clean"]
    recalls = [r.score.recall(truth) for r in buggy]
    reported = sum(r.score.reported for r in buggy)
    statuses: dict[str, int] = {}
    for r in own:
        statuses[r.status] = statuses.get(r.status, 0) + 1
    by_category = {}
    for category in CATEGORIES:
        planted = [b for b in truth if b.category == category]
        if planted and buggy:
            by_category[category] = statistics.fmean(
                sum(b.id in r.score.found for b in planted) / len(planted) for r in buggy
            )
    return ConfigSummary(
        config=config,
        runs=len(buggy),
        recall=mean(recalls),
        recall_stdev=stdev(recalls),
        recall_seen=mean([r.score.recall(truth, holdout=False) for r in buggy]),
        recall_holdout=mean([r.score.recall(truth, holdout=True) for r in buggy]),
        precision=(sum(r.score.true_positives for r in buggy) / reported) if reported else None,
        false_positives_per_run=mean([float(len(r.score.false_positives)) for r in buggy]),
        duplicates_per_run=mean([float(r.score.duplicates) for r in buggy]),
        clean_runs=len(clean),
        false_alarms_per_clean_run=mean([float(r.score.reported) for r in clean]),
        duration_s=mean([r.duration_s for r in buggy]),
        within_time_limit=mean([float(r.duration_s <= TIME_LIMIT_S) for r in buggy]),
        llm_calls=mean([float(r.llm_calls) for r in buggy]),
        by_category=by_category,
        detection_rate={b.id: sum(b.id in r.score.found for r in buggy) / len(buggy) for b in truth}
        if buggy
        else {},
        statuses=statuses,
        failed_runs=sum(r.status == FAILED for r in own),
    )


# --------------------------------------------------------------------------- output


def results_json(
    meta: Mapping[str, Any],
    truth: Sequence[PlantedBug],
    records: Sequence[RunRecord],
    summaries: Sequence[ConfigSummary],
) -> str:
    data = {
        "evaluation_version": 1,
        "meta": dict(meta),
        "truth": [asdict(b) for b in truth],
        "summaries": [asdict(s) for s in summaries],
        "runs": [asdict(r) for r in records],
    }
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def records_from_json(data: Mapping[str, Any]) -> list[RunRecord]:
    """The run records of a ``results.json``, to summarise them again."""
    return [
        RunRecord(**{k: v for k, v in run.items() if k != "score"}, score=RunScore(**run["score"]))
        for run in data["runs"]
    ]


def pct(value: float | None) -> str:
    return "-" if value is None else f"{100 * value:.0f}%"


def num(value: float | None, digits: int = 1) -> str:
    return "-" if value is None else f"{value:.{digits}f}"


def pp(value: float | None) -> str:
    return "-" if value is None else f"{100 * value:.0f} pp"


def summary_markdown(
    meta: Mapping[str, Any],
    truth: Sequence[PlantedBug],
    records: Sequence[RunRecord],
    summaries: Sequence[ConfigSummary],
) -> str:
    holdout = [b.id for b in truth if b.holdout]
    lines = [
        "# Bug Hunter evaluation",
        "",
        f"- **Target:** {meta['target']} ({len(truth)} planted bugs, ground truth "
        f"{meta.get('truth_version', '?')}, holdout: {', '.join(holdout) or 'none'})",
        f"- **Runs:** {meta['runs']} per configuration on the buggy shop"
        + (f", {meta['clean_runs']} on the clean shop" if meta.get("clean_runs") else ""),
        f"- **Limits:** {meta['steps']} steps, {meta['minutes']:g} min per run; "
        f"seed {meta['seed']}",
        f"- **Started:** {meta['started_at']}"
        + (f"; LLM {meta['llm']}" if meta.get("llm") else ""),
        *(f"- **{name}:** {text}" for name, text in (meta.get("configs") or {}).items()),
        "",
        "## Results",
        "",
        "| Configuration | Recall | Recall SD | Seen | Holdout | Precision | FP/run "
        "| False alarms/clean run | Mean time | ≤ 5 min | LLM calls | Failed |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for s in summaries:
        lines.append(
            f"| {s.config} | {pct(s.recall)} | {pp(s.recall_stdev)} | {pct(s.recall_seen)} "
            f"| {pct(s.recall_holdout)} | {pct(s.precision)} | {num(s.false_positives_per_run)} "
            f"| {num(s.false_alarms_per_clean_run)} | {num(s.duration_s, 0)} s "
            f"| {pct(s.within_time_limit)} | {num(s.llm_calls)} | {s.failed_runs} |"
        )
    lines += [
        "",
        "Recall: share of planted bugs found per run (mean). Recall SD: standard deviation across"
        " runs (NFR-7 target ≤ 15 pp). Seen / Holdout: recall on bugs known while tuning / held"
        " out (risk R-13). Precision: reports that match a planted bug. FP/run: reports that"
        " match none. False alarms on the clean shop are all false positives. Failed: runs that"
        " failed (no LLM or browser); a run that failed before its first step is left out of"
        " every other column, one that failed part-way is scored on what it found.",
        "",
        "## Recall per category",
        "",
        "| Configuration | " + " | ".join(CATEGORIES) + " |",
        "| --- | " + " | ".join("---:" for _ in CATEGORIES) + " |",
    ]
    lines += [
        f"| {s.config} | " + " | ".join(pct(s.by_category.get(c)) for c in CATEGORIES) + " |"
        for s in summaries
    ]
    lines += [
        "",
        "## How often each planted bug was found",
        "",
        "| Bug | Title | " + " | ".join(s.config for s in summaries) + " |",
        "| --- | --- | " + " | ".join("---:" for _ in summaries) + " |",
    ]
    for b in truth:
        mark = " (holdout)" if b.holdout else ""
        lines.append(
            f"| {b.id} | {b.title}{mark} | "
            + " | ".join(pct(s.detection_rate.get(b.id)) for s in summaries)
            + " |"
        )
    lines += [
        "",
        "## Runs",
        "",
        "| Configuration | Shop | Run | Status | Found | FP | Time | Report |",
    ]
    lines.append("| --- | --- | ---: | --- | --- | ---: | ---: | --- |")
    for r in records:
        found = ", ".join(r.score.found) or "-"
        lines.append(
            f"| {r.config} | {r.target} | {r.run} | {r.status} | {found} "
            f"| {len(r.score.false_positives)} | {r.duration_s:.0f} s | {r.report_dir} |"
        )
    false_positives = [(r, t) for r in records for t in r.score.false_positives]
    if false_positives:
        lines += ["", "## False positives", ""]
        lines += [
            f"- {r.config} / {r.target} run {r.run}: {t.replace('|', '/')}"
            for r, t in false_positives
        ]
    return "\n".join(lines) + "\n"
