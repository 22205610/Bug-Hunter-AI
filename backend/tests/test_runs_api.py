"""/api/projects/{id}/runs and /api/runs/*: US-6 (consent), US-7 (start), FR-9 (cancel),
end to end against real PostgreSQL, Redis and the ARQ queue (the worker is not running)."""

import json
import uuid
from collections.abc import AsyncIterator
from typing import Any

import pytest
from arq.connections import ArqRedis
from arq.jobs import Job, JobStatus
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient, Response
from redis.asyncio import Redis
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from bughunter_api.config import Settings
from bughunter_api.main import create_app
from bughunter_api.repositories.runs import RunRepository
from bughunter_api.security import Passwords
from bughunter_db import Project, RunEvent, TestRun, User
from bughunter_db.enums import RunStatus
from bughunter_db.runs import cancel_key, channel, job_id
from tests.conftest import REDIS_URL, Clock, csrf
from tests.test_auth_api import assert_problem, register
from tests.test_projects_api import consent, create

DEFAULT_CONFIG = {
    "max_steps": 30,
    "max_duration_s": 300,
    "llm_provider": "gemini",
    "detectors": ["console", "network", "performance", "visual", "validation"],
}


async def start(client: AsyncClient, project_id: str, **config: Any) -> Response:
    return await client.post(f"/api/projects/{project_id}/runs", json=config, headers=csrf(client))


async def cancel(client: AsyncClient, run_id: str) -> Response:
    return await client.post(f"/api/runs/{run_id}/cancel", headers=csrf(client))


async def project_with_consent(client: AsyncClient) -> str:
    project_id: str = (await create(client))["id"]
    assert (await consent(client, project_id)).status_code == 200
    return project_id


async def started(client: AsyncClient, **config: Any) -> dict[str, Any]:
    response = await start(client, await project_with_consent(client), **config)
    assert response.status_code == 202, response.text
    data: dict[str, Any] = response.json()
    return data


async def set_status(db: AsyncSession, run_id: str, status: RunStatus) -> None:
    await db.execute(update(TestRun).where(TestRun.id == uuid.UUID(run_id)).values(status=status))
    await db.commit()


async def events(db: AsyncSession, run_id: str) -> list[dict[str, Any]]:
    rows = await db.scalars(
        select(RunEvent.payload)
        .where(RunEvent.run_id == uuid.UUID(run_id))
        .order_by(RunEvent.seq)
        .execution_options(populate_existing=True)
    )
    return list(rows)


@pytest.fixture
async def dana(client: AsyncClient) -> AsyncClient:
    await register(client)
    return client


@pytest.fixture
async def eve(app: FastAPI) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="https://test") as other:
        await register(other, "eve@example.com")
        yield other


@pytest.fixture
async def arq() -> AsyncIterator[ArqRedis]:
    pool = ArqRedis.from_url(REDIS_URL)
    yield pool
    await pool.aclose()


