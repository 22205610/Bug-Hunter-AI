"""Runs of a project with a saved site login (FR-5, ADR 0017): the worker decrypts it for the
run, the agent signs in, and the real values reach nothing but the browser - not the LLM, the
database, the live events or the logs."""

import io
import json
import logging
import secrets
import sys
import uuid
from collections.abc import Iterator
from typing import Any
from urllib.parse import quote_plus, urljoin

import pytest
from cryptography.fernet import Fernet
from pydantic import SecretStr
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from bughunter_agent.credentials import PASSWORD, USERNAME, Credentials
from bughunter_agent.llm.base import LLMRequest
from bughunter_agent.llm.fake import ScriptedProvider
from bughunter_db import Bug, ProjectCredentials, RunEvent, Step, TestRun
from bughunter_db.crypto import CredentialCipher
from bughunter_db.enums import RunStatus
from bughunter_worker.config import WorkerConfig
from bughunter_worker.logs import (
    TEXT_FORMAT,
    JsonFormatter,
    RedactingFormatter,
    RunIdFilter,
    redact_var,
)
from bughunter_worker.runner import agent_config, execute_run
from tests.conftest import FakeLLMs, LiveServer, ctx, new_run

Sessions = async_sessionmaker[AsyncSession]

USER = "shopper@example.com"
PASSWORD_VALUE = secrets.token_urlsafe(9) + ' &"/'  # generated, with characters to escape
KEY = Fernet.generate_key().decode()


@pytest.fixture(scope="module")
def login_shop() -> Iterator[LiveServer]:
    server = LiveServer("none", password=PASSWORD_VALUE).start()
    yield server
    server.stop()


@pytest.fixture
def keyed(config: WorkerConfig) -> WorkerConfig:
    return config.model_copy(update={"credentials_key": SecretStr(KEY)})


async def save_login(
    sessions: Sessions, run_id: uuid.UUID, key: str = KEY, password: str = PASSWORD_VALUE
) -> None:
    cipher = CredentialCipher(key)
    async with sessions() as session:
        run = await session.get(TestRun, run_id)
        assert run is not None
        session.add(
            ProjectCredentials(
                project_id=run.project_id,
                username_enc=cipher.encrypt(USER),
                password_enc=cipher.encrypt(password),
            )
        )
        await session.commit()


def element(prompt: str, label: str) -> str:
    rows = [line.split(" | ") for line in prompt.splitlines() if line.startswith("e-")]
    return next(row[0] for row in rows if len(row) > 2 and row[2] == label)


def sign_in_script() -> ScriptedProvider:
    """Open the login page, type both placeholders, submit, then look at the account."""
    moves: list[tuple[str, ...]] = [
        ("go", "/login"),
        ("type", "Email", USERNAME, ""),
        ("type", "Password", PASSWORD, "submit"),
        ("go", "/account"),
    ]

    def reply(request: LLMRequest) -> str:
        if not moves:
            return json.dumps({"type": "finish", "reasoning": "done"})
        kind, *args = moves.pop(0)
        prompt = request.messages[-1].text
        if kind == "go":
            page = next(
                line[14:] for line in prompt.splitlines() if line.startswith("Current page: ")
            )
            return json.dumps(
                {"type": "navigate", "url": urljoin(page, args[0]), "reasoning": "go"}
            )
        return json.dumps(
            {
                "type": "type",
                "element_id": element(prompt, args[0]),
                "text": args[1],
                "submit": bool(args[2]),
                "reasoning": "sign in",
            }
        )

    return ScriptedProvider(then=reply)


SECRET_FORMS = (USER, PASSWORD_VALUE, quote_plus(PASSWORD_VALUE), json.dumps(PASSWORD_VALUE)[1:-1])


def leaks(text: str) -> list[str]:
    return [form for form in SECRET_FORMS if form in text]


async def stored_text(sessions: Sessions, run_id: uuid.UUID) -> str:
    """Everything the run stored, as one JSON string."""
    async with sessions() as session:
        run = await session.get(TestRun, run_id)
        assert run is not None
        rows: list[Any] = [run.error, run.config]
        for model in (Step, Bug, RunEvent):
            for row in await session.scalars(select(model).where(model.run_id == run_id)):
                rows.append({c.name: getattr(row, c.name) for c in model.__table__.columns})
    return json.dumps(rows, default=str, ensure_ascii=False)


# --- a whole run --------------------------------------------------------------------------


