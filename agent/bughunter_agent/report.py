"""Run reports: ``report.json`` (machine-readable), ``report.md`` and a self-contained
``report.html`` (FR-31, FR-36), plus one screenshot per bug.

Everything in a report can come from the tested site or an LLM (titles, console text, labels),
so it is untrusted: the HTML escapes every value and forbids scripts with a Content Security
Policy, and Markdown table cells are escaped."""

import base64
import html
import json
from collections import Counter
from collections.abc import Mapping
from dataclasses import asdict
from pathlib import Path
from typing import Any

from bughunter_agent.bugs import repro_sentence
from bughunter_agent.loop import RunResult
from bughunter_agent.models import BugCategory, Severity
from bughunter_agent.prompts import describe_action, path_of

REPORT_VERSION = 1
SEVERITY_ORDER = [s for s in sorted(Severity, key=lambda s: -s.rank)]
FORMATS = ("json", "md", "html")


def bug_id(index: int) -> str:
    return f"BUG-{index:02d}"


def build(result: RunResult, screenshots: Mapping[str, str] | None = None) -> dict[str, Any]:
    """The report as JSON-ready data. ``screenshots`` maps bug IDs to relative file paths."""
    shots = screenshots or {}
    config = result.config
    bugs = [
        {"id": bug_id(i), **bug.model_dump(mode="json"), "screenshot": shots.get(bug_id(i))}
        for i, bug in enumerate(result.bugs, 1)
    ]
    severities = Counter(b.severity.value for b in result.bugs)
    categories = Counter(b.category.value for b in result.bugs)
    return {
        "report_version": REPORT_VERSION,
        "run": {
            "base_url": config.base_url,
            "status": result.status.value,
            "message": result.message,
            "started_at": result.started_at.isoformat(),
            "duration_s": result.stats.duration_s,
            "llm": result.llm,
            "prompt_version": config.prompt_version,
            "config": {
                "max_steps": config.max_steps,
                "max_duration_s": config.max_duration_s,
                "detectors": [c.value for c in config.detectors],
                "visual_judge": config.visual_judge,
                "logic_judge": config.logic_judge,
                "focus": config.focus,
                "slow_page_threshold_ms": config.slow_page_threshold_ms,
            },
        },
        "summary": {
            "bugs": len(result.bugs),
            "by_severity": {s.value: severities.get(s.value, 0) for s in SEVERITY_ORDER},
            "by_category": {c.value: categories.get(c.value, 0) for c in BugCategory},
        },
        "stats": asdict(result.stats),
        "bugs": bugs,
        "steps": [
            {
                **step.model_dump(mode="json"),
                "description": repro_sentence(step.action, step.target_label)
                or describe_action(step.action, step.target_label),
            }
            for step in result.steps
        ],
    }


def write(result: RunResult, out_dir: Path) -> dict[str, Path]:
    """Write screenshots and all three formats into ``out_dir``; return the report paths."""
    out_dir.mkdir(parents=True, exist_ok=True)
    shots: dict[str, str] = {}
    images: dict[str, bytes] = {}
    for i, bug in enumerate(result.bugs, 1):
        if bug.screenshot:
            relative = f"screenshots/{bug_id(i).lower()}.jpg"
            (out_dir / "screenshots").mkdir(exist_ok=True)
            (out_dir / relative).write_bytes(bug.screenshot)
            shots[bug_id(i)] = relative
            images[bug_id(i)] = bug.screenshot
    report = build(result, shots)
    paths = {fmt: out_dir / f"report.{fmt}" for fmt in FORMATS}
    paths["json"].write_text(render_json(report), encoding="utf-8")
    paths["md"].write_text(render_markdown(report), encoding="utf-8")
    paths["html"].write_text(render_html(report, images), encoding="utf-8")
    return paths


