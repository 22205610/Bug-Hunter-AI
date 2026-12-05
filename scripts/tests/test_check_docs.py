"""Tests for scripts/check_docs.py: the real docs pass, and each planted mistake is caught."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import check_docs as cd


@pytest.fixture
def docs() -> dict[str, str]:
    return {
        "srs": cd.SRS.read_text(),
        "stories": cd.STORIES.read_text(),
        "backlog": cd.BACKLOG.read_text(),
        "risks": cd.RISKS.read_text(),
    }


def errors_for(docs: dict[str, str]) -> list[str]:
    return cd.run_checks(docs["srs"], docs["stories"], docs["backlog"], docs["risks"])


def replace_once(text: str, old: str, new: str) -> str:
    assert text.count(old) >= 1, f"fixture text not found: {old!r}"
    return text.replace(old, new, 1)


def assert_caught(errors: list[str], fragment: str) -> None:
    assert any(fragment in e for e in errors), (
        f"expected an error containing {fragment!r}: {errors}"
    )


# --------------------------------------------------------------------------- happy path


def test_real_documents_are_consistent(docs: dict[str, str]) -> None:
    assert errors_for(docs) == []


def test_real_links_resolve() -> None:
    errors: list[str] = []
    cd.check_links([cd.ROOT / "README.md", *sorted((cd.ROOT / "docs").rglob("*.md"))], errors)
    assert errors == []


def test_parsers_find_expected_counts(docs: dict[str, str]) -> None:
    errors: list[str] = []
    srs = cd.parse_srs(docs["srs"], errors)
    stories = cd.parse_stories(docs["stories"], errors)
    assert len(srs.fr) >= 35
    assert len(srs.nfr) >= 15
    assert len(stories) >= 30
    assert all(s.criteria >= 1 for s in stories.values())


# --------------------------------------------------------------------------- SRS


def test_duplicate_fr_id_caught(docs: dict[str, str]) -> None:
    docs["srs"] = replace_once(docs["srs"], "| FR-2 | Login", "| FR-1 | Login")
    assert_caught(errors_for(docs), "duplicate FR IDs")


def test_fr_numbering_gap_caught(docs: dict[str, str]) -> None:
    docs["srs"] = replace_once(docs["srs"], "| FR-39 |", "| FR-41 |")
    assert_caught(errors_for(docs), "FR numbering has gaps")


def test_non_iso_characteristic_caught(docs: dict[str, str]) -> None:
    docs["srs"] = replace_once(docs["srs"], "| NFR-12 | Maintainability |", "| NFR-12 | Beauty |")
    assert_caught(errors_for(docs), "not an ISO/IEC 25010:2023 characteristic")


def test_bad_priority_code_caught(docs: dict[str, str]) -> None:
    docs["srs"] = replace_once(
        docs["srs"], "refuses runs without consent. | M |", "refuses runs without consent. | X |"
    )
    assert_caught(errors_for(docs), "SRS FR-6")


# --------------------------------------------------------------------------- stories


def test_unknown_requirement_reference_caught(docs: dict[str, str]) -> None:
    docs["stories"] = replace_once(
        docs["stories"], "**Requirements:** FR-4\n", "**Requirements:** FR-4, FR-99\n"
    )
    assert_caught(errors_for(docs), "US-4 references unknown requirement FR-99")


def test_missing_given_when_then_caught(docs: dict[str, str]) -> None:
    start = docs["stories"].index("### US-25:")
    end = docs["stories"].index("### US-26:")
    block = docs["stories"][start:end].replace("**Given**", "If")
    docs["stories"] = docs["stories"][:start] + block + docs["stories"][end:]
    assert_caught(errors_for(docs), "US-25: no Given/When/Then")


def test_uncovered_must_fr_caught(docs: dict[str, str]) -> None:
    docs["stories"] = replace_once(
        docs["stories"], "**Requirements:** FR-19\n", "**Requirements:** FR-20\n"
    )
    docs["backlog"] = replace_once(docs["backlog"], "| To do | FR-19 |", "| To do | FR-20 |")
    assert_caught(errors_for(docs), "FR-19 (Must) is not covered by any user story")


def test_wont_fr_needs_no_story(docs: dict[str, str]) -> None:
    errors = errors_for(docs)
    assert not any("FR-39" in e for e in errors)


# --------------------------------------------------------------------------- backlog


def test_story_missing_from_backlog_caught(docs: dict[str, str]) -> None:
    lines = [ln for ln in docs["backlog"].splitlines() if not ln.startswith("| US-34 |")]
    docs["backlog"] = "\n".join(lines)
    assert_caught(errors_for(docs), "US-34 is not in the backlog")


def test_priority_mismatch_caught(docs: dict[str, str]) -> None:
    docs["backlog"] = replace_once(
        docs["backlog"],
        "| US-25 | Triage bugs | Story | Should |",
        "| US-25 | Triage bugs | Story | Must |",
    )
    assert_caught(errors_for(docs), "US-25: priority Should in stories but Must in backlog")


def test_points_mismatch_caught(docs: dict[str, str]) -> None:
    docs["backlog"] = replace_once(
        docs["backlog"], "| Story | Must | 8 | S1 |", "| Story | Must | 13 | S1 |"
    )
    assert_caught(errors_for(docs), "points in stories but 13 in backlog")


def test_sprint_over_capacity_caught(docs: dict[str, str]) -> None:
    docs["backlog"] = replace_once(
        docs["backlog"],
        "| US-32 | Scan from the command line | Story | Could | 3 | — |",
        "| US-32 | Scan from the command line | Story | Could | 3 | S3 |",
    )
    assert_caught(errors_for(docs), "S3 is over capacity: 33 > 30")


def test_wrong_sprint_load_table_caught(docs: dict[str, str]) -> None:
    docs["backlog"] = replace_once(docs["backlog"], "| S6 | 24 | 30 | 6 |", "| S6 | 20 | 30 | 10 |")
    assert_caught(errors_for(docs), "sprint-load table says S6=20, items sum to 24")


def test_unscheduled_must_caught(docs: dict[str, str]) -> None:
    docs["backlog"] = replace_once(
        docs["backlog"], "| Story | Must | 3 | S6 |", "| Story | Must | 3 | — |"
    )
    assert_caught(errors_for(docs), "Must item is not scheduled")


def test_unknown_sprint_caught(docs: dict[str, str]) -> None:
    docs["backlog"] = replace_once(
        docs["backlog"], "| Story | Must | 3 | S6 |", "| Story | Must | 3 | S9 |"
    )
    assert_caught(errors_for(docs), "unknown sprint 'S9'")


# --------------------------------------------------------------------------- risks


def test_wrong_risk_score_caught(docs: dict[str, str]) -> None:
    docs["risks"] = replace_once(docs["risks"], "| 5 | 4 | 20 | High |", "| 5 | 4 | 25 | High |")
    assert_caught(errors_for(docs), "R-1: score 25 != P x I = 20")


def test_wrong_risk_level_caught(docs: dict[str, str]) -> None:
    docs["risks"] = replace_once(docs["risks"], "| 2 | 3 | 6 | Medium |", "| 2 | 3 | 6 | Low |")
    assert_caught(errors_for(docs), "R-16: level 'Low' should be 'Medium'")


def test_heat_map_mismatch_caught(docs: dict[str, str]) -> None:
    docs["risks"] = replace_once(
        docs["risks"], "| **5** | | | | R-1 | |", "| **5** | | | | | R-1 |"
    )
    assert_caught(errors_for(docs), "heat map places R-1")


@pytest.mark.parametrize(
    ("score", "level"),
    [(1, "Low"), (5, "Low"), (6, "Medium"), (11, "Medium"), (12, "High"), (25, "High")],
)
def test_risk_level_boundaries(score: int, level: str) -> None:
    assert cd.risk_level(score) == level


# --------------------------------------------------------------------------- links


def test_broken_link_caught(tmp_path: Path) -> None:
    doc = cd.ROOT / "docs" / "_tmp_link_test.md"
    try:
        doc.write_text(
            "[ok](requirements/SRS.md) [web](https://example.com) [bad](nope/missing.md)"
        )
        errors: list[str] = []
        cd.check_links([doc], errors)
    finally:
        doc.unlink()
    assert errors == ["docs/_tmp_link_test.md: broken link -> nope/missing.md"]
