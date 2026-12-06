"""Logging in with a saved test account (FR-5, ADR 0017).

The promise under test: the LLM only ever sees ``{{username}}``/``{{password}}``; the real values
are typed by the browser, and never appear in an LLM request, a stored step or bug, a status
message or a log line."""

import json
import logging
import secrets
from urllib.parse import quote, quote_plus

import pytest

from bughunter_agent.browser.executor import _first_line
from bughunter_agent.credentials import (
    MIN_REDACT_LENGTH,
    PASSWORD,
    USERNAME,
    Credentials,
    has_placeholder,
    redact_tree,
)
from bughunter_agent.guardrails import Guard
from bughunter_agent.llm.base import LLMRequest, Message
from bughunter_agent.llm.fake import ScriptedProvider
from bughunter_agent.llm.redact import RedactingProvider
from bughunter_agent.loop import AgentLoop, RunConfig
from bughunter_agent.models import (
    BugCategory,
    BugRecord,
    Element,
    NavigateAction,
    Observation,
    RunStatus,
    Severity,
    StepOutcome,
    StepRecord,
    TypeAction,
    Viewport,
)
from bughunter_agent.prompts import LOGIN, SIGN_IN_REMINDER, system_prompt
from bughunter_agent.sinks import MemorySink, RedactingSink
from tests.conftest import LOGIN_PASSWORD, LOGIN_USER
from tests.helpers import Tour

BASE = "http://shop.test"
SECRET = secrets.token_urlsafe(9) + " pass&word"  # generated, with characters to escape
CREDS = Credentials(username="ada@example.com", password=SECRET)


# --------------------------------------------------------------------- the credentials


def test_placeholders_resolve_to_the_real_values_and_nothing_else() -> None:
    assert CREDS.resolve(USERNAME) == "ada@example.com"
    assert CREDS.resolve(PASSWORD) == SECRET
    assert CREDS.resolve(f"x{PASSWORD}") == f"x{PASSWORD}"
    assert CREDS.resolve("plain") == "plain"


def test_the_values_never_show_in_repr_or_in_the_run_config() -> None:
    config = RunConfig(base_url=BASE, credentials=CREDS)
    for text in (repr(CREDS), str(CREDS), repr(config)):
        assert SECRET not in text
        assert "ada@example.com" not in text
    assert config == RunConfig(base_url=BASE)  # not compared either


@pytest.mark.parametrize(
    "form",
    [SECRET, quote(SECRET, safe=""), quote_plus(SECRET), json.dumps(SECRET)[1:-1]],
    ids=["typed", "url-encoded", "form-encoded", "json-escaped"],
)
def test_redact_replaces_every_form_of_the_password(form: str) -> None:
    assert CREDS.redact(f"/search?q={form}&x=1") == f"/search?q={PASSWORD}&x=1"


def test_redact_replaces_the_username_and_prefers_the_longer_match() -> None:
    creds = Credentials(username="ada@example.com", password="ada@example.com-2024")
    assert creds.redact("ada@example.com-2024 / ada@example.com") == f"{PASSWORD} / {USERNAME}"


def test_values_too_short_to_tell_from_ordinary_text_are_left_alone() -> None:
    short = "x" * (MIN_REDACT_LENGTH - 1)
    creds = Credentials(username=short, password=short)
    assert creds.redact(f"a {short} b") == f"a {short} b"


def test_redact_tree_reaches_every_string() -> None:
    tree = {"url": f"/a?p={SECRET}", SECRET: [1, (f"{SECRET}!", None)], "n": 3}
    assert redact_tree(tree, CREDS.redact) == {
        "url": f"/a?p={PASSWORD}",
        PASSWORD: [1, [f"{PASSWORD}!", None]],
        "n": 3,
    }


def test_has_placeholder() -> None:
    assert has_placeholder(f"x{USERNAME}")
    assert not has_placeholder("{{user}}")


# --------------------------------------------------------------------- the guard


def page(url: str = BASE + "/login") -> Observation:
    return Observation(
        step=1,
        url=url,
        title="Sign in",
        viewport=Viewport(width=1280, height=800, scroll_y=0, page_height=800),
        elements=[
            Element(id="e-000001", role="textbox", tag="input", type="email", label="Email"),
            Element(id="e-000002", role="textbox", tag="input", type="password", label="Password"),
            Element(id="e-000003", role="textbox", tag="input", label="Search"),
        ],
    )


def typed(element_id: str, text: str) -> TypeAction:
    return TypeAction(reasoning="log in", element_id=element_id, text=text)


