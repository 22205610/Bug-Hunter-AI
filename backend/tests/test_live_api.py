"""WebSocket /api/ws/runs/{id} (FR-27, ADR 0006): replay, then live events, each once and in
order; who may connect. The worker is simulated: store the event, then publish it."""

import asyncio
import json
import uuid
from contextlib import AbstractAsyncContextManager
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi import WebSocketDisconnect as WebSocketDisconnectError
from httpx import AsyncClient
from httpx_ws import AsyncWebSocketSession, WebSocketDisconnect, aconnect_ws
from httpx_ws.transport import ASGIWebSocketTransport
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from bughunter_api.api import live
from bughunter_api.config import Settings
from bughunter_db.enums import BugCategory, RunStatus, Severity
from bughunter_db.runs import channel, event, store_event
from tests.conftest import ORIGIN
from tests.seed import NOW, SeededRun, seed_run
from tests.test_auth_api import register
from tests.test_projects_api import create

Message = dict[str, Any]


@pytest.fixture
async def dana(client: AsyncClient) -> AsyncClient:
    await register(client)
    return client


def ws_client(app: FastAPI, cookies: Any = None) -> AsyncClient:
    """Speaks WebSocket to the app. Opened inside each test, not in a fixture: its transport
    runs an anyio task group, which must be closed by the task that opened it."""
    return AsyncClient(
        transport=ASGIWebSocketTransport(app), base_url="https://test", cookies=cookies
    )


async def seeded(db: AsyncSession, dana: AsyncClient, settings: Settings, **kw: Any) -> SeededRun:
    project = (await create(dana))["id"]
    return await seed_run(
        db, project, settings.screenshot_dir, bugs=[("x", Severity.HIGH, BugCategory.CONSOLE)], **kw
    )


def connect(
    path: str, client: AsyncClient, **kwargs: Any
) -> AbstractAsyncContextManager[AsyncWebSocketSession]:
    return aconnect_ws(path, client, **kwargs)


def close_code(exc: BaseException) -> int | None:
    """The close code inside a (possibly grouped) WebSocketDisconnect."""
    if isinstance(exc, WebSocketDisconnect):
        return int(exc.code)
    if isinstance(exc, BaseExceptionGroup):
        for inner in exc.exceptions:
            if (code := close_code(inner)) is not None:
                return code
    return None


def url(run_id: uuid.UUID, after_seq: int = 0) -> str:
    return f"/api/ws/runs/{run_id}?after_seq={after_seq}"


async def receive_all(ws: AsyncWebSocketSession) -> tuple[list[Message], int]:
    """Messages until the server closes; and the close code."""
    received: list[Message] = []
    while True:
        try:
            received.append(await asyncio.wait_for(ws.receive_json(), 10))
        except WebSocketDisconnect as exc:
            return received, exc.code


class Worker:
    """Writes events the way the worker does: stored, committed, then published."""

    def __init__(self, db: AsyncSession, redis: Redis, run_id: uuid.UUID, next_seq: int) -> None:
        self.db, self.redis, self.run_id, self.seq = db, redis, run_id, next_seq

    def make(self, type_: str, data: dict[str, Any]) -> Message:
        payload = event(self.run_id, self.seq, type_, data, NOW)  # type: ignore[arg-type]
        self.seq += 1
        return payload

    async def store(self, payload: Message) -> None:
        store_event(self.db, payload)
        await self.db.commit()

    async def publish(self, payload: Message) -> None:
        await self.redis.publish(channel(self.run_id), json.dumps(payload))

    async def emit(self, type_: str, data: dict[str, Any]) -> Message:
        payload = self.make(type_, data)
        await self.store(payload)
        await self.publish(payload)
        return payload

    async def finish(self) -> list[Message]:
        return [
            await self.emit("run.status", {"status": "completed"}),
            await self.emit("run.finished", {"status": "completed", "steps": 3, "bugs": 1}),
        ]


async def subscribed(redis: Redis, run_id: uuid.UUID) -> None:
    """Wait until the server is listening on the run's channel."""
    for _ in range(200):
        if (await redis.pubsub_numsub(channel(run_id)))[0][1] > 0:
            return
        await asyncio.sleep(0.01)
    raise AssertionError("the server never subscribed")


