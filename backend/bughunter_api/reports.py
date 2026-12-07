"""Run reports: one self-contained HTML file, and the same document as PDF (FR-31, ADR 0016).

Almost everything in a report comes from the tested site or an LLM (titles, console messages,
URLs, evidence), so it is untrusted: every value is HTML-escaped, the page's Content Security
Policy allows no scripts and no outside resources, and screenshots are embedded as data URIs.
The PDF renderer (WeasyPrint) runs no JavaScript and may fetch nothing but those data URIs.
"""

import base64
import html
import json
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from bughunter_db import Bug, Project, Step, TestRun
from bughunter_db.enums import BugCategory, Severity

CSP = "default-src 'none'; img-src data:; style-src 'unsafe-inline'"
SEVERITIES = [Severity.CRITICAL, Severity.HIGH, Severity.MEDIUM, Severity.LOW]

STYLE = """
body { font: 14px/1.45 system-ui, -apple-system, "Segoe UI", "DejaVu Sans", sans-serif;
  color: #1f2328; margin: 2rem auto; max-width: 960px; padding: 0 1rem; }
h1 { font-size: 1.6rem; margin-bottom: .2rem; }
h2 { font-size: 1.2rem; margin-top: 2rem; border-bottom: 1px solid #d0d7de; padding-bottom: .3rem; }
h3 { font-size: 1.05rem; margin: 0 0 .4rem; }
.muted { color: #59636e; }
table { border-collapse: collapse; width: 100%; margin: .5rem 0; }
th, td { text-align: left; border-bottom: 1px solid #d0d7de; padding: .35rem .5rem;
  vertical-align: top; word-break: break-word; }
th { background: #f6f8fa; }
.bug { border: 1px solid #d0d7de; border-radius: 6px; padding: 1rem; margin: 1rem 0;
  page-break-inside: avoid; }
.sev { display: inline-block; font-weight: 600; font-size: .8rem; padding: .1rem .5rem;
  border-radius: 1rem; border: 1px solid; margin-right: .4rem; }
.sev-critical { color: #82071e; border-color: #82071e; }
.sev-high { color: #9a3412; border-color: #9a3412; }
.sev-medium { color: #7d4e00; border-color: #7d4e00; }
.sev-low { color: #1a4f8b; border-color: #1a4f8b; }
pre { background: #f6f8fa; padding: .6rem; border-radius: 6px; white-space: pre-wrap;
  word-break: break-word; font-size: 12px; }
img { max-width: 100%; border: 1px solid #d0d7de; border-radius: 4px; }
"""


@dataclass
class ReportData:
    project: Project
    run: TestRun
    bugs: list[Bug]
    steps: list[Step]
    images: dict[Any, bytes] = field(default_factory=dict)  # screenshot id -> JPEG
    generated_at: datetime | None = None


def e(value: object) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def when(value: datetime | None) -> str:
    return value.strftime("%Y-%m-%d %H:%M:%S UTC") if value else "-"


def duration(run: TestRun) -> str:
    if run.started_at is None or run.finished_at is None:
        return "-"
    seconds = int((run.finished_at - run.started_at).total_seconds())
    return f"{seconds // 60} min {seconds % 60} s"


def describe(action: dict[str, Any]) -> str:
    """A short, readable description of a stored action."""
    kind = str(action.get("type", "none"))
    target = action.get("element_id")
    details = {
        "navigate": f"go to {action.get('url', '')}",
        "click": f"click {target}",
        "type": f"type {json.dumps(action.get('text', ''))} into {target}",
        "select": f"select {json.dumps(action.get('option', ''))} in {target}",
        "fill": "fill "
        + ", ".join(
            f"{f.get('element_id')}={json.dumps(str(f.get('value', ''))[:60])}"
            for f in action.get("fields") or []
            if isinstance(f, dict)
        )
        + (" and submit" if action.get("submit", True) else ""),
        "scroll": f"scroll {action.get('direction', '')}",
        "back": "go back",
    }
    return details.get(kind, kind)


def image(data: bytes | None, alt: str) -> str:
    if not data:
        return ""
    encoded = base64.b64encode(data).decode()
    return f'<p><img src="data:image/jpeg;base64,{encoded}" alt="{e(alt)}"></p>'


