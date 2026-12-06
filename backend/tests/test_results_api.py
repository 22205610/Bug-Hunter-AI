"""Steps, event log, bugs, triage, comparison and screenshots of a run (FR-14, FR-27 to
FR-30, NFR-20), end to end against real PostgreSQL and files on disk."""

import uuid
from collections.abc import AsyncIterator
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from redis.asyncio import Redis
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from bughunter_api.config import Settings
from bughunter_db import Bug, Screenshot, Step, TestRun
from bughunter_db.enums import BugCategory, RunStatus, Severity
from bughunter_db.runs import cancel_key
from tests.conftest import csrf
from tests.seed import JPEG, SeededRun, fingerprint, seed_run
from tests.test_auth_api import assert_problem, register
from tests.test_projects_api import create

C, H, M, L = Severity.CRITICAL, Severity.HIGH, Severity.MEDIUM, Severity.LOW
CONSOLE, NETWORK, VISUAL = BugCategory.CONSOLE, BugCategory.NETWORK, BugCategory.VISUAL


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
async def project(dana: AsyncClient) -> str:
    project_id: str = (await create(dana))["id"]
    return project_id


@pytest.fixture
async def run(db: AsyncSession, project: str, settings: Settings) -> SeededRun:
    return await seed_run(
        db,
        project,
        settings.screenshot_dir,
        bugs=[("low", L, VISUAL), ("crit", C, CONSOLE), ("med", M, NETWORK), ("high", H, CONSOLE)],
    )


async def get(client: AsyncClient, path: str, **params: Any) -> Any:
    response = await client.get(path, params=params)
    assert response.status_code == 200, response.text
    return response.json()


class TestSteps:
    async def test_steps_come_in_order_and_paged(self, dana: AsyncClient, run: SeededRun) -> None:
        first = await get(dana, f"/api/runs/{run.id}/steps", limit=2)
        second = await get(dana, f"/api/runs/{run.id}/steps", limit=2, offset=2)

        assert (first["total"], first["limit"], first["offset"]) == (3, 2, 0)
        assert [s["index"] for s in first["items"] + second["items"]] == [1, 2, 3]
        assert first["items"][0] == {
            "index": 1,
            "url": "http://shop.test/page-1",
            "action": {"type": "navigate", "url": "http://shop.test/", "reasoning": "Open it."},
            "outcome": "success",
            "error": None,
            "duration_ms": 100,
            "screenshot_id": str(run.screenshots[0].id),
        }

    async def test_someone_elses_steps_are_not_found(
        self, eve: AsyncClient, run: SeededRun
    ) -> None:
        assert_problem(await eve.get(f"/api/runs/{run.id}/steps"), 404)
        assert_problem(await eve.get(f"/api/runs/{uuid.uuid4()}/steps"), 404)


class TestEvents:
    async def test_the_log_replays_after_a_sequence_number(
        self, dana: AsyncClient, run: SeededRun
    ) -> None:
        everything = await get(dana, f"/api/runs/{run.id}/events")
        later = await get(dana, f"/api/runs/{run.id}/events", after_seq=5)

        assert [e["seq"] for e in everything] == list(range(1, len(everything) + 1))
        assert everything[-1]["type"] == "run.finished"
        assert later == everything[5:]
        assert await get(dana, f"/api/runs/{run.id}/events", after_seq=999) == []

    async def test_a_negative_sequence_is_rejected(self, dana: AsyncClient, run: SeededRun) -> None:
        assert_problem(await dana.get(f"/api/runs/{run.id}/events?after_seq=-1"), 422)

    async def test_someone_elses_log_is_not_found(self, eve: AsyncClient, run: SeededRun) -> None:
        assert_problem(await eve.get(f"/api/runs/{run.id}/events"), 404)


