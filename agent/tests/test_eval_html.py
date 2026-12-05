"""The evaluation summary page: charts, table views, escaping and the script ban."""

from bughunter_agent.eval_html import MAX_SERIES, bar_path, grouped_bars, legend, summary_html
from bughunter_agent.evaluation import load_truth, summarise
from tests.helpers import TRUTH
from tests.test_evaluation import META, record

TRUTH_BUGS = load_truth(TRUTH)


def page(configs: list[str], false_positive: str = "fp") -> str:
    records = [record(c, ["CON-1"], fps=1) for c in configs]
    for r in records:
        r.score.false_positives[:] = [false_positive]
    summaries = [summarise(c, records, TRUTH_BUGS) for c in configs]
    return summary_html(META, TRUTH_BUGS, records, summaries)


def test_page_has_charts_tables_and_no_scripts() -> None:
    html = page(["ai", "random"])
    assert html.startswith("<!DOCTYPE html>")
    assert "default-src 'none'" in html
    assert "<script" not in html
    assert html.count("<svg") == 2
    assert html.count("Table view") == 2
    assert 'class="legend"' in html
    assert "<title>ai: Recall 5%</title>" in html
    assert "ground truth 1.1.0" in html


def test_untrusted_titles_are_escaped() -> None:
    html = page(["ai"], false_positive="<img src=x onerror=alert(1)>")
    assert "<img src=x" not in html
    assert "&lt;img src=x onerror=alert(1)&gt;" in html


def test_one_configuration_needs_no_legend() -> None:
    assert 'class="legend"' not in page(["ai"])


def test_at_most_four_series_are_drawn() -> None:
    html = page(["ai", "random", "ai-visual", "ai-no-judges", "extra"])
    assert MAX_SERIES == 4
    assert "<title>extra:" not in html  # the table of all measures still lists it
    assert ">extra<" in html


def test_bar_shapes() -> None:
    assert bar_path(10, 0, 0, 14) == ""
    assert bar_path(10, 0, 100, 14).startswith("M10.0,0.0h96.0a4,4")
    assert "a2.0,2.0" in bar_path(10, 0, 2.0, 14)  # a tiny bar keeps a valid radius
    svg = grouped_bars(["Recall"], [("ai", [None])], title="t")
    assert "n/a" in svg
    assert "<path" not in svg


def test_legend_escapes_names() -> None:
    assert "&lt;b&gt;" in legend(["<b>"])
