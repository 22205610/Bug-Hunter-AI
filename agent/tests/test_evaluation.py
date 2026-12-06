"""Matching reports to planted bugs, scoring runs and summarising configurations (FR-33)."""

import json
from typing import Any

import pytest

from bughunter_agent.evaluation import (
    PlantedBug,
    RunRecord,
    RunScore,
    load_truth,
    records_from_json,
    report_paths,
    results_json,
    score,
    summarise,
    summary_markdown,
)
from tests.helpers import TRUTH

BASE = "http://127.0.0.1:8080"
TRUTH_BUGS = load_truth(TRUTH)


def reported(
    category: str, url: str, title: str = "A bug", description: str = "", **evidence: Any
) -> dict[str, Any]:
    return {
        "category": category,
        "url": BASE + url,
        "title": title,
        "description": description,
        "evidence": evidence,
    }


def ids(report: dict[str, Any]) -> list[str]:
    return [b.id for b in TRUTH_BUGS if b.matches(report)]


def test_truth_is_loaded_from_the_demo_shop() -> None:
    assert len(TRUTH_BUGS) == 20
    holdout = [b.id for b in TRUTH_BUGS if b.holdout]
    assert holdout == ["CON-4", "NET-4", "PERF-3", "VIS-4", "VAL-4"]
    vis2 = next(b for b in TRUTH_BUGS if b.id == "VIS-2")
    assert vis2.categories == ("visual", "network")
    assert "image" in vis2.keywords


def test_report_paths_include_the_evidence_urls() -> None:
    report = reported(
        "network", "/products?x=1", request_url=BASE + "/api/x", src="/img/a.jpg", status=500
    )
    assert report_paths(report) == ["/products", "/api/x", "/img/a.jpg"]


@pytest.mark.parametrize(
    ("report", "expected"),
    [
        # what the detectors really report for planted bugs
        (reported("console", "/", "Uncaught error: TypeError: ... reading 'push'"), ["CON-1"]),
        (reported("network", "/products/3", request_url=BASE + "/api/products/3/reviews"),
         ["NET-3"]),
        (reported("network", "/products", "Broken link: /products/4 returns HTTP 500",
                  request_url=BASE + "/products/4"), ["NET-2"]),
        (reported("network", "/", "Broken link: /shipping-returns returns HTTP 404",
                  request_url=BASE + "/shipping-returns"), ["NET-1"]),
        (reported("performance", "/deals", "Slow page: /deals took 4.3 s to load"), ["PERF-1"]),
        (reported("visual", "/", "Text overlaps other text: 'Made slowly, used daily' and ..."),
         ["VIS-1"]),
        (reported("visual", "/products/2", "Broken image: Walnut cutting board"), ["VIS-2"]),
        (reported("network", "/products/2",
                  "Request returns HTTP 404: GET /static/img/product-2-large.jpg",
                  request_url=BASE + "/static/img/product-2-large.jpg"), ["VIS-2"]),
        (reported("visual", "/checkout", "Text is not readable (contrast 1.09:1): 'Place order'"),
         ["VIS-3"]),
        (reported("visual", "/products", "Text overlaps other text: 'Hand-thrown stoneware "
                  "serving platter with reactive glaze' and 'Wool throw blanket'"), ["VIS-4"]),
        (reported("validation", "/search", "Submitting quote input causes HTTP 500"), ["VAL-5"]),
        (reported("network", "/search", "Page returns HTTP 500: GET /search?q=it%27s"), ["VAL-5"]),
        (reported("validation", "/signup", "Invalid email accepted", "not-an-email was taken"),
         ["VAL-1"]),
        # near misses
        (reported("console", "/deals", "Uncaught error"), []),  # wrong page
        (reported("performance", "/", "Slow page"), []),  # wrong page
        (reported("network", "/products/4"), ["NET-2"]),
        (reported("visual", "/products/4", "Overlap"), []),
        # run 1: a hallucinated overlap on the right page is not VIS-4 (ground truth 1.1.0)
        (reported("visual", "/products", "Overlapping Text",
                  "The product name 'Beeswax candle trio' overlaps the right edge of the "
                  "product image."), []),
        (reported("validation", "/signup", "Empty name accepted"), []),  # no keyword
    ],
)  # fmt: skip
def test_matching(report: dict[str, Any], expected: list[str]) -> None:
    assert ids(report) == expected


