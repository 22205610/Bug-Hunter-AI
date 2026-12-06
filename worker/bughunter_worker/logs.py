"""Structured JSON logs with the run id on every line (NFR-14, T-6).

The run id lives in a context variable set by the job, so every log line written while the
run executes carries it, including the agent library's own lines (same asyncio task).
"""

import json
import logging
import sys
from collections.abc import Callable
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any

run_id_var: ContextVar[str | None] = ContextVar("run_id", default=None)
# Replaces a run's saved login values in every log line written while the run executes
# (ADR 0017): an exception message or a URL can carry what a page echoed back.
redact_var: ContextVar[Callable[[str], str] | None] = ContextVar("redact", default=None)


class RedactingFormatter(logging.Formatter):
    """Redacts the whole formatted line, message and traceback alike."""

    def format(self, record: logging.LogRecord) -> str:
        text = super().format(record)
        redact = redact_var.get()
        return redact(text) if redact else text


class RunIdFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.run_id = run_id_var.get()
        return True


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat().replace("+00:00", "Z"),
            "level": record.levelname.lower(),
            "logger": record.name,
            "message": record.getMessage(),
        }
        run_id = getattr(record, "run_id", None)
        if run_id:
            entry["run_id"] = run_id
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        text = json.dumps(entry, ensure_ascii=False)
        redact = redact_var.get()
        return redact(text) if redact else text


OWN_HANDLERS = ("arq",)
TEXT_FORMAT = "%(asctime)s %(levelname)s %(name)s run=%(run_id)s %(message)s"


def setup(level: str = "INFO", fmt: str = "json") -> None:
    """Configure the root logger once (the worker's on_startup calls this)."""
    handler = logging.StreamHandler(sys.stdout)
    handler.addFilter(RunIdFilter())
    handler.setFormatter(JsonFormatter() if fmt == "json" else RedactingFormatter(TEXT_FORMAT))
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level.upper())
    # The arq command installs its own plain-text handler; its lines reach the root handler
    # anyway, so without this each would be printed twice, once not as JSON.
    for name in OWN_HANDLERS:
        logger = logging.getLogger(name)
        logger.handlers.clear()
        logger.propagate = True
