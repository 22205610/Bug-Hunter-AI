"""The database itself enforces the rules of the data model (defence in depth behind the API)."""

import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError, StatementError
from sqlalchemy.ext.asyncio import AsyncSession

from bughunter_db import (
    Bug,
    Project,
    ProjectCredentials,
    RunEvent,
    Screenshot,
    Step,
    TestRun,
    User,
)
from bughunter_db.enums import BugCategory, RunStatus, Severity, StepOutcome, TriageStatus

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)


async def add(session: AsyncSession, *rows: Any) -> None:
    session.add_all(rows)
    await session.flush()


async def user(session: AsyncSession, email: str = "a@example.com") -> User:
    u = User(email=email, password_hash="argon2id$hash")
    await add(session, u)
    return u


async def project(session: AsyncSession, owner: User | None = None, **kw: Any) -> Project:
    owner = owner or await user(session)
    p = Project(owner_id=owner.id, name="Shop", base_url="http://localhost:8080", **kw)
    await add(session, p)
    return p


async def run(session: AsyncSession, proj: Project | None = None, **kw: Any) -> TestRun:
    proj = proj or await project(session)
    r = TestRun(project_id=proj.id, status=kw.pop("status", RunStatus.QUEUED), config={}, **kw)
    await add(session, r)
    return r


def screenshot(r: TestRun, idx: int = 0) -> Screenshot:
    return Screenshot(
        run_id=r.id,
        path=f"{r.id}/{idx:04d}.png",
        width=1280,
        height=800,
        size_bytes=1,
        sha256="0" * 64,
    )


def step(r: TestRun, idx: int = 0, **kw: Any) -> Step:
    return Step(run_id=r.id, idx=idx, action={"type": "click"}, outcome=StepOutcome.SUCCESS, **kw)


def bug(r: TestRun, fingerprint: str = "f" * 40, **kw: Any) -> Bug:
    return Bug(
        run_id=r.id,
        fingerprint=fingerprint,
        category=BugCategory.CONSOLE,
        severity=Severity.HIGH,
        title="TypeError",
        url="http://localhost:8080/",
        detector="console",
        **({"evidence": {}, "repro_steps": ["Open /"]} | kw),
    )


async def rejects(
    session: AsyncSession, make: Callable[[], Awaitable[Any]], constraint: str
) -> None:
    """The flush fails, naming the constraint; the session is usable again afterwards."""
    with pytest.raises((IntegrityError, DBAPIError)) as exc:
        await make()
    assert constraint in str(exc.value)
    await session.rollback()


class TestDefaults:
    async def test_ids_timestamps_and_counters_are_filled_in(self, session: AsyncSession) -> None:
        r = await run(session)
        b = bug(r)
        await add(session, b)
        await session.refresh(r)
        await session.refresh(b)
        assert isinstance(r.id, uuid.UUID)
        assert r.id.version == 4
        assert r.created_at.tzinfo is not None
        assert (
            r.steps_count,
            r.bugs_count,
            r.llm_calls,
            r.llm_fallbacks,
            r.invalid_llm_outputs,
        ) == (0, 0, 0, 0, 0)
        assert (b.triage, b.occurrences, b.triaged_at) == (TriageStatus.UNTRIAGED, 1, None)

    async def test_the_database_generates_ids_for_raw_inserts(self, session: AsyncSession) -> None:
        new_id = await session.scalar(
            text("INSERT INTO users (email, password_hash) VALUES ('raw@x.io', 'h') RETURNING id")
        )
        assert isinstance(new_id, uuid.UUID)
        assert new_id.version == 4

    async def test_run_event_ids_are_increasing_identities(self, session: AsyncSession) -> None:
        r = await run(session)
        events = [RunEvent(run_id=r.id, seq=i, type="step", payload={"i": i}) for i in range(3)]
        await add(session, *events)
        ids = [e.id for e in events]
        assert ids == sorted(ids)
        assert len(set(ids)) == 3

    async def test_run_event_id_cannot_be_chosen_by_the_caller(self, session: AsyncSession) -> None:
        r = await run(session)
        await rejects(
            session,
            lambda: add(session, RunEvent(id=99, run_id=r.id, seq=0, type="x", payload={})),
            "cannot insert a non-DEFAULT value",
        )

    async def test_updated_at_moves_on_update(self, session: AsyncSession) -> None:
        p = await project(session)
        await session.commit()
        before = p.updated_at
        p.name = "Renamed"
        await session.commit()
        await session.refresh(p)
        assert p.updated_at > before