def test_scoring_counts_found_duplicates_and_false_positives() -> None:
    reports = [
        reported("console", "/", "Uncaught error"),
        reported("network", "/products/4"),
        reported("network", "/products", request_url=BASE + "/products/4"),  # NET-2 again
        reported("console", "/deals", "Something else"),
    ]
    result = score(reports, TRUTH_BUGS)
    assert result.found == ["CON-1", "NET-2"]
    assert (result.reported, result.true_positives, result.duplicates) == (4, 3, 1)
    assert result.false_positives == ["Something else"]
    assert result.precision == 0.75
    assert result.recall(TRUTH_BUGS) == 2 / 20
    assert result.recall(TRUTH_BUGS, holdout=False) == 2 / 15
    assert result.recall(TRUTH_BUGS, holdout=True) == 0.0


def test_one_report_can_find_two_bugs() -> None:
    both = PlantedBug("A-1", "a", "console", False, ("console",), "^/$")
    other = PlantedBug("A-2", "b", "console", True, ("console",), "^/")
    result = score([reported("console", "/")], [both, other])
    assert result.found == ["A-1", "A-2"]
    assert result.duplicates == 0


def test_empty_cases() -> None:
    assert score([], TRUTH_BUGS).precision is None
    assert RunScore().recall([]) == 0.0
    assert score([reported("console", "/")], []).false_positives == ["A bug"]  # clean shop


def record(
    config: str, found: list[str], *, run: int = 1, fps: int = 0, shop: str = "buggy",
    duration: float = 200.0, dups: int = 0, status: str = "completed", steps: int = 30,
) -> RunRecord:  # fmt: skip
    reported_count = len(found) + fps + dups
    return RunRecord(
        config=config,
        run=run,
        target=shop,
        status=status,
        duration_s=duration,
        steps=steps,
        llm_calls=35,
        score=RunScore(
            reported=reported_count,
            found=found,
            true_positives=len(found) + dups,
            duplicates=dups,
            false_positives=[f"fp {i}" for i in range(fps)],
        ),
        report_dir=f"{config}/{shop}-{run:02d}",
    )


def test_summary_of_a_configuration() -> None:
    records = [
        record("ai", ["CON-1", "NET-2", "VIS-4"], run=1, fps=1, duration=250, dups=1),
        record("ai", ["CON-1"], run=2, duration=350),
        record("ai", [], run=1, fps=2, shop="clean"),
        record("random", ["CON-1"], run=1),
    ]
    s = summarise("ai", records, TRUTH_BUGS)
    assert s.runs == 2
    assert s.recall == pytest.approx((3 / 20 + 1 / 20) / 2)
    assert s.recall_stdev == pytest.approx(0.0707, abs=1e-3)
    assert s.recall_holdout == pytest.approx(0.1)  # VIS-4 in one run of two: 1/5 then 0
    assert s.precision == pytest.approx(5 / 6)  # (3 found + 1 dup) + 1, of 5 + 1 reports
    assert s.false_positives_per_run == 0.5
    assert s.duplicates_per_run == 0.5
    assert (s.clean_runs, s.false_alarms_per_clean_run) == (1, 2.0)
    assert s.duration_s == 300
    assert s.within_time_limit == 0.5
    assert s.llm_calls == 35
    assert s.by_category["console"] == pytest.approx(0.25)  # CON-1 of 4, both runs
    assert s.by_category["network"] == pytest.approx(0.125)
    assert s.detection_rate["CON-1"] == 1.0
    assert s.detection_rate["NET-2"] == 0.5
    assert s.statuses == {"completed": 3}


