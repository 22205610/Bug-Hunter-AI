"""planted_bugs.json is valid, complete and consistent with the code, the tests and the README."""

import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator, FormatChecker

from bughunter_demo.bugs import BUG_IDS, PLANTED_DELAYS

ROOT = Path(__file__).resolve().parents[1]
CATEGORIES = ("console", "network", "performance", "visual", "validation")
PREFIX = {
    "CON": "console",
    "NET": "network",
    "PERF": "performance",
    "VIS": "visual",
    "VAL": "validation",
}


@pytest.fixture(scope="module")
def ground_truth() -> dict[str, Any]:
    data: dict[str, Any] = json.loads((ROOT / "planted_bugs.json").read_text())
    return data


@pytest.fixture(scope="module")
def bugs(ground_truth: dict[str, Any]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = ground_truth["bugs"]
    return result


def test_matches_schema(ground_truth: dict[str, Any]) -> None:
    schema = json.loads((ROOT / "planted_bugs.schema.json").read_text())
    Draft202012Validator.check_schema(schema)
    errors = list(
        Draft202012Validator(schema, format_checker=FormatChecker()).iter_errors(ground_truth)
    )
    assert errors == [], [e.message for e in errors]


def test_schema_rejects_a_bad_entry(bugs: list[dict[str, Any]]) -> None:
    schema = json.loads((ROOT / "planted_bugs.schema.json").read_text())
    validator = Draft202012Validator(schema, format_checker=FormatChecker())
    bad = {**bugs[0], "category": "security"}
    assert not validator.is_valid(
        {
            "site": "x",
            "version": "1.0.0",
            "frozen_on": "2026-12-05",
            "base_url": "http://localhost:8080",
            "bugs": [bad] * 15,
        }
    )


def test_schema_format_checks_are_active(ground_truth: dict[str, Any]) -> None:
    """Without the format extras a bad URL or date would silently pass."""
    schema = json.loads((ROOT / "planted_bugs.schema.json").read_text())
    validator = Draft202012Validator(schema, format_checker=FormatChecker())
    assert not validator.is_valid({**ground_truth, "base_url": "not a url"})
    assert not validator.is_valid({**ground_truth, "frozen_on": "5 December"})


def test_ids_match_the_code(bugs: list[dict[str, Any]]) -> None:
    ids = [b["id"] for b in bugs]
    assert len(ids) == len(set(ids)), "duplicate IDs"
    assert tuple(ids) == BUG_IDS


def test_at_least_15_bugs_and_2_per_category(bugs: list[dict[str, Any]]) -> None:
    """US-28 acceptance criteria."""
    per_category = Counter(b["category"] for b in bugs)
    assert len(bugs) >= 15
    assert set(per_category) == set(CATEGORIES)
    assert all(per_category[c] >= 2 for c in CATEGORIES), per_category


def test_id_prefix_matches_category(bugs: list[dict[str, Any]]) -> None:
    for bug in bugs:
        assert PREFIX[bug["id"].split("-")[0]] == bug["category"], bug["id"]
        assert bug["category"] in bug["match"]["categories"], bug["id"]


def test_match_rule_accepts_the_bug_location(bugs: list[dict[str, Any]]) -> None:
    for bug in bugs:
        assert re.search(bug["match"]["path_regex"], bug["location"]["path"]), bug["id"]


def test_same_page_and_category_bugs_are_told_apart_by_keywords(bugs: list[dict[str, Any]]) -> None:
    """Two bugs that share a category and a page must have keywords, or a single report would
    match both and inflate recall."""
    for a in bugs:
        for b in bugs:
            if a["id"] >= b["id"]:
                continue
            shared = set(a["match"]["categories"]) & set(b["match"]["categories"])
            if shared and a["location"]["path"] == b["location"]["path"]:
                assert "keywords" in a["match"], (a["id"], b["id"])
                assert "keywords" in b["match"], (a["id"], b["id"])
                assert not set(a["match"]["keywords"]) & set(b["match"]["keywords"])


def test_every_bug_has_a_reproduction_test(bugs: list[dict[str, Any]]) -> None:
    source = "\n".join(p.read_text() for p in (ROOT / "tests").glob("test_*.py"))
    marked = Counter(re.findall(r'@pytest\.mark\.planted\("([A-Z]+-\d+)"\)', source))
    assert set(marked) == {b["id"] for b in bugs}
    assert all(n == 1 for n in marked.values()), marked


def test_holdout_set_covers_every_category(bugs: list[dict[str, Any]]) -> None:
    """Risk R-13: some bugs are held out from tuning, one per category, at most a third."""
    holdout = [b for b in bugs if b["holdout"]]
    assert {b["category"] for b in holdout} == set(CATEGORIES)
    assert len(holdout) <= len(bugs) // 3


def test_planted_delays_cross_the_thresholds(bugs: list[dict[str, Any]]) -> None:
    """Performance detector: > 3 s is low, > 6 s (2x) is medium (agent-design.md section 9)."""
    by_id = {b["id"]: b for b in bugs}
    for bug_id, seconds in PLANTED_DELAYS.items():
        assert seconds > 3, bug_id
        expected = "medium" if seconds > 6 else "low"
        assert by_id[bug_id]["expected_severity"] == expected, bug_id
        assert f"about {seconds:g} s" in by_id[bug_id]["description"] or (
            f"about {seconds:g} seconds" in by_id[bug_id]["actual"]
        ), bug_id


def test_critical_only_for_deterministic_evidence(bugs: list[dict[str, Any]]) -> None:
    """FR-26: LLM-judged bugs are never critical."""
    for bug in bugs:
        if bug["detection"] == "llm":
            assert bug["expected_severity"] != "critical", bug["id"]


def test_readme_table_matches(bugs: list[dict[str, Any]]) -> None:
    readme = (ROOT / "README.md").read_text()
    rows = re.findall(r"^\| (\w+-\d+) \| (\w+) \| (.+?) \| (\w+) \| (yes|no) \|$", readme, re.M)
    expected = [
        (
            b["id"],
            b["category"],
            b["title"],
            b["expected_severity"],
            "yes" if b["holdout"] else "no",
        )
        for b in bugs
    ]
    assert rows == expected
