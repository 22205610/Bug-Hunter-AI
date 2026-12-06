"""The test account: sign in, the account page, sign out (ADR 0017)."""

import secrets
from collections.abc import Iterator

import httpx
import pytest
from conftest import LiveServer
from pydantic import SecretStr

from bughunter_demo.config import Settings

USER = "shopper@example.com"
PASSWORD = secrets.token_urlsafe(12)  # generated: no password is ever part of the code


def serve(settings: Settings) -> Iterator[str]:
    server = LiveServer(settings)
    server.start()
    yield server.base_url
    server.stop()


@pytest.fixture(scope="module")
def with_account() -> Iterator[str]:
    yield from serve(Settings(demo_bugs="none", demo_password=SecretStr(PASSWORD)))


@pytest.fixture(scope="module")
def without_account() -> Iterator[str]:
    yield from serve(Settings(demo_bugs="none"))


@pytest.fixture
def client(with_account: str) -> Iterator[httpx.Client]:
    with httpx.Client(base_url=with_account, timeout=20) as http:  # a new cookie jar each test
        yield http


def sign_in(http: httpx.Client, username: str = USER, password: str = PASSWORD) -> int:
    return http.post("/login", data={"username": username, "password": password}).status_code


def test_the_login_page_has_an_email_and_a_password_field(client: httpx.Client) -> None:
    page = client.get("/login").text
    assert 'type="email"' in page
    assert 'type="password"' in page
    assert 'href="/login">Sign in</a>' in client.get("/").text


def test_the_right_login_signs_in_and_shows_the_account(client: httpx.Client) -> None:
    response = client.post("/login", data={"username": f" {USER} ", "password": PASSWORD})
    assert response.status_code == 303
    assert response.headers["location"] == "/account"
    assert "httponly" in response.headers["set-cookie"].lower()
    account = client.get("/account")
    assert account.status_code == 200
    assert f"Signed in as <strong>{USER}</strong>" in account.text
    assert 'href="/account">Account</a>' in account.text  # the nav changes
    assert client.get("/login").headers["location"] == "/account"


@pytest.mark.parametrize(
    ("username", "password"),
    [(USER, PASSWORD + "x"), ("other@example.com", PASSWORD), (USER, "")],
)
def test_a_wrong_login_shows_an_error_and_never_the_password(
    client: httpx.Client, username: str, password: str
) -> None:
    response = client.post("/login", data={"username": username, "password": password})
    assert response.status_code == 200
    assert "Wrong email or password." in response.text
    assert f'value="{username}"' in response.text  # the e-mail is shown again
    assert PASSWORD not in response.text
    assert client.get("/account").headers["location"] == "/login"


def test_without_a_configured_password_nobody_can_sign_in(without_account: str) -> None:
    with httpx.Client(base_url=without_account, timeout=20) as http:
        assert sign_in(http, password="") == 200
        assert sign_in(http, password="anything") == 200
        assert http.get("/account").status_code == 303


def test_sign_out_ends_the_session(client: httpx.Client) -> None:
    assert sign_in(client) == 303
    token = client.cookies["pp_session"]
    response = client.post("/logout")
    assert response.status_code == 303
    assert client.get("/account").headers["location"] == "/login"
    # The old cookie no longer works either: the session is gone on the server.
    client.cookies.set("pp_session", token)
    assert client.get("/account").status_code == 303
    assert client.post("/logout").status_code == 303  # signing out twice is harmless