class TestBugs:
    async def test_most_severe_first_with_counts(self, dana: AsyncClient, run: SeededRun) -> None:
        body = await get(dana, f"/api/runs/{run.id}/bugs")

        assert [b["title"] for b in body["items"]] == ["Bug crit", "Bug high", "Bug med", "Bug low"]
        assert body["counts"] == {"critical": 1, "high": 1, "medium": 1, "low": 1}
        crit = body["items"][0]
        assert crit | {"id": None} == {
            "id": None,
            "run_id": str(run.id),
            "fingerprint": fingerprint("crit"),
            "title": "Bug crit",
            "description": "About crit <b>bold</b>",
            "category": "console",
            "severity": "critical",
            "url": "http://shop.test/cart",
            "detector": "console",
            "confidence": pytest.approx(0.9),
            "occurrences": 1,
            "screenshot_id": str(run.screenshots[0].id),
            "repro_steps": ["Open the shop", "Click <Checkout>"],
            "evidence": {"message": "<script>alert('crit')</script>"},
            "triage": "untriaged",
        }

    async def test_filters_combine_and_counts_stay_for_the_whole_run(
        self, dana: AsyncClient, run: SeededRun
    ) -> None:
        both = await get(
            dana, f"/api/runs/{run.id}/bugs", severity=["critical", "high"], category="console"
        )
        visual = await get(dana, f"/api/runs/{run.id}/bugs", category="visual")

        assert [b["title"] for b in both["items"]] == ["Bug crit", "Bug high"]
        assert [b["title"] for b in visual["items"]] == ["Bug low"]
        assert (
            both["counts"] == visual["counts"] == {"critical": 1, "high": 1, "medium": 1, "low": 1}
        )

    async def test_a_bug_without_description_has_no_description_key(
        self, dana: AsyncClient, db: AsyncSession, project: str, settings: Settings
    ) -> None:
        quiet = await seed_run(db, project, settings.screenshot_dir, bugs=[("quiet", L, VISUAL)])

        (bug,) = (await get(dana, f"/api/runs/{quiet.id}/bugs"))["items"]

        assert "description" not in bug

    async def test_an_unknown_filter_value_is_rejected(
        self, dana: AsyncClient, run: SeededRun
    ) -> None:
        assert_problem(await dana.get(f"/api/runs/{run.id}/bugs?severity=urgent"), 422)

    async def test_someone_elses_bugs_are_not_found(self, eve: AsyncClient, run: SeededRun) -> None:
        bug = run.bugs["crit"]
        assert_problem(await eve.get(f"/api/runs/{run.id}/bugs"), 404)
        assert_problem(await eve.get(f"/api/bugs/{bug.id}"), 404)
        response = await eve.patch(
            f"/api/bugs/{bug.id}", json={"triage": "confirmed"}, headers=csrf(eve)
        )
        assert_problem(response, 404)

    async def test_one_bug(self, dana: AsyncClient, run: SeededRun) -> None:
        bug = await get(dana, f"/api/bugs/{run.bugs['med'].id}")

        assert (bug["title"], bug["severity"]) == ("Bug med", "medium")
        assert_problem(await dana.get(f"/api/bugs/{uuid.uuid4()}"), 404)


