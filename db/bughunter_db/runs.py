"""What the API and the worker must agree on about a run, outside the tables: Redis key and
channel names, the queued job, and the live-event format (ADR 0006).

Kept here, next to the models, so the two processes cannot drift apart.
"""

import json
import logging
import uuid
from datetime import UTC, datetime
from typing import Any, Literal, Protocol

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from bughunter_db.enums import FINISHED_STATUSES, RunStatus
from bughunter_db.models import RunEvent, TestRun

log = logging.getLogger(__name__)

# --- the job ---------------------------------------------------------------------------

JOB_FUNCTION = "execute_run"


def job_id(run_id: uuid.UUID) -> str:
    """ARQ job id: one job per run, so enqueuing twice cannot start the run twice."""
    return f"run:{run_id}"


# --- Redis keys and channel ------------------------------------------------------------


def cancel_key(run_id: uuid.UUID) -> str:
    """Set by the API to ask the worker to stop the run (FR-9)."""
    return f"bh:run:{run_id}:cancel"


def heartbeat_key(run_id: uuid.UUID) -> str:
    """Refreshed by the worker while the run is alive; missing means the run is orphaned."""
    return f"bh:run:{run_id}:heartbeat"


def channel(run_id: uuid.UUID) -> str:
    """Redis pub/sub channel of the run's live events (ADR 0006)."""
    return f"run:{run_id}"


CANCEL_TTL_S = 24 * 3600  # long enough for any run; the key cleans itself up

# --- events ----------------------------------------------------------------------------

EventType = Literal["run.status", "step.completed", "bug.found", "run.finished"]


class Publisher(Protocol):
    """The one Redis method the event log needs (redis.asyncio.Redis satisfies it; redis-py 5
    types it as a plain method returning an awaitable)."""

    def publish(self, channel: Any, message: Any, **kwargs: Any) -> Any: ...


def event(
    run_id: uuid.UUID, seq: int, type_: EventType, data: dict[str, Any], ts: datetime
) -> dict[str, Any]:
    """A RunEvent as in docs/architecture/schemas/run-event.schema.json."""
    return {
        "run_id": str(run_id),
        "seq": seq,
        "ts": ts.astimezone(UTC).isoformat().replace("+00:00", "Z"),
        "type": type_,
        "data": data,
    }


async def last_seq(session: AsyncSession, run_id: uuid.UUID) -> int:
    """The highest stored seq of a run (0 if none)."""
    value = await session.scalar(
        select(func.coalesce(func.max(RunEvent.seq), 0)).where(RunEvent.run_id == run_id)
    )
    return int(value or 0)


def store_event(session: AsyncSession, payload: dict[str, Any]) -> None:
    """Add the event to the session; the caller commits, then publishes (store first, so a
    client that reconnects can always replay it)."""
    session.add(
        RunEvent(
            run_id=uuid.UUID(payload["run_id"]),
            seq=payload["seq"],
            type=payload["type"],
            payload=payload,
        )
    )


async def finish(
    session: AsyncSession,
    run_id: uuid.UUID,
    *,
    expected: RunStatus,
    status: RunStatus,
    message: str | None,
    now: datetime,
    values: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """End a run that is still in ``expected`` status, with its two closing events.

    The UPDATE is conditional, so when two parties race to end a run (the worker, orphan
    recovery, a user cancelling a queued run) exactly one succeeds. Returns the events to
    publish after the caller commits, or ``[]`` if the run was no longer in ``expected``.
    """
    if status not in FINISHED_STATUSES:
        raise ValueError(f"{status} is not a final status")
    error = message if status is RunStatus.FAILED else None
    row = (
        await session.execute(
            update(TestRun)
            .where(TestRun.id == run_id, TestRun.status == expected)
            .values(status=status, error=error, finished_at=now, **(values or {}))
            .returning(TestRun.steps_count, TestRun.bugs_count)
        )
    ).one_or_none()
    if row is None:
        return []
    seq = await last_seq(session, run_id)
    status_data: dict[str, Any] = {"status": status.value}
    if message:
        status_data["message"] = message
    finished_data: dict[str, Any] = {"status": status.value, "steps": row[0], "bugs": row[1]}
    if error:
        finished_data["error"] = error
    payloads = [
        event(run_id, seq + 1, "run.status", status_data, now),
        event(run_id, seq + 2, "run.finished", finished_data, now),
    ]
    for payload in payloads:
        store_event(session, payload)
    return payloads


async def publish_all(publisher: Publisher, payloads: list[dict[str, Any]]) -> None:
    """Publish stored events in order. Live updates are best effort: a client that misses
    one replays it from the stored log (ADR 0006), so a Redis error is not raised."""
    for payload in payloads:
        try:
            await publisher.publish(channel(uuid.UUID(payload["run_id"])), json.dumps(payload))
        except Exception as exc:
            log.warning("could not publish %s event %s: %s", payload["type"], payload["seq"], exc)