def render_html(data: ReportData) -> str:
    run, project = data.run, data.project
    severities = Counter(b.severity for b in data.bugs)
    categories = Counter(b.category for b in data.bugs)
    config = run.config
    parts: list[str] = [
        "<!DOCTYPE html>",
        '<html lang="en"><head><meta charset="utf-8">',
        f'<meta http-equiv="Content-Security-Policy" content="{CSP}">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f"<title>Bug Hunter report: {e(project.name)}</title>",
        f"<style>{STYLE}</style></head><body>",
        f"<h1>Bug Hunter report: {e(project.name)}</h1>",
        f'<p class="muted">{e(project.base_url)} · run {e(run.id)}'
        f" · generated {e(when(data.generated_at))}</p>",
        "<h2>Summary</h2><table>",
        f"<tr><th>Status</th><td>{e(run.status.value)}"
        + (f" ({e(run.error)})" if run.error else "")
        + "</td></tr>",
        f"<tr><th>Started</th><td>{e(when(run.started_at))}</td></tr>",
        f"<tr><th>Duration</th><td>{e(duration(run))}</td></tr>",
        f"<tr><th>Steps</th><td>{run.steps_count} (limit {e(config.get('max_steps'))})</td></tr>",
        f"<tr><th>Bugs</th><td>{len(data.bugs)}: "
        + ", ".join(f"{severities[s]} {s.value}" for s in SEVERITIES)
        + "</td></tr>",
        "<tr><th>By category</th><td>"
        + ", ".join(f"{categories[c]} {c.value}" for c in BugCategory)
        + "</td></tr>",
        f"<tr><th>LLM</th><td>{e(config.get('llm_provider'))}: {run.llm_calls} calls, "
        f"{run.llm_fallbacks} fallbacks, {run.invalid_llm_outputs} invalid outputs</td></tr>",
    ]
    if config.get("focus"):
        parts.append(f"<tr><th>Focus</th><td>{e(config['focus'])}</td></tr>")
    parts.append("</table>")

    parts.append("<h2>Bugs</h2>")
    if not data.bugs:
        parts.append('<p class="muted">No bugs were found.</p>')
    for number, bug in enumerate(data.bugs, 1):
        parts += [
            '<section class="bug">',
            f'<h3><span class="sev sev-{e(bug.severity.value)}">{e(bug.severity.value)}</span>'
            f"BUG-{number:02d}: {e(bug.title)}</h3>",
            f'<p class="muted">{e(bug.category.value)} · detector {e(bug.detector)}'
            f" · seen {bug.occurrences} times · {e(bug.url)}"
            + (f" · triage: {e(bug.triage.value)}" if bug.triage.value != "untriaged" else "")
            + "</p>",
        ]
        if bug.description:
            parts.append(f"<p>{e(bug.description)}</p>")
        if bug.repro_steps:
            parts.append(
                "<p><strong>Steps to reproduce</strong></p><ol>"
                + "".join(f"<li>{e(s)}</li>" for s in bug.repro_steps)
                + "</ol>"
            )
        if bug.evidence:
            evidence = json.dumps(bug.evidence, indent=2, ensure_ascii=False, default=str)
            parts.append(f"<p><strong>Evidence</strong></p><pre>{e(evidence)}</pre>")
        parts.append(image(data.images.get(bug.screenshot_id), f"Screenshot of {bug.title}"))
        parts.append("</section>")

    parts.append("<h2>Steps</h2>")
    if data.steps:
        parts.append("<table><tr><th>#</th><th>Action</th><th>Page</th><th>Result</th></tr>")
        for step in data.steps:
            result = step.outcome.value + (f": {step.error}" if step.error else "")
            parts.append(
                f"<tr><td>{step.idx}</td><td>{e(describe(step.action))}</td>"
                f"<td>{e(step.url)}</td><td>{e(result)}</td></tr>"
            )
        parts.append("</table>")
    else:
        parts.append('<p class="muted">No steps were recorded.</p>')
    parts.append("</body></html>")
    return "\n".join(parts)


def render_pdf(document: str) -> bytes:
    """The HTML report as PDF. Only data: URIs may be loaded; nothing is fetched."""
    from weasyprint import HTML  # imported on use: it loads native libraries (Pango)
    from weasyprint.urls import URLFetcher

    fetcher = URLFetcher(allowed_protocols={"data"}, allow_redirects=False)
    pdf: bytes = HTML(string=document, url_fetcher=fetcher).write_pdf()
    return pdf
