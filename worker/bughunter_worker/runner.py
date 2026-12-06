"""The ``execute_run`` job: one test run, from queued to a final status (US-6, FR-9, ADR 0007).

Life of a run:

1. Claim it: ``queued -> running`` with a conditional UPDATE, so a job that is delivered twice,
   or a run cancelled while still queued, is never executed.
2. Run the agent with a database sink. Steps, bugs, screenshots and events are committed as
   they happen, so partial results survive whatever ends the run.
3. Watch it from the side: a heartbeat so orphan recovery knows it is alive, a cancel watcher
   (the agent stops between steps; a step still busy after the grace period is interrupted,
   which keeps FR-9's 10 seconds), and a watchdog for a step that overruns the time limit.
4. Finish it with exactly one final status and the ``run.status``/``run.finished`` events.
"""

import asyncio
import contextlib
import logging
import os
import shutil
import uuid
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from redis.asyncio import Redis
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from bughunter_agent.credentials import Credentials
from bughunter_agent.llm.base import LLMProvider
from bughunter_agent.loop import AgentLoop, RunConfig, RunResult
from bughunter_agent.models import BugCategory
from bughunter_agent.providers import ConfigError, LLMSettings, build_chain
from bughunter_db import Project, ProjectCredentials, TestRun
from bughunter_db.crypto import CredentialCipher, DecryptionError, InvalidKeyError
from bughunter_db.enums import RunStatus
from bughunter_db.runs import cancel_key, finish, heartbeat_key, last_seq, publish_all
from bughunter_worker.config import WorkerConfig
from bughunter_worker.logs import redact_var, run_id_var
from bughunter_worker.sink import DbEventSink

log = logging.getLogger(__name__)

Clock = Callable[[], datetime]


@dataclass
class LLM:
    """The run's LLM, how to close it, and how many times it fell back to another provider."""

    provider: LLMProvider
    close: Callable[[], Awaitable[None]]
    fallbacks: Callable[[], int]


LLMFactory = Callable[[str], LLM]


def llm_from_env(env: Mapping[str, str] = os.environ) -> LLMFactory:
    """The LLM chain from the environment (LLM_PROVIDER, GEMINI_API_KEY, ...) with the run's
    chosen provider first. Raises ConfigError when no provider is usable."""

    def build(provider: str) -> LLM:
        settings = LLMSettings.from_env(env).with_overrides(provider=provider)
        chain, notes = build_chain(settings)
        for note in notes:
            log.info("llm: %s", note)
        return LLM(chain, chain.aclose, lambda: chain.stats.fallbacks)

    return build


class RedisCancel:
    """The agent's CancelToken: has the API set this run's cancel flag?"""

    def __init__(self, redis: Redis, run_id: uuid.UUID) -> None:
        self.redis = redis
        self.key = cancel_key(run_id)
        self.seen = False

    async def is_cancelled(self) -> bool:
        if not self.seen:
            try:
                self.seen = bool(await self.redis.exists(self.key))
            except Exception as exc:
                log.warning("could not read the cancel flag: %s", exc)
        return self.seen


def agent_config(
    base_url: str, stored: Mapping[str, Any], credentials: Credentials | None = None
) -> RunConfig:
    """The agent's settings from the run's stored API config (openapi RunConfig)."""
    detectors = stored.get("detectors")
    return RunConfig(
        base_url=base_url,
        max_steps=int(stored.get("max_steps", 30)),
        max_duration_s=float(stored.get("max_duration_s", 300)),
        detectors=tuple(BugCategory(d) for d in detectors) if detectors else RunConfig.detectors,
        focus=stored.get("focus") or None,
        credentials=credentials,
    )


class LoginUnavailableError(Exception):
    """The project has a saved login the worker cannot decrypt. The message names the cause,
    never a key or a value."""


@dataclass
class Deps:
    config: WorkerConfig
    sessions: async_sessionmaker[AsyncSession]
    redis: Redis
    llm_factory: LLMFactory
    clock: Clock