async def test_a_run_signs_in_with_the_saved_login_and_leaks_it_nowhere(
    login_shop: LiveServer, sessions: Sessions, redis: Redis, keyed: WorkerConfig
) -> None:
    run_id = await new_run(sessions, login_shop.url, max_steps=6)
    await save_login(sessions, run_id)
    llm = sign_in_script()
    out = io.StringIO()
    handler = logging.StreamHandler(out)
    handler.addFilter(RunIdFilter())
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.addHandler(handler)
    level = root.level
    root.setLevel(logging.DEBUG)
    try:
        result = await execute_run(ctx(keyed, sessions, redis, FakeLLMs(llm)), str(run_id))
    finally:
        root.removeHandler(handler)
        root.setLevel(level)

    assert result == "completed"
    async with sessions() as session:
        steps = (
            await session.scalars(select(Step).where(Step.run_id == run_id).order_by(Step.idx))
        ).all()
    # Signed in: /account answered instead of sending the browser back to /login.
    assert [(s.url or "").removeprefix(login_shop.url) for s in steps] == [
        "about:blank",  # Step.url is the page a step started on; step 1 opens the shop
        "/",
        "/login",
        "/login",
        "/account",
    ]
    typed = [s.action["text"] for s in steps if s.action.get("type") == "type"]
    assert typed == [USERNAME, PASSWORD]

    assert "uses the project's saved site login" in out.getvalue()
    sent = [r.system for r in llm.requests] + [m.text for r in llm.requests for m in r.messages]
    assert any(f'value="{USERNAME}"' in text for text in sent)  # the page echoed it back
    for text in [*sent, await stored_text(sessions, run_id), out.getvalue()]:
        assert leaks(text) == []
    # The context variable is reset: later lines in this task are not redacted any more.
    assert redact_var.get() is None


# --- a login the worker cannot use ---------------------------------------------------------


@pytest.mark.parametrize(
    ("key", "stored_with", "message"),
    [
        (None, KEY, "saved site login: CREDENTIALS_KEY is not set on the worker"),
        ("not-a-key", KEY, "saved site login: CREDENTIALS_KEY on the worker is not valid"),
        (
            KEY,
            Fernet.generate_key().decode(),
            "saved site login: it cannot be decrypted with the worker's CREDENTIALS_KEY "
            "(it must match the backend's key)",
        ),
    ],
    ids=["no key", "invalid key", "other key"],
)
async def test_a_login_the_worker_cannot_decrypt_fails_the_run_clearly(
    login_shop: LiveServer,
    sessions: Sessions,
    redis: Redis,
    config: WorkerConfig,
    key: str | None,
    stored_with: str,
    message: str,
) -> None:
    run_id = await new_run(sessions, login_shop.url)
    await save_login(sessions, run_id, key=stored_with)
    worker = config.model_copy(
        update={"credentials_key": SecretStr(key) if key is not None else None}
    )
    llm = ScriptedProvider()

    result = await execute_run(ctx(worker, sessions, redis, FakeLLMs(llm)), str(run_id))

    assert result == "failed"
    async with sessions() as session:
        run = await session.get(TestRun, run_id)
        assert run is not None
        assert run.status is RunStatus.FAILED
        assert run.error == message
        assert run.steps_count == 0
    assert llm.requests == []  # it never tested the site logged out instead
    assert KEY not in message


async def test_a_project_without_a_login_needs_no_key(
    login_shop: LiveServer, sessions: Sessions, redis: Redis, config: WorkerConfig
) -> None:
    run_id = await new_run(sessions, login_shop.url, max_steps=1)
    assert config.credentials_key is None
    assert await execute_run(ctx(config, sessions, redis), str(run_id)) == "completed"


# --- pieces --------------------------------------------------------------------------------


def test_agent_config_carries_the_login() -> None:
    creds = Credentials(USER, PASSWORD_VALUE)
    assert agent_config("http://shop.test", {}, creds).credentials is creds
    assert agent_config("http://shop.test", {}).credentials is None


def error_record() -> logging.LogRecord:
    try:
        raise ValueError(f"page said {PASSWORD_VALUE}")
    except ValueError:
        exc_info = sys.exc_info()
    record = logging.LogRecord(
        "bughunter", logging.ERROR, __file__, 1, "typed %s", (USER,), exc_info
    )
    record.run_id = "r1"
    return record


@pytest.mark.parametrize("fmt", ["json", "text"])
def test_log_lines_are_redacted_while_a_run_has_a_login(fmt: str) -> None:
    formatter = JsonFormatter() if fmt == "json" else RedactingFormatter(TEXT_FORMAT)
    token = redact_var.set(Credentials(USER, PASSWORD_VALUE).redact)
    try:
        line = formatter.format(error_record())  # the message and the traceback
    finally:
        redact_var.reset(token)
    assert leaks(line) == []
    assert USERNAME in line
    assert PASSWORD in line
    # Outside a run with a login nothing is changed.
    assert leaks(formatter.format(error_record())) != []