class TestEnums:
    async def test_values_are_stored_not_member_names(self, session: AsyncSession) -> None:
        r = await run(session, status=RunStatus.TIMED_OUT)
        stored = await session.scalar(
            text("SELECT status::text FROM test_runs WHERE id = :i"), {"i": r.id}
        )
        assert stored == "timed_out"

    async def test_unknown_value_is_rejected_by_python(self, session: AsyncSession) -> None:
        r = await run(session)
        r.status = "paused"  # type: ignore[assignment]
        with pytest.raises(StatementError):
            await session.flush()
        await session.rollback()

    async def test_unknown_value_is_rejected_by_the_database(self, session: AsyncSession) -> None:
        r = await run(session)
        await session.commit()
        await rejects(
            session,
            lambda: session.execute(
                text("UPDATE test_runs SET status = 'paused' WHERE id = :i"), {"i": r.id}
            ),
            "invalid input value for enum run_status",
        )


class TestUniqueness:
    async def test_email_is_unique_ignoring_case(self, session: AsyncSession) -> None:
        await user(session, "Alice@Example.com")
        await rejects(session, lambda: user(session, "alice@example.COM"), "uq_users_email")

    async def test_email_lookup_ignores_case(self, session: AsyncSession) -> None:
        await user(session, "Alice@Example.com")
        found = await session.scalar(select(User).where(User.email == "ALICE@example.com"))
        assert found is not None
        assert found.email == "Alice@Example.com"

    async def test_step_numbers_are_unique_per_run(self, session: AsyncSession) -> None:
        r = await run(session)
        await add(session, step(r, 0))
        await rejects(session, lambda: add(session, step(r, 0)), "uq_steps_run_id_idx")

    async def test_event_seq_is_unique_per_run(self, session: AsyncSession) -> None:
        r = await run(session)
        await add(session, RunEvent(run_id=r.id, seq=1, type="x", payload={}))
        await rejects(
            session,
            lambda: add(session, RunEvent(run_id=r.id, seq=1, type="y", payload={})),
            "uq_run_events_run_id_seq",
        )

    async def test_fingerprint_is_unique_per_run_but_repeats_across_runs(
        self, session: AsyncSession
    ) -> None:
        p = await project(session)
        r1, r2 = await run(session, p), await run(session, p)
        await add(session, bug(r1), bug(r2))  # same bug in two runs: allowed (run comparison)
        await rejects(session, lambda: add(session, bug(r1)), "uq_bugs_run_id_fingerprint")

    async def test_a_project_has_at_most_one_credential_row(self, session: AsyncSession) -> None:
        p = await project(session)
        await add(
            session, ProjectCredentials(project_id=p.id, username_enc=b"u", password_enc=b"p")
        )
        session.expunge_all()
        await rejects(
            session,
            lambda: add(
                session, ProjectCredentials(project_id=p.id, username_enc=b"u", password_enc=b"p")
            ),
            "pk_project_credentials",
        )


class TestChecks:
    @pytest.mark.parametrize("url", ["ftp://x.io", "javascript:alert(1)", "localhost:8080", ""])
    async def test_base_url_must_be_http(self, session: AsyncSession, url: str) -> None:
        u = await user(session)
        await rejects(
            session,
            lambda: add(session, Project(owner_id=u.id, name="x", base_url=url)),
            "ck_projects_base_url_http",
        )

    @pytest.mark.parametrize("url", ["http://localhost:8080", "https://shop.example.com/a"])
    async def test_http_and_https_base_urls_are_accepted(
        self, session: AsyncSession, url: str
    ) -> None:
        u = await user(session)
        await add(session, Project(owner_id=u.id, name="x", base_url=url))

    async def test_a_run_cannot_finish_before_it_started(self, session: AsyncSession) -> None:
        await rejects(
            session,
            lambda: run(session, started_at=NOW, finished_at=NOW - timedelta(seconds=1)),
            "ck_test_runs_finished_after_start",
        )

    async def test_run_times_may_be_equal_or_missing(self, session: AsyncSession) -> None:
        p = await project(session)
        await run(session, p, started_at=NOW, finished_at=NOW)
        await run(session, p, started_at=NOW)
        await run(session, p, finished_at=NOW)  # cancelled while queued

    @pytest.mark.parametrize("value", [-0.01, 1.01])
    async def test_confidence_must_be_between_0_and_1(
        self, session: AsyncSession, value: float
    ) -> None:
        r = await run(session)
        await rejects(
            session, lambda: add(session, bug(r, confidence=value)), "ck_bugs_confidence_range"
        )

    @pytest.mark.parametrize("value", [0.0, 1.0, None])
    async def test_confidence_bounds_are_inclusive(
        self, session: AsyncSession, value: float | None
    ) -> None:
        r = await run(session)
        await add(session, bug(r, confidence=value))

    async def test_occurrences_must_be_positive(self, session: AsyncSession) -> None:
        r = await run(session)
        await rejects(
            session, lambda: add(session, bug(r, occurrences=0)), "ck_bugs_occurrences_positive"
        )

    async def test_project_name_is_at_most_100_characters(self, session: AsyncSession) -> None:
        u = await user(session)
        await add(session, Project(owner_id=u.id, name="x" * 100, base_url="http://a"))
        await rejects(
            session,
            lambda: add(session, Project(owner_id=u.id, name="x" * 101, base_url="http://a")),
            "value too long",
        )

    async def test_required_columns_are_not_null(self, session: AsyncSession) -> None:
        await rejects(
            session,
            lambda: session.execute(text("INSERT INTO users (email) VALUES ('n@x.io')")),
            "password_hash",
        )


