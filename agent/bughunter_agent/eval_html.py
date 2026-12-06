"""The evaluation summary as one self-contained HTML page with charts (US-29).

Charts are inline SVG built from the summary numbers: grouped horizontal bars, one colour
per configuration in a fixed, colour-vision-checked order, a legend, the value at each bar
tip, a native tooltip per bar and a table view under every chart. No scripts: the page shows
bug titles written by the tested site or an LLM, so it escapes everything and its Content
Security Policy forbids scripts, like the run reports."""

import html
from collections.abc import Mapping, Sequence
from typing import Any

from bughunter_agent.evaluation import (
    CATEGORIES,
    ConfigSummary,
    PlantedBug,
    RunRecord,
    num,
    pct,
    pp,
)

MAX_SERIES = 4  # the palette's adjacent-pair checks are validated for these slots
CSP = "default-src 'none'; style-src 'unsafe-inline'"

STYLE = """
.viz-root{color-scheme:light;--surface-1:#ffffff;--page:#f9f9f9;--text-primary:#191919;
  --text-secondary:#666666;--grid:#e7e7e7;--axis:#c2c2c2;--border:rgba(11,11,11,.10);
  --series-1:#257de0;--series-2:#f47230;--series-3:#00b894;--series-4:#f2a600}
@media (prefers-color-scheme:dark){:root:where(:not([data-theme="light"])) .viz-root{
  color-scheme:dark;--surface-1:#191919;--page:#0b0b0b;--text-primary:#efefef;
  --text-secondary:#9c9c9c;--grid:#303030;--axis:#474747;--border:rgba(255,255,255,.10);
  --series-1:#338ced;--series-2:#e76624;--series-3:#00a888;--series-4:#d28e05}}
body{margin:0}
.viz-root{background:var(--page);color:var(--text-primary);
  font:15px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif;min-height:100vh}
main{max-width:1000px;margin:0 auto;padding:2rem 1rem}
h1{font-size:1.5rem;margin:0 0 .25rem}h2{font-size:1.15rem;margin:2.5rem 0 .25rem}
.sub{color:var(--text-secondary);margin:0 0 1rem}
.card h2{margin-top:0}
.card{background:var(--surface-1);border:1px solid var(--border);border-radius:8px;
  padding:1rem 1.25rem;margin:1rem 0}
.legend{display:flex;gap:1.25rem;flex-wrap:wrap;color:var(--text-secondary);font-size:13px;
  margin:.25rem 0 .5rem}
.legend span{display:inline-flex;align-items:center;gap:.4rem}
.swatch{width:12px;height:12px;border-radius:3px;display:inline-block}
svg text{fill:var(--text-secondary);font-size:12px}
svg .label{fill:var(--text-primary);font-size:13px}
svg .value{fill:var(--text-primary);font-size:12px;font-variant-numeric:tabular-nums}
table{border-collapse:collapse;width:100%;font-size:13px;margin:.5rem 0}
th,td{border-bottom:1px solid var(--grid);padding:.3rem .5rem;text-align:left}
td.n,th.n{text-align:right;font-variant-numeric:tabular-nums}
details{margin-top:.5rem;color:var(--text-secondary)}
details table{color:var(--text-primary)}
"""


def esc(value: object) -> str:
    return html.escape(str(value), quote=True)


def bar_path(x: float, y: float, width: float, height: float, radius: float = 4) -> str:
    """A bar from the baseline (square end) to its value (4 px rounded end)."""
    r = min(radius, width, height / 2)
    if width <= 0:
        return ""
    return (
        f"M{x:.1f},{y:.1f}h{width - r:.1f}a{r},{r} 0 0 1 {r},{r}v{height - 2 * r:.1f}"
        f"a{r},{r} 0 0 1 -{r},{r}h-{width - r:.1f}z"
    )


