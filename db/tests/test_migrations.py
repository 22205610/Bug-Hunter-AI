"""Migrations: the migrated database equals the models, and downgrade undoes everything."""

import asyncio
import os
import sys
from typing import Any

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import Connection, text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from bughunter_db import migrate as cli
from bughunter_db.migrate import alembic_config
from bughunter_db.models import Base
from bughunter_db.testing import migrate, scratch_database

TABLES = {
    "users",
    "projects",
    "project_credentials",
    "test_runs",
    "steps",
    "screenshots",
    "bugs",
    "run_events",
}
ENUMS = {"run_status", "step_outcome", "bug_category", "severity", "triage_status"}


def diff(conn: Connection) -> list[Any]:
    ctx = MigrationContext.configure(conn, opts={"compare_type": True})
    return list(compare_metadata(ctx, Base.metadata))


async def schema(url: str) -> tuple[set[str], set[str]]:
    eng = create_async_engine(url)
    try:
        async with eng.connect() as conn:
            tables = await conn.scalars(
                text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
            )
            table_names = set(tables)
            types = await conn.scalars(text("SELECT typname FROM pg_type WHERE typtype = 'e'"))
            return table_names, set(types)
    finally:
        await eng.dispose()


async def test_migrated_database_matches_the_models_exactly(engine: AsyncEngine) -> None:
    async with engine.connect() as conn:
        assert await conn.run_sync(diff) == []


async def test_migrations_form_one_line_ending_at_head(database_url: str) -> None:
    scripts = ScriptDirectory.from_config(alembic_config(database_url))
    assert len(scripts.get_heads()) == 1
    eng = create_async_engine(database_url)
    try:
        async with eng.connect() as conn:
            current = await conn.scalar(text("SELECT version_num FROM alembic_version"))
    finally:
        await eng.dispose()
    assert current == scripts.get_current_head()


async def test_upgrade_creates_every_table_and_downgrade_removes_them() -> None:
    async with scratch_database("bughunter_mig") as url:
        await migrate(url)
        tables, types = await schema(url)
        assert tables == TABLES | {"alembic_version"}
        assert types == ENUMS

        await migrate(url, "base", down=True)
        tables, types = await schema(url)
        assert tables == {"alembic_version"}
        assert types == set()

        await migrate(url)  # and it can be applied again
        assert (await schema(url))[0] == TABLES | {"alembic_version"}


async def test_concurrent_upgrades_do_not_collide() -> None:
    """Containers starting together each run ``bughunter-db upgrade``; the advisory lock makes
    the later ones wait and then find the database already at head. Separate processes, as in
    production: Alembic's migration context is process-global, so threads cannot test this."""
    async with scratch_database("bughunter_race") as url:
        env = {**os.environ, "DATABASE_URL": url}
        procs = [
            await asyncio.create_subprocess_exec(
                sys.executable,
                "-m",
                "bughunter_db.migrate",
                "upgrade",
                env=env,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
            for _ in range(3)
        ]
        outputs = await asyncio.wait_for(asyncio.gather(*(p.communicate() for p in procs)), 60)
        assert [p.returncode for p in procs] == [0, 0, 0], [o[0].decode() for o in outputs]
        applied = sum("Running upgrade  -> 0001" in o[0].decode() for o in outputs)
        assert applied == 1  # exactly one process created the schema
        assert (await schema(url))[0] == TABLES | {"alembic_version"}


def test_offline_mode_writes_the_sql(capsys: pytest.CaptureFixture[str]) -> None:
    url = "postgresql+asyncpg://user:pw@localhost/db"
    command.upgrade(alembic_config(url), "head", sql=True)
    sql = capsys.readouterr().out
    assert "CREATE EXTENSION IF NOT EXISTS citext" in sql
    assert "CREATE TABLE run_events" in sql
    assert "CREATE TYPE run_status AS ENUM" in sql


def test_config_escapes_percent_signs_in_the_url() -> None:
    cfg = alembic_config("postgresql+asyncpg://u:p%40ss@h/db")
    assert cfg.get_main_option("sqlalchemy.url") == "postgresql+asyncpg://u:p%40ss@h/db"


class TestCommandLine:
    def test_needs_a_database_url(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.delenv("DATABASE_URL", raising=False)
        assert cli.main(["current"]) == 2
        assert "DATABASE_URL" in capsys.readouterr().err

    def test_requires_a_command(self) -> None:
        with pytest.raises(SystemExit):
            cli.main([])

    @pytest.mark.parametrize(
        ("argv", "called", "args"),
        [
            (["upgrade"], "upgrade", ("head",)),
            (["upgrade", "0001"], "upgrade", ("0001",)),
            (["downgrade", "base"], "downgrade", ("base",)),
            (["current"], "current", ()),
        ],
    )
    def test_dispatches_to_alembic(
        self,
        monkeypatch: pytest.MonkeyPatch,
        argv: list[str],
        called: str,
        args: tuple[str, ...],
    ) -> None:
        calls: list[tuple[str, tuple[Any, ...], dict[str, Any]]] = []
        for name in ("upgrade", "downgrade", "current", "revision"):
            monkeypatch.setattr(
                command,
                name,
                lambda *a, _n=name, **kw: calls.append((_n, a[1:], kw)),
            )
        monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@h/db")
        assert cli.main(argv) == 0
        assert calls == [(called, args, {})]

    def test_revision_autogenerates(self, monkeypatch: pytest.MonkeyPatch) -> None:
        seen: dict[str, Any] = {}
        monkeypatch.setattr(command, "revision", lambda cfg, **kw: seen.update(kw))
        assert cli.main(["--url", "postgresql+asyncpg://u:p@h/db", "revision", "-m", "x"]) == 0
        assert seen == {"message": "x", "autogenerate": True}

    async def test_runs_real_migrations_from_the_url_variable(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        async with scratch_database("bughunter_cli") as url:
            monkeypatch.setenv("DATABASE_URL", url)
            assert await asyncio.to_thread(cli.main, ["upgrade"]) == 0
            assert (await schema(url))[0] == TABLES | {"alembic_version"}
            assert await asyncio.to_thread(cli.main, ["downgrade", "base"]) == 0
            assert (await schema(url))[0] == {"alembic_version"}
