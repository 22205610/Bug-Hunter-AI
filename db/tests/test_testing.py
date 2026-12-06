"""The test helpers: finding the server and reporting an unreachable one clearly."""

from pathlib import Path

import pytest

from bughunter_db import testing


@pytest.fixture
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in (*testing.DOTENV_KEYS, "TEST_DATABASE_URL"):
        monkeypatch.delenv(key, raising=False)


def test_explicit_url_wins(clean_env: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TEST_DATABASE_URL", "postgresql+asyncpg://x:y@db:1/postgres")
    assert testing.server_url() == "postgresql+asyncpg://x:y@db:1/postgres"


def test_reads_only_postgres_values_from_dotenv(clean_env: None, tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.write_text("GEMINI_API_KEY=secret\nPOSTGRES_PORT = 5433\nPOSTGRES_USER=u\n# note\n")
    assert testing.dotenv_postgres(env) == {"POSTGRES_PORT": "5433", "POSTGRES_USER": "u"}
    assert testing.server_url(env) == "postgresql+asyncpg://u:change-me@localhost:5433/postgres"


def test_environment_overrides_dotenv(
    clean_env: None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = tmp_path / ".env"
    env.write_text("POSTGRES_PORT=5433\n")
    monkeypatch.setenv("POSTGRES_PORT", "6000")
    assert testing.server_url(env).endswith("@localhost:6000/postgres")


def test_defaults_without_any_configuration(clean_env: None, tmp_path: Path) -> None:
    empty = tmp_path / ".env"
    empty.write_text("")
    expected = "postgresql+asyncpg://bughunter:change-me@localhost:5432/postgres"
    assert testing.server_url(empty) == expected
    assert testing.dotenv_postgres(None) == {}


def test_finds_the_nearest_dotenv_upwards(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text("")
    nested = tmp_path / "a" / "b"
    nested.mkdir(parents=True)
    assert testing.find_dotenv(nested) == tmp_path / ".env"


async def test_unreachable_server_is_reported_clearly(
    clean_env: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TEST_DATABASE_URL", "postgresql+asyncpg://u:p@127.0.0.1:1/postgres")
    with pytest.raises(testing.DatabaseUnavailableError, match="docker compose up -d postgres"):
        async with testing.scratch_database("never"):
            pass  # pragma: no cover