def step(index: int) -> dict[str, Any]:
    return {
        "index": index,
        "url": "http://shop.test/",
        "action": {"type": "back"},
        "outcome": "success",
        "duration_ms": 5,
    }


class TestReplay:
    async def test_a_finished_run_is_replayed_then_closed(
        self, app: FastAPI, dana: AsyncClient, db: AsyncSession, settings: Settings
    ) -> None:
        run = await seeded(db, dana, settings)
        stored = (await dana.get(f"/api/runs/{run.id}/events")).json()

        async with ws_client(app, dana.cookies) as c, connect(url(run.id), c) as ws:
            received, code = await receive_all(ws)

        assert received == stored
        assert code == live.CLOSE_FINISHED

    async def test_reconnecting_sends_only_what_was_missed(
        self, app: FastAPI, dana: AsyncClient, db: AsyncSession, settings: Settings
    ) -> None:
        run = await seeded(db, dana, settings)

        async with (
            ws_client(app, dana.cookies) as c,
            connect(url(run.id, after_seq=4), c) as ws,
        ):
            received, _ = await receive_all(ws)

        assert received[0]["seq"] == 5
        assert received[-1]["type"] == "run.finished"


class TestLive:
    async def test_events_arrive_once_in_order_and_the_socket_closes_at_the_end(
        self,
        app: FastAPI,
        dana: AsyncClient,
        db: AsyncSession,
        settings: Settings,
        redis: Redis,
    ) -> None:
        run = await seeded(db, dana, settings, status=RunStatus.RUNNING)
        stored = (await dana.get(f"/api/runs/{run.id}/events")).json()
        worker = Worker(db, redis, run.id, len(stored) + 1)

        async with ws_client(app, dana.cookies) as c, connect(url(run.id), c) as ws:
            replayed = [await ws.receive_json() for _ in stored]
            await subscribed(redis, run.id)
            first = await worker.emit("step.completed", step(4))
            await worker.publish(first)  # published twice: must arrive once
            # Missed publish: stored but never published; the next one reveals the gap.
            missed = worker.make("step.completed", step(5))
            await worker.store(missed)
            after_gap = await worker.emit("step.completed", step(6))
            end = await worker.finish()
            rest, code = await receive_all(ws)

        assert replayed == stored
        assert rest == [first, missed, after_gap, *end]
        assert code == live.CLOSE_FINISHED

    async def test_a_lost_publish_is_found_in_the_log(
        self,
        app: FastAPI,
        dana: AsyncClient,
        db: AsyncSession,
        settings: Settings,
        redis: Redis,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Nothing else is published after it, so only the periodic re-read finds it."""
        monkeypatch.setattr(live, "POLL_S", 0.05)
        monkeypatch.setattr(live, "RESYNC_POLLS", 2)
        run = await seeded(db, dana, settings, status=RunStatus.RUNNING)
        stored = (await dana.get(f"/api/runs/{run.id}/events")).json()
        worker = Worker(db, redis, run.id, len(stored) + 1)

        async with (
            ws_client(app, dana.cookies) as c,
            connect(url(run.id, after_seq=len(stored)), c) as ws,
        ):
            await subscribed(redis, run.id)
            silent = [
                worker.make("run.status", {"status": "completed"}),
                worker.make("run.finished", {"status": "completed", "steps": 3, "bugs": 1}),
            ]
            for payload in silent:
                await worker.store(payload)
            received, code = await receive_all(ws)

        assert received == silent
        assert code == live.CLOSE_FINISHED

    async def test_a_client_that_leaves_is_unsubscribed(
        self,
        app: FastAPI,
        dana: AsyncClient,
        db: AsyncSession,
        settings: Settings,
        redis: Redis,
    ) -> None:
        run = await seeded(db, dana, settings, status=RunStatus.RUNNING)

        async with ws_client(app, dana.cookies) as c, connect(url(run.id, after_seq=999), c):
            await subscribed(redis, run.id)

        for _ in range(300):
            if (await redis.pubsub_numsub(channel(run.id)))[0][1] == 0:
                return
            await asyncio.sleep(0.01)
        raise AssertionError("still subscribed after the client left")


class TestWhoMayConnect:
    async def test_without_login_the_socket_is_closed_with_4401(
        self, app: FastAPI, dana: AsyncClient, db: AsyncSession, settings: Settings
    ) -> None:
        run = await seeded(db, dana, settings)
        async with ws_client(app) as anon, connect(url(run.id), anon) as ws:
            received, code = await receive_all(ws)

        assert (received, code) == ([], live.CLOSE_UNAUTHORIZED)

    async def test_someone_elses_run_is_closed_with_4404(
        self, app: FastAPI, dana: AsyncClient, db: AsyncSession, settings: Settings
    ) -> None:
        run = await seeded(db, dana, settings)
        async with ws_client(app) as eve:
            await register(eve, "eve@example.com")
            async with connect(url(run.id), eve) as ws:
                received, code = await receive_all(ws)

        assert (received, code) == ([], live.CLOSE_NOT_FOUND)

    async def test_an_unknown_run_is_closed_with_4404(
        self, app: FastAPI, dana: AsyncClient
    ) -> None:
        async with ws_client(app, dana.cookies) as c, connect(url(uuid.uuid4()), c) as ws:
            _, code = await receive_all(ws)

        assert code == live.CLOSE_NOT_FOUND

    async def test_the_dashboard_origin_may_connect(
        self, app: FastAPI, dana: AsyncClient, db: AsyncSession, settings: Settings
    ) -> None:
        run = await seeded(db, dana, settings)

        async with (
            ws_client(app, dana.cookies) as c,
            connect(url(run.id), c, headers={"origin": ORIGIN}) as ws,
        ):
            received, code = await receive_all(ws)

        assert received
        assert code == live.CLOSE_FINISHED

    async def test_another_sites_page_is_refused_at_the_handshake(
        self, app: FastAPI, dana: AsyncClient, db: AsyncSession, settings: Settings
    ) -> None:
        """Cross-site WebSocket hijacking: the browser would send Dana's cookie."""
        run = await seeded(db, dana, settings)

        evil = {"origin": "https://evil.example"}
        async with ws_client(app, dana.cookies) as c:
            with pytest.raises(BaseException) as refused:  # noqa: PT011 - unwrapped below
                async with connect(url(run.id), c, headers=evil):
                    pass  # pragma: no cover

        # Closed before accept: a server answers the handshake with HTTP 403; the in-process
        # transport reports it as a close with the policy code.
        assert close_code(refused.value) == live.CLOSE_POLICY


class TestRobustness:
    async def test_messages_from_the_client_are_ignored(
        self, app: FastAPI, dana: AsyncClient, db: AsyncSession, settings: Settings, redis: Redis
    ) -> None:
        run = await seeded(db, dana, settings, status=RunStatus.RUNNING)
        stored = (await dana.get(f"/api/runs/{run.id}/events")).json()
        worker = Worker(db, redis, run.id, len(stored) + 1)

        async with (
            ws_client(app, dana.cookies) as c,
            connect(url(run.id, after_seq=len(stored)), c) as ws,
        ):
            await subscribed(redis, run.id)
            await ws.send_text("hello?")
            end = await worker.finish()
            received, code = await receive_all(ws)

        assert received == end
        assert code == live.CLOSE_FINISHED

    async def test_a_client_gone_while_sending_ends_the_stream_cleanly(
        self,
        app: FastAPI,
        dana: AsyncClient,
        db: AsyncSession,
        settings: Settings,
        redis: Redis,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        run = await seeded(db, dana, settings, status=RunStatus.RUNNING)

        attempts: list[int] = []

        async def gone(self: live.Relay, payload: Message) -> None:
            attempts.append(payload["seq"])
            raise WebSocketDisconnectError(1006)

        monkeypatch.setattr(live.Relay, "send", gone)
        async with ws_client(app, dana.cookies) as c, connect(url(run.id), c):
            # The server stops at the first failed send and lets go of the channel. (It does
            # not close the socket: the client is gone. A real server then drops the
            # connection; the in-process transport just leaves it open.)
            for _ in range(300):
                if attempts and (await redis.pubsub_numsub(channel(run.id)))[0][1] == 0:
                    break
                await asyncio.sleep(0.01)

        assert attempts == [1]
        assert (await redis.pubsub_numsub(channel(run.id)))[0][1] == 0