def grouped_bars(
    groups: Sequence[str],
    series: Sequence[tuple[str, Sequence[float | None]]],
    *,
    title: str,
) -> str:
    """Horizontal bars on one 0-100% axis: a row per group, a bar per series."""
    label_w, plot_w, value_w = 150, 440, 56
    bar_h, gap, group_pad, top = 14, 2, 16, 8
    n = len(series)
    group_h = n * bar_h + (n - 1) * gap
    height = top + len(groups) * (group_h + group_pad) + 24
    width = label_w + plot_w + value_w
    parts = [
        f'<svg role="img" aria-label="{esc(title)}" viewBox="0 0 {width} {height}" '
        f'width="100%" style="max-width:{width}px">'
    ]
    for tick in (0, 25, 50, 75, 100):
        x = label_w + plot_w * tick / 100
        stroke = "var(--axis)" if tick == 0 else "var(--grid)"
        parts.append(
            f'<line x1="{x}" x2="{x}" y1="{top - 4}" y2="{height - 20}" '
            f'stroke="{stroke}" stroke-width="1"/>'
            f'<text x="{x}" y="{height - 4}" text-anchor="middle">{tick}%</text>'
        )
    for g, group in enumerate(groups):
        y0 = top + g * (group_h + group_pad)
        parts.append(
            f'<text class="label" x="{label_w - 10}" y="{y0 + group_h / 2 + 4}" '
            f'text-anchor="end">{esc(group)}</text>'
        )
        for s, (name, values) in enumerate(series):
            value = values[g]
            y = y0 + s * (bar_h + gap)
            shown = "n/a" if value is None else f"{100 * value:.0f}%"
            tip = f"{name}: {group} {shown}"
            bar_w = 0.0 if value is None else plot_w * max(0.0, min(1.0, value))
            path = bar_path(label_w, y, bar_w, bar_h)
            parts.append(
                f"<g><title>{esc(tip)}</title>"
                f'<rect x="{label_w}" y="{y - 1}" width="{plot_w + value_w}" height="{bar_h + 2}" '
                'fill="transparent"/>'
                + (f'<path d="{path}" fill="var(--series-{s + 1})"/>' if path else "")
                + f'<text class="value" x="{label_w + bar_w + 6:.1f}" y="{y + bar_h - 3}">'
                f"{shown}</text></g>"
            )
    parts.append("</svg>")
    return "".join(parts)


def legend(names: Sequence[str]) -> str:
    items = "".join(
        f'<span><i class="swatch" style="background:var(--series-{i + 1})"></i>{esc(n)}</span>'
        for i, n in enumerate(names)
    )
    return f'<div class="legend">{items}</div>'


def table(header: Sequence[str], rows: Sequence[Sequence[object]], numeric_from: int = 1) -> str:
    head = "".join(
        f'<th class="{"n" if i >= numeric_from else ""}">{esc(h)}</th>'
        for i, h in enumerate(header)
    )
    body = "".join(
        "<tr>"
        + "".join(
            f'<td class="{"n" if i >= numeric_from else ""}">{esc(c)}</td>'
            for i, c in enumerate(row)
        )
        + "</tr>"
        for row in rows
    )
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def chart_card(
    title: str,
    subtitle: str,
    groups: Sequence[str],
    summaries: Sequence[ConfigSummary],
    values: Sequence[Sequence[float | None]],
) -> str:
    """``values[s][g]``: the value of configuration ``s`` in group ``g``."""
    shown = list(zip(summaries, values, strict=True))[:MAX_SERIES]
    names = [s.config for s, _ in shown]
    rows = [[group, *(pct(v[g]) for _, v in shown)] for g, group in enumerate(groups)]
    return (
        f'<section class="card"><h2>{esc(title)}</h2><p class="sub">{esc(subtitle)}</p>'
        + (legend(names) if len(names) >= 2 else "")
        + grouped_bars(groups, [(s.config, v) for s, v in shown], title=title)
        + "<details><summary>Table view</summary>"
        + table(["", *names], rows)
        + "</details></section>"
    )