def deps(ctx: Mapping[str, Any]) -> Deps:
    return Deps(
        config=ctx["config"],
        sessions=ctx["sessions"],
        redis=ctx["redis"],
        llm_factory=ctx.get("llm_factory") or llm_from_env(),
        clock=ctx.get("clock") or (lambda: datetime.now(UTC)),
    )


async def execute_run(ctx: dict[str, Any], run_id: str) -> str:
    """ARQ job. Returns the run's final status (or ``skipped``)."""
    token = run_id_var.set(run_id)
    try:
        return await Execution(deps(ctx), uuid.UUID(run_id)).run()
    finally:
        run_id_var.reset(token)


class Execution:
    def __init__(self, deps: Deps, run_id: uuid.UUID) -> None:
        self.d = deps
        self.run_id = run_id
        # Why the job stopped the agent itself, if it did: (status, message).
        self.stop_reason: tuple[RunStatus, str] | None = None

    # ------------------------------------------------------------------ main

    async def run(self) -> str:
        await self._beat()  # before the claim, so recovery never sees a heartbeat-less run
        claimed = await self._claim()
        if claimed is None:
            await self.d.redis.delete(heartbeat_key(self.run_id))
            log.info("run is no longer queued; skipped")
            return "skipped"
        project_id, base_url, stored = claimed
        log.info("run started on %s", base_url)
        llm: LLM | None = None
        redacting = None
        try:
            try:
                credentials = await self._credentials(project_id)
            except LoginUnavailableError as exc:
                return await self._finish(RunStatus.FAILED, f"saved site login: {exc}")
            if credentials is not None:
                # Before anything else runs: every later log line of this run is redacted.
                redacting = redact_var.set(credentials.redact)
                log.info("run uses the project's saved site login")
            try:
                llm = self.d.llm_factory(str(stored.get("llm_provider", "gemini")))
            except ConfigError as exc:
                return await self._finish(RunStatus.FAILED, f"LLM configuration: {exc}")
            config = agent_config(base_url, stored, credentials)
            sink = await self._sink()
            loop = AgentLoop(
                config, llm.provider, sink=sink, cancel=RedisCancel(self.d.redis, self.run_id)
            )
            status, message = await self._supervise(loop, config)
            return await self._finish(status, message, fallbacks=llm.fallbacks())
        except asyncio.CancelledError:
            # ARQ is shutting down (or the job hit its hard timeout): record it, then let
            # the cancellation continue.
            await self._finish(RunStatus.FAILED, "the worker stopped during the run")
            raise
        except Exception as exc:
            log.exception("run crashed")
            return await self._finish(RunStatus.FAILED, f"internal error: {type(exc).__name__}")
        finally:
            if llm is not None:
                with contextlib.suppress(Exception):
                    await llm.close()
            await self._cleanup()
            if redacting is not None:
                redact_var.reset(redacting)

    async def _supervise(self, loop: AgentLoop, config: RunConfig) -> tuple[RunStatus, str | None]:
        task = asyncio.create_task(loop.run(), name=f"run:{self.run_id}")
        helpers = [
            asyncio.create_task(self._heartbeat()),
            asyncio.create_task(self._watch_cancel(task)),
            asyncio.create_task(self._watchdog(task, config.max_duration_s)),
        ]
        try:
            await asyncio.wait({task})  # does not raise if *task* is cancelled by a helper
        finally:
            for helper in helpers:
                helper.cancel()
            if not task.done():  # we are being cancelled ourselves: stop the agent too
                task.cancel()
            await asyncio.gather(*helpers, task, return_exceptions=True)
        if task.cancelled():
            if self.stop_reason is None:  # pragma: no cover - only helpers cancel the task
                return RunStatus.FAILED, "the run was interrupted"
            return self.stop_reason
        exc = task.exception()
        if exc is not None:
            raise exc
        result: RunResult = task.result()
        return RunStatus(result.status.value), result.message

    # ------------------------------------------------------------------ helpers

    async def _beat(self) -> None:
        await self.d.redis.set(heartbeat_key(self.run_id), "1", ex=self.d.config.heartbeat_ttl_s)

    async def _heartbeat(self) -> None:
        while True:
            await asyncio.sleep(self.d.config.heartbeat_interval_s)
            try:
                await self._beat()
            except Exception as exc:
                log.warning("heartbeat failed: %s", exc)

    async def _watch_cancel(self, task: asyncio.Task[RunResult]) -> None:
        token = RedisCancel(self.d.redis, self.run_id)
        # Polling on purpose: the flag is set by the API, in another process.
        while not await token.is_cancelled():  # noqa: ASYNC110
            await asyncio.sleep(self.d.config.cancel_poll_s)
        log.info("cancel requested")
        # The agent stops by itself at the next step boundary; give it the grace period.
        await asyncio.sleep(self.d.config.cancel_grace_s)
        if not task.done():
            log.info("step still busy after %.0f s; interrupting it", self.d.config.cancel_grace_s)
            self.stop_reason = (RunStatus.CANCELLED, "cancelled by the user")
            task.cancel()

    async def _watchdog(self, task: asyncio.Task[RunResult], limit_s: float) -> None:
        await asyncio.sleep(limit_s + self.d.config.overrun_grace_s)
        if not task.done():
            log.warning("run overran its time limit; stopping it")
            self.stop_reason = (RunStatus.TIMED_OUT, f"reached the time limit of {limit_s:g} s")
            task.cancel()

    async def _credentials(self, project_id: uuid.UUID) -> Credentials | None:
        """The project's saved site login, decrypted for this run only (never stored)."""
        async with self.d.sessions() as session:
            row = await session.get(ProjectCredentials, project_id)
        if row is None:
            return None
        key = self.d.config.credentials_key
        if key is None:
            raise LoginUnavailableError("CREDENTIALS_KEY is not set on the worker")
        try:
            cipher = CredentialCipher(key.get_secret_value())
            return Credentials(cipher.decrypt(row.username_enc), cipher.decrypt(row.password_enc))
        except InvalidKeyError as exc:
            raise LoginUnavailableError("CREDENTIALS_KEY on the worker is not valid") from exc
        except DecryptionError as exc:
            raise LoginUnavailableError(
                "it cannot be decrypted with the worker's CREDENTIALS_KEY (it must match the "
                "backend's key)"
            ) from exc

    async def _claim(self) -> tuple[uuid.UUID, str, dict[str, Any]] | None:
        async with self.d.sessions() as session:
            row = (
                await session.execute(
                    update(TestRun)
                    .where(TestRun.id == self.run_id, TestRun.status == RunStatus.QUEUED)
                    .values(status=RunStatus.RUNNING, started_at=self.d.clock())
                    .returning(TestRun.project_id, TestRun.config)
                )
            ).one_or_none()
            if row is None:
                return None
            base_url = await session.scalar(select(Project.base_url).where(Project.id == row[0]))
            await session.commit()
        return row[0], str(base_url), dict(row[1])

    async def _sink(self) -> DbEventSink:
        async with self.d.sessions() as session:
            first_seq = await last_seq(session, self.run_id) + 1
        return DbEventSink(
            self.run_id,
            self.d.sessions,
            self.d.redis,
            self.d.config.screenshot_dir,
            first_seq=first_seq,
            clock=self.d.clock,
        )

    async def _finish(self, status: RunStatus, message: str | None, *, fallbacks: int = 0) -> str:
        async with self.d.sessions() as session:
            payloads = await finish(
                session,
                self.run_id,
                expected=RunStatus.RUNNING,
                status=status,
                message=message,
                now=self.d.clock(),
                values={"llm_fallbacks": fallbacks},
            )
            await session.commit()
        if not payloads:
            log.warning("run was already finished elsewhere; %s not recorded", status.value)
            if not await self._exists():
                # Its project was deleted while it ran: leave no screenshot files behind.
                await asyncio.to_thread(
                    shutil.rmtree, self.d.config.screenshot_dir / str(self.run_id), True
                )
        await publish_all(self.d.redis, payloads)
        log.info("run %s: %s", status.value, message or "")
        return status.value

    async def _exists(self) -> bool:
        async with self.d.sessions() as session:
            return await session.get(TestRun, self.run_id) is not None

    async def _cleanup(self) -> None:
        with contextlib.suppress(Exception):
            await self.d.redis.delete(heartbeat_key(self.run_id), cancel_key(self.run_id))
