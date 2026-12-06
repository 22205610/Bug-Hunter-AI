"""Structured logs (NFR-14, T-6): one JSON object per line, with the run id when there is one."""

import json
import logging
import sys

import pytest

from bughunter_worker import logs


def record(message: str = "hello %s", *args: object, exc: bool = False) -> logging.LogRecord:
    exc_info = None
    if exc:
        try:
            raise ValueError("bad value")
        except ValueError:
            exc_info = sys.exc_info()
    rec = logging.LogRecord("bughunter.test", logging.WARNING, __file__, 1, message, args, exc_info)
    logs.RunIdFilter().filter(rec)
    return rec


def test_json_line_without_a_run() -> None:
    line = json.loads(logs.JsonFormatter().format(record("hello %s", "world")))

    assert line.keys() == {"ts", "level", "logger", "message"}
    assert (line["level"], line["logger"], line["message"]) == (
        "warning",
        "bughunter.test",
        "hello world",
    )
    assert line["ts"].endswith("Z")


def test_json_line_carries_the_run_id_and_the_exception() -> None:
    token = logs.run_id_var.set("run-123")
    try:
        line = json.loads(logs.JsonFormatter().format(record(exc=True)))
    finally:
        logs.run_id_var.reset(token)

    assert line["run_id"] == "run-123"
    assert "ValueError: bad value" in line["exception"]


@pytest.mark.parametrize(
    ("fmt", "formatter"), [("json", logs.JsonFormatter), ("text", logs.RedactingFormatter)]
)
def test_setup_installs_one_handler(fmt: str, formatter: type) -> None:
    root = logging.getLogger()
    saved = (root.handlers[:], root.level)
    try:
        logs.setup("debug", fmt)
        assert len(root.handlers) == 1
        assert type(root.handlers[0].formatter) is formatter
        assert root.level == logging.DEBUG
    finally:
        root.handlers[:], level = saved
        root.setLevel(level)


def test_setup_routes_arq_lines_through_the_one_handler() -> None:
    root, arq = logging.getLogger(), logging.getLogger("arq")
    saved = (root.handlers[:], root.level, arq.handlers[:], arq.propagate)
    arq.addHandler(logging.StreamHandler())  # what "arq" installs
    try:
        logs.setup("info", "json")
        assert arq.handlers == []
        assert arq.propagate is True
    finally:
        root.handlers[:], level, arq.handlers[:], arq.propagate = saved
        root.setLevel(level)


def test_text_lines_show_the_run_id() -> None:
    token = logs.run_id_var.set("run-9")
    try:
        text = logging.Formatter(logs.TEXT_FORMAT).format(record("step done"))
    finally:
        logs.run_id_var.reset(token)

    assert "run=run-9 step done" in text
