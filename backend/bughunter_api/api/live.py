"""Live run events over WebSocket: ``/api/ws/runs/{runId}?after_seq=N`` (FR-27, ADR 0006).

Handshake:
- The ``Origin`` must be one of the allowed origins. Browsers attach cookies to WebSockets
  opened by any site, and CORS does not apply to them, so without this check another site
  could read a user's runs (cross-site WebSocket hijacking). Refused: HTTP 403.
- Then the access cookie and the run's owner are checked. Failures close the socket with
  4401 (not logged in) or 4404 (no such run for this user; another user's run looks the same).

Stream: subscribe first, replay stored events with ``seq > after_seq``, then forward live ones.
An event already sent is dropped; a gap (a missed publish) is filled from the stored log, which
is also re-checked every few seconds. The socket closes with 1000 after ``run.finished``.
"""

import asyncio
import contextlib
import json
import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from bughunter_api.api.runs import RunId
from bughunter_api.dependencies import ACCESS_COOKIE, build_auth
from bughunter_api.repositories.results import ResultRepository
from bughunter_api.repositories.runs import RunRepository
from bughunter_api.services.auth import NotAuthenticatedError
from bughunter_db.runs import channel

router = APIRouter()

CLOSE_FINISHED = 1000
CLOSE_POLICY = 1008
CLOSE_UNAUTHORIZED = 4401
CLOSE_NOT_FOUND = 4404
POLL_S = 1.0  # longest wait for a published event
RESYNC_POLLS = 5  # re-read the stored log after this many quiet polls


async def authorize(websocket: WebSocket, run_id: uuid.UUID) -> uuid.UUID | None:
    """The owner's id, or None after closing the socket with the reason."""
    state = websocket.app.state
    async with state.sessionmaker() as db:
        try:
            user, _ = await build_auth(state, db, state.settings).authenticate(
                websocket.cookies.get(ACCESS_COOKIE)
            )
        except NotAuthenticatedError:
            await websocket.close(CLOSE_UNAUTHORIZED, "not logged in")
            return None
        if await RunRepository(db, user.id).get(run_id) is None:
            await websocket.close(CLOSE_NOT_FOUND, "run not found")
            return None
        return user.id


class Relay:
    """Sends a run's events to one client in seq order, each once."""

    def __init__(
        self,
        websocket: WebSocket,
        sessions: async_sessionmaker[AsyncSession],
        owner_id: uuid.UUID,
        run_id: uuid.UUID,
        after_seq: int,
    ) -> None:
        self.websocket = websocket
        self.sessions = sessions
        self.owner_id = owner_id
        self.run_id = run_id
        self.sent = after_seq
        self.finished = False

    async def send(self, payload: dict[str, Any]) -> None:
        await self.websocket.send_json(payload)
        self.sent = payload["seq"]
        self.finished = payload["type"] == "run.finished"

    async def from_log(self) -> None:
        """Every stored event not sent yet (events are stored before they are published)."""
        async with self.sessions() as db:
            stored = await ResultRepository(db, self.owner_id).events(self.run_id, self.sent)
        for payload in stored:
            await self.send(payload)
            if self.finished:
                return

    async def live(self, payload: dict[str, Any]) -> None:
        if payload["seq"] <= self.sent:
            return  # already sent from the log
        if payload["seq"] > self.sent + 1:
            await self.from_log()  # a gap: the log has the missing ones and this one
            return
        await self.send(payload)


async def until_disconnect(websocket: WebSocket) -> None:
    """Read (and ignore) what the client sends, so its going away is noticed."""
    while (await websocket.receive())["type"] != "websocket.disconnect":
        pass


@router.websocket("/ws/runs/{runId}")
async def live_events(
    websocket: WebSocket, run_id: RunId, after_seq: Annotated[int, Query(ge=0)] = 0
) -> None:
    state = websocket.app.state
    origin = websocket.headers.get("origin")
    if origin is not None and origin not in state.settings.cors_origins:
        await websocket.close(CLOSE_POLICY)  # before accept: the handshake is refused
        return
    await websocket.accept()
    owner_id = await authorize(websocket, run_id)
    if owner_id is None:
        return
    redis: Redis = state.redis
    pubsub = redis.pubsub()
    await pubsub.subscribe(channel(run_id))  # first, so nothing falls between log and live
    relay = Relay(websocket, state.sessionmaker, owner_id, run_id, after_seq)
    client = asyncio.create_task(until_disconnect(websocket))
    try:
        await relay.from_log()
        quiet = 0
        while not relay.finished and not client.done():
            message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=POLL_S)
            if message is not None:
                quiet = 0
                await relay.live(json.loads(message["data"]))
            else:
                quiet += 1
                if quiet >= RESYNC_POLLS:
                    quiet = 0
                    await relay.from_log()
        if relay.finished:
            await websocket.close(CLOSE_FINISHED, "run finished")
    except (WebSocketDisconnect, RuntimeError):  # the client left while we were sending
        pass
    finally:
        client.cancel()
        with contextlib.suppress(asyncio.CancelledError, WebSocketDisconnect, RuntimeError):
            await client
        await pubsub.unsubscribe()
        await pubsub.aclose()  # type: ignore[no-untyped-call]