def render(fmt: str, report: dict[str, Any], images: Mapping[str, bytes]) -> str:
    if fmt == "json":
        return render_json(report)
    if fmt == "md":
        return render_markdown(report)
    if fmt == "html":
        return render_html(report, images)
    raise ValueError(f"unknown report format {fmt!r}; use one of {', '.join(FORMATS)}")


def render_json(report: dict[str, Any]) -> str:
    return json.dumps(report, indent=2, ensure_ascii=False) + "\n"


# --------------------------------------------------------------------------- Markdown


def md_cell(value: object) -> str:
    text = " ".join(str(value).split())
    return text.replace("\\", "\\\\").replace("|", "\\|").replace("<", "&lt;")


def md_text(value: object) -> str:
    return str(value).replace("<", "&lt;")


def render_markdown(report: dict[str, Any]) -> str:
    run, summary = report["run"], report["summary"]
    lines = [
        f"# Bug Hunter report: {md_text(run['base_url'])}",
        "",
        f"- **Status:** {run['status']}"
        + (f" ({md_text(run['message'])})" if run["message"] else ""),
        f"- **Started:** {run['started_at']}",
        f"- **Duration:** {run['duration_s']:g} s, {len(report['steps'])} steps",
        f"- **LLM:** {md_text(run['llm']) or '-'} (prompt v{run['prompt_version']})",
        "",
        "## Summary",
        "",
        f"{summary['bugs']} bug(s) found.",
        "",
        "| Severity | Bugs |",
        "| --- | ---: |",
        *(f"| {sev} | {n} |" for sev, n in summary["by_severity"].items()),
        "",
    ]
    if report["bugs"]:
        lines += ["| ID | Severity | Category | Title | Page |", "| --- | --- | --- | --- | --- |"]
        lines += [
            f"| {b['id']} | {b['severity']} | {b['category']} | {md_cell(b['title'])} "
            f"| {md_cell(path_of(b['url']))} |"
            for b in report["bugs"]
        ]
        lines += ["", "## Bugs", ""]
    for b in report["bugs"]:
        lines += [
            f"### {b['id']}: {md_text(b['title'])}",
            "",
            f"- **Severity:** {b['severity']}  **Category:** {b['category']}  "
            f"**Detector:** {b['detector']}  **Confidence:** {b['confidence']:g}",
            f"- **Page:** {md_text(b['url'])}",
            f"- **Seen:** {b['occurrences']} time(s), first at step {b['first_step']}",
            "",
            md_text(b["description"]),
            "",
            "**Steps to reproduce**",
            "",
            *(md_text(s) for s in b["reproduction_steps"]),
            "",
        ]
        if b["evidence"]:
            evidence = json.dumps(b["evidence"], indent=2, ensure_ascii=False).replace("```", "'''")
            lines += ["**Evidence**", "", "```json", evidence, "```", ""]
        if b["screenshot"]:
            lines += [f"![Screenshot of {b['id']}]({b['screenshot']})", ""]
    lines += [
        "## Steps",
        "",
        "| # | Action | Outcome | Page after | ms |",
        "| ---: | --- | --- | --- | ---: |",
    ]
    for s in report["steps"]:
        outcome = s["outcome"] + (f": {md_cell(s['error'])}" if s["error"] else "")
        lines.append(
            f"| {s['index']} | {md_cell(s['description'])} | {outcome} "
            f"| {md_cell(path_of(s['url_after']))} | {s['duration_ms']} |"
        )
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------------- HTML

CSP = "default-src 'none'; img-src data:; style-src 'unsafe-inline'"
STYLE = """
body{font:15px/1.5 system-ui,sans-serif;max-width:1000px;margin:2rem auto;
  padding:0 1rem;color:#1d232a}
h1{font-size:1.5rem}h2{margin-top:2.5rem;border-bottom:1px solid #d5dbe1}
table{border-collapse:collapse;width:100%;font-size:14px}
th,td{border:1px solid #d5dbe1;padding:.35rem .5rem;text-align:left;vertical-align:top}
.sev{display:inline-block;padding:0 .45rem;border-radius:4px;font-weight:600;font-size:13px}
.critical{background:#7a1020;color:#fff}.high{background:#c4321b;color:#fff}
.medium{background:#f2b33d;color:#1d232a}.low{background:#d5dbe1;color:#1d232a}
.bug{border:1px solid #d5dbe1;border-radius:8px;padding:0 1rem 1rem;margin:1rem 0}
.meta{color:#56616d;font-size:14px}pre{background:#f4f6f8;padding:.75rem;overflow:auto}
img{max-width:100%;border:1px solid #d5dbe1}
"""