@pytest.mark.parametrize(
    ("element_id", "text", "url", "reason"),
    [
        ("e-000001", USERNAME, BASE + "/login", None),
        ("e-000002", PASSWORD, BASE + "/login", None),
        ("e-000003", USERNAME, BASE + "/login", None),  # any visible field may take it
        ("e-000001", PASSWORD, BASE + "/login", "only typed into a password field"),
        ("e-000003", PASSWORD, BASE + "/login", "only typed into a password field"),
        ("e-000002", USERNAME, BASE + "/login", "not typed into a password field"),
        ("e-000002", f"{PASSWORD}1", BASE + "/login", "as the whole text"),
        ("e-000001", f"{USERNAME} {PASSWORD}", BASE + "/login", "as the whole text"),
        ("e-000002", PASSWORD, "http://evil.test/login", "only typed on http://shop.test"),
        ("e-000002", "ordinary", BASE + "/login", None),
    ],
)
def test_the_guard_decides_where_the_login_may_be_typed(
    element_id: str, text: str, url: str, reason: str | None
) -> None:
    blocked = Guard(BASE, login=True).check(typed(element_id, text), page(url))
    assert blocked == reason if reason is None else reason in (blocked or "")


def test_without_a_saved_login_the_placeholders_are_blocked() -> None:
    guard = Guard(BASE)
    assert guard.check(typed("e-000002", PASSWORD), page()) == "this project has no saved login"
    assert guard.check(typed("e-000001", USERNAME), page()) == "this project has no saved login"


# --------------------------------------------------------------------- the prompt


def test_the_login_line_is_only_in_the_prompt_when_there_is_a_login() -> None:
    plain = system_prompt(BASE, "log ?out")
    with_login = system_prompt(BASE, "log ?out", login=True)
    assert LOGIN not in plain
    assert USERNAME not in plain
    assert with_login == plain.replace("\nRules:", LOGIN + "\nRules:", 1)
    assert USERNAME in with_login
    assert PASSWORD in with_login


# --------------------------------------------------------------------- the redacting layers


async def test_the_redacting_provider_cleans_every_text_but_keeps_images() -> None:
    inner = ScriptedProvider()
    provider = RedactingProvider(inner, CREDS.redact)
    await provider.complete(
        LLMRequest(
            system=f"site with {SECRET}",
            messages=(
                Message("user", f"value={quote_plus(SECRET)}", (b"\xff\xd8\xff",)),
                Message("assistant", "ada@example.com"),
            ),
        )
    )
    sent = inner.requests[0]
    assert provider.name == "scripted"
    assert sent.system == f"site with {PASSWORD}"
    assert [m.text for m in sent.messages] == [f"value={PASSWORD}", USERNAME]
    assert sent.messages[0].images == (b"\xff\xd8\xff",)


async def test_the_redacting_sink_cleans_steps_bugs_and_messages() -> None:
    inner = MemorySink()
    sink = RedactingSink(inner, CREDS.redact)
    step = StepRecord(
        index=1,
        url_before=f"{BASE}/search?q={quote_plus(SECRET)}",
        url_after=BASE + "/",
        action=NavigateAction(reasoning=f"why {SECRET}", url=f"/x?p={SECRET}"),
        target_label="ada@example.com",
        outcome=StepOutcome.FAILED,
        error=f"cannot type {SECRET}",
        duration_ms=5,
        screenshot=b"\xff\xd8\xff",
    )
    bug = BugRecord(
        fingerprint="f1",
        category=BugCategory.VALIDATION,
        severity=Severity.LOW,
        title=f"Shows {SECRET}",
        description=f"echo {SECRET}",
        url=f"{BASE}/?p={SECRET}",
        detector="d",
        confidence=1.0,
        evidence={"text": [SECRET]},
        reproduction_steps=[f"type {SECRET}"],
        first_step=1,
        screenshot=b"\xff\xd8\xff",
    )
    await sink.step_completed(step)
    await sink.step_completed(step.model_copy(update={"action": None}))
    await sink.bug_found(bug, True)
    await sink.run_status(RunStatus.FAILED, f"browser error at {SECRET}")
    await sink.run_status(RunStatus.COMPLETED)
    stored = json.dumps(
        [s.model_dump(mode="json") for s in inner.steps]
        + [b.model_dump(mode="json") for b, _ in inner.bugs]
        + [m for _, m in inner.statuses]
    )
    for secret in (SECRET, quote_plus(SECRET), "ada@example.com"):
        assert secret not in stored
    assert inner.steps[0].screenshot == b"\xff\xd8\xff"  # images are passed on unchanged
    assert inner.bugs[0][0].screenshot == b"\xff\xd8\xff"
    assert inner.steps[0].action is not None
    assert inner.steps[0].action.url == f"/x?p={PASSWORD}"  # type: ignore[union-attr]
    assert inner.statuses == [
        (RunStatus.FAILED, f"browser error at {PASSWORD}"),
        (RunStatus.COMPLETED, None),
    ]