def summary_html(
    meta: Mapping[str, Any],
    truth: Sequence[PlantedBug],
    records: Sequence[RunRecord],
    summaries: Sequence[ConfigSummary],
) -> str:
    holdout = ", ".join(b.id for b in truth if b.holdout) or "none"
    clean = f", {meta['clean_runs']} on the clean shop" if meta.get("clean_runs") else ""
    header = (
        f"{meta['target']} · {len(truth)} planted bugs (ground truth {meta.get('truth_version')}"
        f", holdout {holdout}) · {meta['runs']} runs per configuration{clean} · "
        f"{meta['steps']} steps, {meta['minutes']:g} min · seed {meta['seed']} · "
        f"started {meta['started_at']}"
    )
    overall = chart_card(
        "Recall and precision",
        "Mean recall per run, on all planted bugs and on the holdout bugs only; precision over "
        "all reports.",
        ["Recall", "Holdout recall", "Precision"],
        summaries,
        [[s.recall, s.recall_holdout, s.precision] for s in summaries],
    )
    per_category = chart_card(
        "Recall per category",
        "Share of each category's planted bugs found per run (mean).",
        list(CATEGORIES),
        summaries,
        [[s.by_category.get(c) for c in CATEGORIES] for s in summaries],
    )
    results = table(
        [
            "Configuration",
            "Recall",
            "Recall SD",
            "Seen",
            "Holdout",
            "Precision",
            "FP/run",
            "False alarms/clean run",
            "Mean time",
            "≤ 5 min",
            "LLM calls",
            "Failed",
        ],
        [
            [
                s.config,
                pct(s.recall),
                pp(s.recall_stdev),
                pct(s.recall_seen),
                pct(s.recall_holdout),
                pct(s.precision),
                num(s.false_positives_per_run),
                num(s.false_alarms_per_clean_run),
                f"{num(s.duration_s, 0)} s",
                pct(s.within_time_limit),
                num(s.llm_calls),
                s.failed_runs,
            ]
            for s in summaries
        ],
    )
    per_bug = table(
        ["Bug", "Title", *(s.config for s in summaries)],
        [
            [
                b.id,
                b.title + (" (holdout)" if b.holdout else ""),
                *(pct(s.detection_rate.get(b.id)) for s in summaries),
            ]
            for b in truth
        ],
        numeric_from=2,
    )
    runs = table(
        ["Configuration", "Shop", "Run", "Status", "Found", "FP", "Time", "Report"],
        [
            [
                r.config,
                r.target,
                r.run,
                r.status,
                ", ".join(r.score.found) or "-",
                len(r.score.false_positives),
                f"{r.duration_s:.0f} s",
                r.report_dir,
            ]
            for r in records
        ],
        numeric_from=5,
    )
    false_positives = [
        f"<li>{esc(r.config)} / {esc(r.target)} run {r.run}: {esc(t)}</li>"
        for r in records
        for t in r.score.false_positives
    ]
    return (
        "<!DOCTYPE html>"
        f'<html lang="en"><head><meta charset="utf-8">'
        f'<meta http-equiv="Content-Security-Policy" content="{CSP}">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>Bug Hunter evaluation</title><style>{STYLE}</style></head>"
        '<body><div class="viz-root"><main>'
        f'<h1>Bug Hunter evaluation</h1><p class="sub">{esc(header)}</p>'
        + overall
        + per_category
        + '<section class="card"><h2>All measures</h2><p class="sub">Recall SD: standard '
        "deviation across runs (NFR-7 target ≤ 15 pp). FP/run: reports matching no planted "
        "bug. ≤ 5 min: share of runs within the NFR-1 limit. Failed: runs that failed (no LLM or "
        "browser); one that failed before its first step is left out of every other column, "
        "one that failed part-way is scored on what it found.</p>"
        + results
        + "</section>"
        + '<section class="card"><h2>How often each planted bug was found</h2>'
        + per_bug
        + "</section>"
        + '<section class="card"><h2>Runs</h2>'
        + runs
        + "</section>"
        + (
            '<section class="card"><h2>False positives</h2><ul>'
            + "".join(false_positives)
            + "</ul></section>"
            if false_positives
            else ""
        )
        + "</main></div></body></html>\n"
    )
