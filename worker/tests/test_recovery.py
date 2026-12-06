"""Orphaned runs are ended as failed (T-6, NFR-6); live and waiting runs are left alone."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta

from arq.connections import ArqRedis
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from bughunter_db import RunEvent, TestRun
from bughunter_db.enums import RunStatus
from bughunter_db.runs import JOB_FUNCTION, event, heartbeat_key, job_id, store_event
from bughunter_worker.recovery import JOB_LOST, WORKER_LOST, recover_orphans
from tests.conftest import REDIS_URL, new_run

Sessions = async_sessionmaker[AsyncSession]
NOW = datetime.now(UTC)
LONG_AGO = NOW - timedelta(minutes=10)
URL = "http://shop.test"


async def recover(sessions: Sessions, redis: Redis) -> list[uuid.UUID]:
    return await recover_orphans(
        sessions, redis, now=NOW, heartbeat_ttl_s=30, queued_lost_after_s=300
    )


async def state(sessions: Sessions, run_id: uuid.UUID) -> tuple[RunStatus, str | None]:
    async with sessions() as session:
        run = await session.get(TestRun, run_id)
        assert run is not None
        return run.status, run.error


async def test_a_running_run_without_heartbeat_fails_and_keeps_its_events(
    sessions: Sessions, redis: Redis
) -> None:
    run_id = await new_run(sessions, URL, status=RunStatus.RUNNING, started_at=LONG_AGO)
    async with sessions() as session:
        store_event(session, event(run_id, 1, "run.status", {"status": "running"}, LONG_AGO))
        await session.commit()
    pubsub = redis.pubsub()
    await pubsub.subscribe(f"run:{run_id}")

    assert await recover(sessions, redis) == [run_id]

    assert await state(sessions, run_id) == (RunStatus.FAILED, WORKER_LOST)
    async with sessions() as session:
        log = (
            await session.scalars(
                select(RunEvent.payload).where(RunEvent.run_id == run_id).order_by(RunEvent.seq)
            )
        ).all()
    assert [(e["seq"], e["type"]) for e in log] == [
        (1, "run.status"),
        (2, "run.status"),
        (3, "run.finished"),
    ]
    assert log[2]["data"]["error"] == WORKER_LOST
    messages = []
    for _ in range(10):
        message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=0.5)
        if message is not None:
            messages.append(message)
        if len(messages) == 2:
            break
    await pubsub.aclose()  # type: ignore[no-untyped-call]
    assert len(messages) == 2


async def test_a_running_run_with_a_heartbeat_is_alive(sessions: Sessions, redis: Redis) -> None:
    run_id = await new_run(sessions, URL, status=RunStatus.RUNNING, started_at=LONG_AGO)
    await redis.set(heartbeat_key(run_id), "1", ex=30)

    assert await recover(sessions, redis) == []
    assert (await state(sessions, run_id))[0] is RunStatus.RUNNING


async def test_a_run_that_just_started_is_left_alone(sessions: Sessions, redis: Redis) -> None:
    await new_run(sessions, URL, status=RunStatus.RUNNING, started_at=NOW)

    assert await recover(sessions, redis) == []


async def test_an_old_queued_run_whose_job_vanished_fails(sessions: Sessions, redis: Redis) -> None:
    run_id = await new_run(sessions, URL, created_at=LONG_AGO)

    assert await recover(sessions, redis) == [run_id]
    assert await state(sessions, run_id) == (RunStatus.FAILED, JOB_LOST)


async def test_an_old_queued_run_still_waiting_for_a_worker_is_kept(
    sessions: Sessions, redis: Redis
) -> None:
    run_id = await new_run(sessions, URL, created_at=LONG_AGO)
    arq = ArqRedis.from_url(REDIS_URL)
    try:
        assert await arq.enqueue_job(JOB_FUNCTION, str(run_id), _job_id=job_id(run_id))
        assert await recover(sessions, redis) == []
    finally:
        await arq.aclose()
    assert (await state(sessions, run_id))[0] is RunStatus.QUEUED


async def test_a_recent_queued_run_is_left_alone(sessions: Sessions, redis: Redis) -> None:
    await new_run(sessions, URL)

    assert await recover(sessions, redis) == []


async def test_finished_runs_are_ignored(sessions: Sessions, redis: Redis) -> None:
    await new_run(sessions, URL, status=RunStatus.COMPLETED, created_at=LONG_AGO)

    assert await recover(sessions, redis) == []


async def test_two_workers_recovering_at_once_end_a_run_once(
    sessions: Sessions, redis: Redis
) -> None:
    run_id = await new_run(sessions, URL, status=RunStatus.RUNNING, started_at=LONG_AGO)

    first, second = await asyncio.gather(recover(sessions, redis), recover(sessions, redis))

    assert sorted([len(first), len(second)]) == [0, 1]
    async with sessions() as session:
        types = (
            await session.scalars(select(RunEvent.type).where(RunEvent.run_id == run_id))
        ).all()
    assert sorted(types) == ["run.finished", "run.status"]