def test_an_action_error_quoting_the_value_is_redacted_before_it_is_cut() -> None:
    error = RuntimeError("x" * 290 + SECRET + "\nsecond line")
    assert _first_line(error, CREDS) == ("x" * 290 + PASSWORD)[:300]
    assert _first_line(error) == ("x" * 290 + SECRET)[:300]


# --------------------------------------------------------------------- end to end


def secrets_in(text: str) -> list[str]:
    forms = {LOGIN_USER, LOGIN_PASSWORD, quote_plus(LOGIN_PASSWORD), json.dumps(LOGIN_PASSWORD)}
    return [form for form in forms if form in text]


def login_agent(
    url: str, llm: ScriptedProvider, sink: MemorySink, *, login: bool = True, **config: object
) -> AgentLoop:
    creds = Credentials(LOGIN_USER, LOGIN_PASSWORD) if login else None
    return AgentLoop(
        RunConfig(
            base_url=url,
            max_steps=10,
            max_duration_s=120.0,
            credentials=creds,
            **config,  # type: ignore[arg-type]
        ),
        llm,
        sink=sink,
    )


async def test_the_agent_signs_in_without_the_llm_seeing_the_login(
    login_shop: str, caplog: pytest.LogCaptureFixture
) -> None:
    llm = ScriptedProvider(
        then=Tour(
            [
                ("go", "/login"),
                ("type", "Email", USERNAME, False),
                ("type", "Password", PASSWORD, True),
                ("go", "/account"),
            ]
        )
    )
    sink = MemorySink()
    caplog.set_level(logging.DEBUG)
    result = await login_agent(login_shop, llm, sink, logic_judge=True).run()

    assert result.status is RunStatus.COMPLETED
    outcomes = [(s.outcome, s.url_after.removeprefix(login_shop)) for s in sink.steps]
    assert outcomes == [
        (StepOutcome.SUCCESS, "/"),
        (StepOutcome.SUCCESS, "/login"),
        (StepOutcome.SUCCESS, "/login"),
        (StepOutcome.SUCCESS, "/account"),  # signed in: /account no longer redirects
        (StepOutcome.SUCCESS, "/account"),
    ]
    # The model was told how to log in, and reminded on every step until it typed the password.
    assert LOGIN in llm.requests[0].system
    reminded = [SIGN_IN_REMINDER in r.messages[-1].text for r in llm.requests]
    assert reminded == [True, True, True, False, False]
    # It saw the typed username only as its placeholder.
    prompts = [m.text for r in llm.requests for m in r.messages]
    assert any(f'value="{USERNAME}"' in p for p in prompts)
    # The real values are nowhere: not in a request, a stored record or a log line.
    sent = [r.system for r in llm.requests] + prompts
    stored = [s.model_dump_json() for s in sink.steps] + [b.model_dump_json() for b, _ in sink.bugs]
    stored += [m or "" for _, m in sink.statuses]
    for text in sent + stored + [caplog.text]:
        assert secrets_in(text) == []
    typed_texts = [s.action.text for s in sink.steps if isinstance(s.action, TypeAction)]
    assert typed_texts == [USERNAME, PASSWORD]


async def test_the_password_placeholder_is_refused_in_a_visible_field(login_shop: str) -> None:
    llm = ScriptedProvider(then=Tour([("go", "/login"), ("type", "Email", PASSWORD, True)]))
    sink = MemorySink()
    await login_agent(login_shop, llm, sink).run()
    blocked = sink.steps[-1]
    assert blocked.outcome is StepOutcome.BLOCKED
    assert blocked.error == f"{PASSWORD} is only typed into a password field"


async def test_without_a_saved_login_the_agent_cannot_type_the_placeholders(
    login_shop: str,
) -> None:
    llm = ScriptedProvider(then=Tour([("go", "/login"), ("type", "Password", PASSWORD, True)]))
    sink = MemorySink()
    await login_agent(login_shop, llm, sink, login=False).run()
    assert LOGIN not in llm.requests[0].system
    assert not any(SIGN_IN_REMINDER in m.text for r in llm.requests for m in r.messages)
    assert sink.steps[-1].outcome is StepOutcome.BLOCKED
    assert sink.steps[-1].error == "this project has no saved login"
