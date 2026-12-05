"""Reports: JSON content, Markdown and HTML rendering, escaping of untrusted text (FR-31, FR-36)."""

import base64
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from bughunter_agent import report
from bughunter_agent.loop import RunConfig, RunResult, RunStats
from bughunter_agent.models import (
    BugCategory,
    BugRecord,
    ClickAction,
    NavigateAction,
    RunStatus,
    Severity,
    StepOutcome,
    StepRecord,
)

BASE = "http://shop.test"
JPEG = b"\xff\xd8\xff\xe0fake-jpeg"
EVIL = "<script>alert('x')</script> a|b"


def bug(severity: Severity, title: str, screenshot: bytes | None = JPEG) -> BugRecord:
    return BugRecord(
        fingerprint=title,
        category=BugCategory.CONSOLE,
        severity=severity,
        title=title,
        description=f"Description of {title}",
        url=f"{BASE}/products/4",
        detector="console-error",
        confidence=1.0,
        evidence={"message": EVIL},
        reproduction_steps=[f"1. Open {BASE}", "2. Click 'Deals'"],
        first_step=2,
        occurrences=3,
        screenshot=screenshot,
    )


def result(*bugs: BugRecord) -> RunResult:
    steps = [
        StepRecord(
            index=1,
            url_before="about:blank",
            url_after=f"{BASE}/",
            action=NavigateAction(url=BASE, reasoning="start"),
            outcome=StepOutcome.SUCCESS,
            duration_ms=120,
            started_at=datetime(2026, 12, 5, tzinfo=UTC),
        ),
        StepRecord(
            index=2,
            url_before=f"{BASE}/",
            url_after=f"{BASE}/",
            action=ClickAction(element_id="e-000001", reasoning="try"),
            target_label="Log | out",
            outcome=StepOutcome.BLOCKED,
            error="'Log | out' matches the deny-list",
            duration_ms=3,
            started_at=datetime(2026, 12, 5, tzinfo=UTC),
        ),
    ]
    return RunResult(
        status=RunStatus.COMPLETED,
        message="the agent finished: done",
        config=RunConfig(base_url=BASE, focus="checkout"),
        steps=steps,
        bugs=list(bugs),
        stats=RunStats(steps=2, llm_calls=1, duration_s=4.5),
        started_at=datetime(2026, 12, 5, 9, 30, tzinfo=UTC),
        llm="scripted",
    )


def test_build_contains_run_summary_bugs_and_steps() -> None:
    data = report.build(
        result(bug(Severity.CRITICAL, "Crash"), bug(Severity.LOW, "Typo")),
        {"BUG-01": "screenshots/bug-01.jpg"},
    )
    assert data["report_version"] == 1
    run = data["run"]
    assert run["base_url"] == BASE
    assert run["status"] == "completed"
    assert run["started_at"] == "2026-12-05T09:30:00+00:00"
    assert run["llm"] == "scripted"
    assert run["config"]["focus"] == "checkout"
    assert run["config"]["detectors"] == [c.value for c in BugCategory]
    assert data["summary"]["bugs"] == 2
    assert data["summary"]["by_severity"] == {"critical": 1, "high": 0, "medium": 0, "low": 1}
    assert data["summary"]["by_category"]["console"] == 2
    assert [b["id"] for b in data["bugs"]] == ["BUG-01", "BUG-02"]
    assert data["bugs"][0]["screenshot"] == "screenshots/bug-01.jpg"
    assert data["bugs"][1]["screenshot"] is None
    assert data["steps"][1]["description"] == "Click 'Log | out'"
    assert data["stats"]["llm_calls"] == 1
    json.dumps(data)  # JSON-ready, no bytes


def test_write_creates_every_format_and_screenshots(tmp_path: Path) -> None:
    paths = report.write(
        result(bug(Severity.HIGH, "Crash"), bug(Severity.LOW, "No shot", None)), tmp_path / "out"
    )
    assert sorted(paths) == ["html", "json", "md"]
    assert all(p.is_file() for p in paths.values())
    assert (tmp_path / "out" / "screenshots" / "bug-01.jpg").read_bytes() == JPEG
    assert not (tmp_path / "out" / "screenshots" / "bug-02.jpg").exists()
    data = json.loads(paths["json"].read_text(encoding="utf-8"))
    assert data["bugs"][0]["screenshot"] == "screenshots/bug-01.jpg"
    assert "![Screenshot of BUG-01](screenshots/bug-01.jpg)" in paths["md"].read_text()
    assert base64.b64encode(JPEG).decode() in paths["html"].read_text()


def test_html_escapes_untrusted_text_and_forbids_scripts() -> None:
    page = report.render_html(report.build(result(bug(Severity.HIGH, EVIL))), {})
    assert "<script>" not in page
    assert "&lt;script&gt;alert(&#x27;x&#x27;)&lt;/script&gt;" in page
    assert "Content-Security-Policy" in page
    assert "default-src 'none'" in page
    assert page.startswith("<!DOCTYPE html>")
    assert "<li>Open http://shop.test</li>" in page  # numbering comes from <ol>


def test_markdown_escapes_table_cells() -> None:
    text = report.render_markdown(report.build(result(bug(Severity.HIGH, EVIL))))
    assert "| BUG-01 | high | console | &lt;script>alert('x')&lt;/script> a\\|b |" in text
    assert "| 2 | Click 'Log \\| out' | blocked: " in text
    outside_code = text.split("```")[::2]  # fenced code is shown literally, never as HTML
    assert not any("<script>" in part for part in outside_code)
    assert "## Bugs" in text
    assert "1 bug(s) found." in text


def test_markdown_evidence_cannot_close_its_code_block() -> None:
    sneaky = bug(Severity.LOW, "Fence")
    sneaky.evidence = {"message": "```\n# injected heading"}
    text = report.render_markdown(report.build(result(sneaky)))
    assert text.count("```") == 2


def test_report_without_bugs() -> None:
    data = report.build(result())
    assert "## Bugs" not in report.render_markdown(data)
    assert "<h2>Bugs</h2>" not in report.render_html(data)
    assert "0 bug(s) found." in report.render_markdown(data)


def test_render_by_format() -> None:
    data = report.build(result())
    assert json.loads(report.render("json", data, {}))["run"]["status"] == "completed"
    assert report.render("md", data, {}).startswith("# Bug Hunter report")
    assert report.render("html", data, {}).startswith("<!DOCTYPE html>")
    with pytest.raises(ValueError, match="unknown report format 'pdf'"):
        report.render("pdf", data, {})