class TestStart:
    async def test_a_run_is_queued_with_the_default_config(
        self, dana: AsyncClient, arq: ArqRedis
    ) -> None:
        project_id = await project_with_consent(dana)

        response = await start(dana, project_id)

        assert response.status_code == 202
        run = response.json()
        assert run | {"id": None, "created_at": None} == {
            "id": None,
            "project_id": project_id,
            "status": "queued",
            "config": DEFAULT_CONFIG,
            "created_at": None,
            "started_at": None,
            "finished_at": None,
            "error": None,
            "stats": {
                "steps": 0,
                "bugs": 0,
                "llm_calls": 0,
                "llm_fallbacks": 0,
                "invalid_llm_outputs": 0,
            },
        }
        job = Job(job_id(uuid.UUID(run["id"])), arq)
        assert await job.status() is JobStatus.queued
        info = await job.info()
        assert info is not None
        assert (info.function, info.args) == ("execute_run", (run["id"],))

    async def test_the_chosen_config_is_stored(self, dana: AsyncClient) -> None:
        config = {
            "max_steps": 5,
            "max_duration_s": 60,
            "llm_provider": "ollama",
            "detectors": ["console"],
            "focus": "  the checkout form  ",
        }

        run = await started(dana, **config)

        assert run["config"] == config | {"focus": "the checkout form"}

    async def test_a_blank_focus_is_dropped(self, dana: AsyncClient) -> None:
        assert "focus" not in (await started(dana, focus="   "))["config"]

    async def test_without_consent_the_run_is_refused(
        self, dana: AsyncClient, db: AsyncSession
    ) -> None:
        """US-6: no run, and nothing queued, until permission is confirmed."""
        project_id = (await create(dana))["id"]

        response = await start(dana, project_id)

        assert_problem(response, 409)
        assert "permission to test" in response.json()["detail"]
        assert await db.scalar(select(TestRun.id)) is None

    @pytest.mark.parametrize(
        "config",
        [
            {"max_steps": 0},
            {"max_steps": 101},
            {"max_steps": "30"},
            {"max_steps": True},
            {"max_steps": 2.5},
            {"max_duration_s": 59},
            {"max_duration_s": 901},
            {"llm_provider": "openai"},
            {"detectors": []},
            {"detectors": ["console", "console"]},
            {"detectors": ["accessibility"]},
            {"focus": "x" * 501},
            {"headless": False},
        ],
    )
    async def test_an_invalid_config_is_rejected(
        self, dana: AsyncClient, config: dict[str, Any]
    ) -> None:
        response = await start(dana, await project_with_consent(dana), **config)

        assert_problem(response, 422)

    async def test_an_unknown_project_is_not_found(self, dana: AsyncClient) -> None:
        assert_problem(await start(dana, str(uuid.uuid4())), 404)

    async def test_someone_elses_project_is_not_found(
        self, dana: AsyncClient, eve: AsyncClient
    ) -> None:
        project_id = await project_with_consent(dana)

        assert_problem(await start(eve, project_id), 404)

    async def test_starting_needs_login_and_csrf(self, dana: AsyncClient) -> None:
        project_id = await project_with_consent(dana)

        response = await dana.post(f"/api/projects/{project_id}/runs", json={})

        assert_problem(response, 403)

    async def test_the_repository_refuses_a_foreign_project_object(
        self, dana: AsyncClient, eve: AsyncClient, db: AsyncSession
    ) -> None:
        theirs = await create(eve)
        project = await db.get(Project, uuid.UUID(theirs["id"]))
        dana_user = await db.scalar(select(User).where(User.email == "dana@example.com"))
        assert project is not None
        assert dana_user is not None

        with pytest.raises(PermissionError):
            await RunRepository(db, dana_user.id).add(project, {})


class FailingQueue:
    async def enqueue(self, run_id: uuid.UUID) -> None:
        raise ConnectionError("redis is down")

    async def aclose(self) -> None:  # pragma: no cover - only for the protocol
        pass


async def test_when_the_queue_is_down_the_run_is_failed_and_503_returned(
    settings: Settings, passwords: Passwords, clock: Clock, redis: Redis, db: AsyncSession
) -> None:
    app = create_app(settings, passwords=passwords, clock=clock, queue=FailingQueue())
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="https://test") as client,
    ):
        await register(client)
        project_id = await project_with_consent(client)

        response = await start(client, project_id)

        assert_problem(response, 503)
        assert response.headers["retry-after"] == "30"
        runs = (await client.get(f"/api/projects/{project_id}/runs")).json()["items"]
    assert len(runs) == 1
    assert runs[0]["status"] == "failed"
    assert "job queue was unavailable" in runs[0]["error"]
    assert [e["type"] for e in await events(db, runs[0]["id"])] == ["run.status", "run.finished"]