def test_summary_without_runs() -> None:
    s = summarise("ai", [], TRUTH_BUGS)
    assert (s.runs, s.recall, s.recall_stdev, s.precision) == (0, None, None, None)
    assert s.by_category == {}
    assert s.detection_rate == {}


META = {
    "target": BASE, "truth_version": "1.1.0", "runs": 2, "clean_runs": 1, "steps": 30,
    "minutes": 5, "seed": 1, "started_at": "2026-12-05T17:00:00+00:00",
    "llm": "ollama:gemma3:4b", "configs": {"ai": "LLM agent", "random": "baseline"},
}  # fmt: skip


def test_markdown_and_json_outputs() -> None:
    records = [record("ai", ["CON-1"], fps=1), record("random", ["NET-1"])]
    summaries = [summarise(c, records, TRUTH_BUGS) for c in ("ai", "random")]
    text = summary_markdown(META, TRUTH_BUGS, records, summaries)
    assert "ground truth 1.1.0" in text
    assert "LLM ollama:gemma3:4b" in text
    assert "- **random:** baseline" in text
    assert "| ai | 5% | - | 7% | 0% | 50% | 1.0 | - | 200 s | 100% | 35.0 |" in text
    assert "| CON-1 | Home page throws a script error on load | 100% | 0% |" in text
    assert "| VIS-4 | Long product name is cut off on the products page (holdout) |" in text
    assert "- ai / buggy run 1: fp 0" in text
    data = json.loads(results_json(META, TRUTH_BUGS, records, summaries))
    assert data["evaluation_version"] == 1
    assert data["summaries"][0]["config"] == "ai"
    assert data["runs"][0]["score"]["found"] == ["CON-1"]
    assert len(data["truth"]) == 20


def test_markdown_escapes_table_breaking_titles() -> None:
    records = [record("ai", [], fps=0)]
    records[0].score.false_positives.append("a | b")
    text = summary_markdown(META, TRUTH_BUGS, records, [summarise("ai", records, TRUTH_BUGS)])
    assert "- ai / buggy run 1: a / b" in text


def test_runs_that_failed_before_any_step_are_counted_but_not_scored() -> None:
    records = [
        record("ai", ["CON-1", "NET-2"], run=1),
        record("ai", [], run=2, status="failed", duration=7.0, steps=0),
        record("ai", [], run=1, shop="clean", status="failed", steps=0),
    ]
    s = summarise("ai", records, TRUTH_BUGS)
    assert s.runs == 1
    assert s.failed_runs == 2
    assert s.recall == records[0].score.recall(TRUTH_BUGS)
    assert s.duration_s == 200.0
    assert s.clean_runs == 0
    assert s.false_alarms_per_clean_run is None
    assert s.statuses == {"completed": 1, "failed": 2}
    meta = META | {"clean_runs": 1}
    assert "| Failed |" in summary_markdown(meta, TRUTH_BUGS, records, [s])
    assert "| 2 |" in summary_markdown(meta, TRUTH_BUGS, records, [s])


def test_a_run_that_failed_part_way_is_scored_on_what_it_found() -> None:
    records = [
        record("ai", ["CON-1"], run=1),
        record("ai", ["CON-1", "NET-2"], run=2, status="failed", steps=29),
    ]
    s = summarise("ai", records, TRUTH_BUGS)
    assert s.runs == 2
    assert s.failed_runs == 1
    assert s.recall == pytest.approx((1 + 2) / 2 / len(TRUTH_BUGS))


def test_records_survive_results_json() -> None:
    records = [record("ai", ["CON-1"], fps=1, dups=1), record("random", [], shop="clean")]
    summaries = [summarise(c, records, TRUTH_BUGS) for c in ("ai", "random")]
    data = json.loads(results_json(META, TRUTH_BUGS, records, summaries))
    assert records_from_json(data) == records