class TestTriage:
    async def triage(self, client: AsyncClient, bug_id: uuid.UUID, value: Any) -> Any:
        return await client.patch(
            f"/api/bugs/{bug_id}", json={"triage": value}, headers=csrf(client)
        )

    async def test_marks_are_stored_with_their_time(
        self, dana: AsyncClient, run: SeededRun, db: AsyncSession
    ) -> None:
        bug_id = run.bugs["high"].id

        response = await self.triage(dana, bug_id, "false_positive")

        assert response.status_code == 200
        assert response.json()["triage"] == "false_positive"
        stored = await db.scalar(
            select(Bug).where(Bug.id == bug_id).execution_options(populate_existing=True)
        )
        assert stored is not None
        assert stored.triaged_at is not None
        filtered = await get(dana, f"/api/runs/{run.id}/bugs", triage="false_positive")
        assert [b["id"] for b in filtered["items"]] == [str(bug_id)]

    async def test_back_to_untriaged_clears_the_time(
        self, dana: AsyncClient, run: SeededRun, db: AsyncSession
    ) -> None:
        bug_id = run.bugs["high"].id
        await self.triage(dana, bug_id, "confirmed")

        response = await self.triage(dana, bug_id, "untriaged")

        assert response.json()["triage"] == "untriaged"
        stored = await db.scalar(
            select(Bug).where(Bug.id == bug_id).execution_options(populate_existing=True)
        )
        assert stored is not None
        assert stored.triaged_at is None

    @pytest.mark.parametrize("value", ["wontfix", None, 1])
    async def test_invalid_marks_are_rejected(
        self, dana: AsyncClient, run: SeededRun, value: Any
    ) -> None:
        assert_problem(await self.triage(dana, run.bugs["high"].id, value), 422)

    async def test_extra_fields_are_rejected(self, dana: AsyncClient, run: SeededRun) -> None:
        response = await dana.patch(
            f"/api/bugs/{run.bugs['high'].id}",
            json={"triage": "confirmed", "severity": "low"},
            headers=csrf(dana),
        )
        assert_problem(response, 422)

    async def test_triage_needs_csrf(self, dana: AsyncClient, run: SeededRun) -> None:
        response = await dana.patch(
            f"/api/bugs/{run.bugs['high'].id}", json={"triage": "confirmed"}
        )
        assert_problem(response, 403)


class TestCompare:
    async def test_bugs_are_matched_by_fingerprint(
        self, dana: AsyncClient, db: AsyncSession, project: str, settings: Settings
    ) -> None:
        base = await seed_run(
            db, project, settings.screenshot_dir, bugs=[("a", H, CONSOLE), ("b", L, VISUAL)]
        )
        head = await seed_run(
            db, project, settings.screenshot_dir, bugs=[("b", L, VISUAL), ("c", C, NETWORK)]
        )

        body = await get(dana, f"/api/runs/{head.id}/compare", **{"with": str(base.id)})

        assert (body["base_run_id"], body["head_run_id"]) == (str(base.id), str(head.id))
        assert [b["title"] for b in body["new"]] == ["Bug c"]
        assert [b["title"] for b in body["fixed"]] == ["Bug a"]
        assert [b["title"] for b in body["persisting"]] == ["Bug b"]
        assert body["persisting"][0]["run_id"] == str(head.id)  # the current occurrence

    async def test_runs_of_different_projects_are_not_compared(
        self, dana: AsyncClient, db: AsyncSession, run: SeededRun, settings: Settings
    ) -> None:
        other = await seed_run(db, (await create(dana))["id"], settings.screenshot_dir)

        response = await dana.get(f"/api/runs/{run.id}/compare", params={"with": str(other.id)})

        assert_problem(response, 422)

    async def test_someone_elses_run_is_not_found_on_either_side(
        self,
        dana: AsyncClient,
        eve: AsyncClient,
        db: AsyncSession,
        run: SeededRun,
        settings: Settings,
    ) -> None:
        theirs = await seed_run(db, (await create(eve))["id"], settings.screenshot_dir)

        mine_vs_theirs = await dana.get(
            f"/api/runs/{run.id}/compare", params={"with": str(theirs.id)}
        )
        theirs_vs_mine = await dana.get(
            f"/api/runs/{theirs.id}/compare", params={"with": str(run.id)}
        )

        assert_problem(mine_vs_theirs, 404)
        assert_problem(theirs_vs_mine, 404)

    async def test_the_baseline_is_required(self, dana: AsyncClient, run: SeededRun) -> None:
        assert_problem(await dana.get(f"/api/runs/{run.id}/compare"), 422)