def esc(value: object) -> str:
    return html.escape(str(value), quote=True)


def render_html(report: dict[str, Any], images: Mapping[str, bytes] | None = None) -> str:
    images = images or {}
    run, summary = report["run"], report["summary"]
    parts = [
        "<!DOCTYPE html>",
        '<html lang="en"><head><meta charset="utf-8">',
        f'<meta http-equiv="Content-Security-Policy" content="{CSP}">',
        f"<title>Bug Hunter report: {esc(run['base_url'])}</title>",
        f"<style>{STYLE}</style></head><body>",
        f"<h1>Bug Hunter report: {esc(run['base_url'])}</h1>",
        '<p class="meta">'
        f"Status <strong>{esc(run['status'])}</strong>"
        + (f" ({esc(run['message'])})" if run["message"] else "")
        + f" · started {esc(run['started_at'])} · {esc(run['duration_s'])} s · "
        f"{len(report['steps'])} steps · LLM {esc(run['llm'] or '-')}</p>",
        f"<h2>Summary</h2><p>{summary['bugs']} bug(s) found.</p>",
        "<table><tr><th>Severity</th><th>Bugs</th></tr>",
        *(
            f'<tr><td><span class="sev {esc(sev)}">{esc(sev)}</span></td><td>{n}</td></tr>'
            for sev, n in summary["by_severity"].items()
        ),
        "</table>",
    ]
    if report["bugs"]:
        parts.append("<h2>Bugs</h2>")
    for b in report["bugs"]:
        parts += [
            f'<section class="bug" id="{esc(b["id"])}">',
            f"<h3>{esc(b['id'])}: {esc(b['title'])}</h3>",
            f'<p class="meta"><span class="sev {esc(b["severity"])}">{esc(b["severity"])}</span> '
            f"{esc(b['category'])} · {esc(b['detector'])} · confidence {esc(b['confidence'])} · "
            f"seen {esc(b['occurrences'])} time(s) from step {esc(b['first_step'])}<br>"
            f"{esc(b['url'])}</p>",
            f"<p>{esc(b['description'])}</p>",
            "<h4>Steps to reproduce</h4><ol>",
            *(f"<li>{esc(s.split('. ', 1)[-1])}</li>" for s in b["reproduction_steps"]),
            "</ol>",
        ]
        if b["evidence"]:
            evidence = json.dumps(b["evidence"], indent=2, ensure_ascii=False)
            parts.append(f"<h4>Evidence</h4><pre>{esc(evidence)}</pre>")
        image = images.get(b["id"])
        if image:
            data = base64.b64encode(image).decode()
            parts.append(
                f'<img alt="Screenshot of {esc(b["id"])}" src="data:image/jpeg;base64,{data}">'
            )
        parts.append("</section>")
    parts += [
        "<h2>Steps</h2>",
        "<table><tr><th>#</th><th>Action</th><th>Outcome</th><th>Page after</th><th>ms</th></tr>",
        *(
            f"<tr><td>{s['index']}</td><td>{esc(s['description'])}</td>"
            f"<td>{esc(s['outcome'])}{': ' + esc(s['error']) if s['error'] else ''}</td>"
            f"<td>{esc(path_of(s['url_after']))}</td><td>{s['duration_ms']}</td></tr>"
            for s in report["steps"]
        ),
        "</table></body></html>",
    ]
    return "\n".join(parts) + "\n"