class TestReadRuns:
    async def test_get_returns_my_run(self, dana: AsyncClient) -> None:
        run = await started(dana)

        response = await dana.get(f"/api/runs/{run['id']}")

        assert response.status_code == 200
        assert response.json() == run

    async def test_someone_elses_run_is_not_found(
        self, dana: AsyncClient, eve: AsyncClient
    ) -> None:
        run = await started(dana)

        assert_problem(await eve.get(f"/api/runs/{run['id']}"), 404)
        assert_problem(await cancel(eve, run["id"]), 404)

    async def test_an_unknown_run_is_not_found(self, dana: AsyncClient) -> None:
        assert_problem(await dana.get(f"/api/runs/{uuid.uuid4()}"), 404)

    async def test_history_is_newest_first_and_paged(self, dana: AsyncClient) -> None:
        project_id = await project_with_consent(dana)
        ids = [(await start(dana, project_id)).json()["id"] for _ in range(3)]

        first = (await dana.get(f"/api/projects/{project_id}/runs?limit=2")).json()
        second = (await dana.get(f"/api/projects/{project_id}/runs?limit=2&offset=2")).json()

        assert (first["total"], first["limit"], first["offset"]) == (3, 2, 0)
        assert [r["id"] for r in first["items"] + second["items"]] == ids[::-1]

    async def test_history_of_someone_elses_project_is_not_found(
        self, dana: AsyncClient, eve: AsyncClient
    ) -> None:
        project_id = await project_with_consent(dana)

        assert_problem(await eve.get(f"/api/projects/{project_id}/runs"), 404)

    async def test_history_of_a_project_without_runs_is_empty(self, dana: AsyncClient) -> None:
        project_id = (await create(dana))["id"]

        page = (await dana.get(f"/api/projects/{project_id}/runs")).json()

        assert (page["total"], page["items"]) == (0, [])


class TestCancel:
    async def test_a_queued_run_is_cancelled_at_once(
        self, dana: AsyncClient, db: AsyncSession, redis: Redis
    ) -> None:
        run = await started(dana)
        pubsub = redis.pubsub()
        await pubsub.subscribe(channel(uuid.UUID(run["id"])))

        response = await cancel(dana, run["id"])

        assert response.status_code == 202
        body = response.json()
        assert (body["status"], body["error"]) == ("cancelled", None)
        assert body["finished_at"] is not None
        log = await events(db, run["id"])
        assert [(e["seq"], e["type"]) for e in log] == [(1, "run.status"), (2, "run.finished")]
        assert log[0]["data"] == {"status": "cancelled", "message": "cancelled by the user"}
        assert log[1]["data"] == {"status": "cancelled", "steps": 0, "bugs": 0}
        published = []
        for _ in range(10):
            message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=0.5)
            if message is not None:
                published.append(json.loads(message["data"]))
            if len(published) == 2:
                break
        await pubsub.aclose()  # type: ignore[no-untyped-call]
        assert published == log
        assert not await redis.exists(cancel_key(uuid.UUID(run["id"])))

    async def test_a_running_run_is_flagged_for_the_worker(
        self, dana: AsyncClient, db: AsyncSession, redis: Redis
    ) -> None:
        run = await started(dana)
        await set_status(db, run["id"], RunStatus.RUNNING)

        response = await cancel(dana, run["id"])

        assert response.status_code == 202
        assert response.json()["status"] == "running"  # the worker ends it within 10 s
        key = cancel_key(uuid.UUID(run["id"]))
        assert await redis.get(key) == "1"
        assert 0 < await redis.ttl(key) <= 24 * 3600
        assert await events(db, run["id"]) == []

    @pytest.mark.parametrize(
        "status",
        [RunStatus.COMPLETED, RunStatus.FAILED, RunStatus.CANCELLED, RunStatus.TIMED_OUT],
    )
    async def test_a_finished_run_cannot_be_cancelled(
        self, dana: AsyncClient, db: AsyncSession, status: RunStatus
    ) -> None:
        run = await started(dana)
        await set_status(db, run["id"], status)

        assert_problem(await cancel(dana, run["id"]), 409)

    async def test_cancelling_twice_is_refused_the_second_time(self, dana: AsyncClient) -> None:
        run = await started(dana)

        assert (await cancel(dana, run["id"])).status_code == 202
        assert_problem(await cancel(dana, run["id"]), 409)

    async def test_cancel_needs_csrf(self, dana: AsyncClient) -> None:
        run = await started(dana)

        assert_problem(await dana.post(f"/api/runs/{run['id']}/cancel"), 403)