class TestScreenshots:
    async def test_the_owner_gets_the_image(self, dana: AsyncClient, run: SeededRun) -> None:
        response = await dana.get(f"/api/screenshots/{run.screenshots[0].id}")

        assert response.status_code == 200
        assert response.content == JPEG
        assert response.headers["content-type"] == "image/jpeg"
        assert response.headers["cache-control"] == "private, max-age=300"
        assert response.headers["x-content-type-options"] == "nosniff"

    async def test_someone_else_does_not(self, eve: AsyncClient, run: SeededRun) -> None:
        assert_problem(await eve.get(f"/api/screenshots/{run.screenshots[0].id}"), 404)

    async def test_a_missing_file_is_not_found(
        self, dana: AsyncClient, run: SeededRun, settings: Settings
    ) -> None:
        (settings.screenshot_dir / run.screenshots[0].path).unlink()

        assert_problem(await dana.get(f"/api/screenshots/{run.screenshots[0].id}"), 404)

    async def test_a_path_outside_the_volume_is_never_served(
        self, dana: AsyncClient, run: SeededRun, db: AsyncSession, settings: Settings
    ) -> None:
        secret = settings.screenshot_dir.parent / "secret.txt"
        secret.write_text("not an image")
        shot = run.screenshots[0]
        await db.execute(
            update(Screenshot).where(Screenshot.id == shot.id).values(path="../secret.txt")
        )
        await db.commit()

        assert_problem(await dana.get(f"/api/screenshots/{shot.id}"), 404)

    async def test_an_unknown_screenshot_is_not_found(self, dana: AsyncClient) -> None:
        assert_problem(await dana.get(f"/api/screenshots/{uuid.uuid4()}"), 404)


class TestDeleteScreenshots:
    async def delete(self, client: AsyncClient, run_id: uuid.UUID) -> Any:
        return await client.delete(f"/api/runs/{run_id}/screenshots", headers=csrf(client))

    async def test_files_and_rows_go_while_steps_and_bugs_stay(
        self, dana: AsyncClient, run: SeededRun, db: AsyncSession, settings: Settings
    ) -> None:
        assert (await self.delete(dana, run.id)).status_code == 204

        assert not (settings.screenshot_dir / str(run.id)).exists()
        assert await db.scalar(select(Screenshot.id).where(Screenshot.run_id == run.id)) is None
        steps = (await get(dana, f"/api/runs/{run.id}/steps"))["items"]
        bugs = (await get(dana, f"/api/runs/{run.id}/bugs"))["items"]
        assert len(steps) == 3
        assert {s["screenshot_id"] for s in steps} == {None}
        assert len(bugs) == 4
        assert {b["screenshot_id"] for b in bugs} == {None}
        assert (await self.delete(dana, run.id)).status_code == 204  # again: nothing to do

    @pytest.mark.parametrize("status", [RunStatus.QUEUED, RunStatus.RUNNING])
    async def test_not_while_the_run_is_active(
        self, dana: AsyncClient, run: SeededRun, db: AsyncSession, status: RunStatus
    ) -> None:
        await db.execute(update(TestRun).where(TestRun.id == run.id).values(status=status))
        await db.commit()

        assert_problem(await self.delete(dana, run.id), 409)

    async def test_someone_elses_are_not_found(self, eve: AsyncClient, run: SeededRun) -> None:
        assert_problem(await self.delete(eve, run.id), 404)

    async def test_deleting_needs_csrf(self, dana: AsyncClient, run: SeededRun) -> None:
        assert_problem(await dana.delete(f"/api/runs/{run.id}/screenshots"), 403)


class TestProjectDeletion:
    async def test_files_go_and_a_running_run_is_told_to_stop(
        self,
        dana: AsyncClient,
        db: AsyncSession,
        project: str,
        settings: Settings,
        redis: Redis,
    ) -> None:
        done = await seed_run(db, project, settings.screenshot_dir)
        active = await seed_run(db, project, settings.screenshot_dir, status=RunStatus.RUNNING)

        response = await dana.delete(f"/api/projects/{project}", headers=csrf(dana))

        assert response.status_code == 204
        for run in (done, active):
            assert not (settings.screenshot_dir / str(run.id)).exists()
        assert await db.scalar(select(Step.id)) is None
        assert await redis.get(cancel_key(active.id)) == "1"
        assert not await redis.exists(cancel_key(done.id))