class TestDeletes:
    async def count(self, session: AsyncSession, model: type[Any]) -> int:
        return int(await session.scalar(select(func.count()).select_from(model)) or 0)

    async def filled_run(self, session: AsyncSession) -> TestRun:
        r = await run(session)
        shot = screenshot(r)
        await add(session, shot)
        st = step(r, screenshot_id=shot.id)
        await add(session, st)
        await add(
            session,
            bug(r, first_step_id=st.id, screenshot_id=shot.id),
            RunEvent(run_id=r.id, seq=0, type="status", payload={}),
        )
        return r

    async def test_deleting_a_project_removes_all_its_run_data(self, session: AsyncSession) -> None:
        r = await self.filled_run(session)
        await add(
            session,
            ProjectCredentials(project_id=r.project_id, username_enc=b"u", password_enc=b"p"),
        )
        await session.execute(text("DELETE FROM projects WHERE id = :i"), {"i": r.project_id})
        for model in (ProjectCredentials, TestRun, Step, Screenshot, Bug, RunEvent):
            assert await self.count(session, model) == 0, model.__tablename__

    async def test_deleting_a_user_removes_their_projects(self, session: AsyncSession) -> None:
        r = await self.filled_run(session)
        p = await session.get(Project, r.project_id)
        assert p is not None
        await session.execute(text("DELETE FROM users WHERE id = :i"), {"i": p.owner_id})
        assert await self.count(session, Project) == 0
        assert await self.count(session, Bug) == 0

    async def test_deleting_the_user_who_confirmed_consent(self, session: AsyncSession) -> None:
        u = await user(session)
        await project(session, u, consent_confirmed_at=NOW, consent_confirmed_by=u.id)
        await session.execute(text("DELETE FROM users WHERE id = :i"), {"i": u.id})
        assert await self.count(session, Project) == 0

    async def test_deleting_a_screenshot_keeps_steps_and_bugs(self, session: AsyncSession) -> None:
        r = await self.filled_run(session)
        await session.execute(text("DELETE FROM screenshots WHERE run_id = :i"), {"i": r.id})
        session.expunge_all()
        st = await session.scalar(select(Step))
        b = await session.scalar(select(Bug))
        assert st is not None
        assert st.screenshot_id is None
        assert b is not None
        assert b.screenshot_id is None

    async def test_deleting_a_step_keeps_the_bug(self, session: AsyncSession) -> None:
        r = await self.filled_run(session)
        await session.execute(text("DELETE FROM steps WHERE run_id = :i"), {"i": r.id})
        session.expunge_all()
        b = await session.scalar(select(Bug))
        assert b is not None
        assert b.first_step_id is None

    async def test_a_run_must_belong_to_an_existing_project(self, session: AsyncSession) -> None:
        await rejects(
            session,
            lambda: add(
                session, TestRun(project_id=uuid.uuid4(), status=RunStatus.QUEUED, config={})
            ),
            "fk_test_runs_project_id_projects",
        )


class TestJson:
    async def test_json_columns_round_trip(self, session: AsyncSession) -> None:
        r = await run(session)
        await add(
            session,
            bug(
                r,
                evidence={"status": 500, "nested": {"a": [1, 2]}},
                repro_steps=["Open /", "Click Buy"],
            ),
        )
        session.expunge_all()
        b = await session.scalar(select(Bug))
        assert b is not None
        assert b.evidence == {"status": 500, "nested": {"a": [1, 2]}}
        assert b.repro_steps == ["Open /", "Click Buy"]

    async def test_credentials_are_stored_as_bytes(self, session: AsyncSession) -> None:
        p = await project(session)
        await add(
            session,
            ProjectCredentials(project_id=p.id, username_enc=b"\x00\xff", password_enc=b"gAAAA"),
        )
        session.expunge_all()
        c = await session.get(ProjectCredentials, p.id)
        assert c is not None
        assert c.username_enc == b"\x00\xff"
