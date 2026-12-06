"""Fixtures: demo shops on real ports (buggy, clean, and a second origin) and browser sessions."""

import secrets
import socket
import threading
import time
from collections.abc import AsyncIterator, Iterator

import pytest
import uvicorn
from pydantic import SecretStr

from bughunter_agent.browser.session import BrowserConfig, BrowserSession
from bughunter_demo.config import Settings
from bughunter_demo.main import create_app


class LiveServer:
    """The demo shop in a uvicorn thread, on a socket bound up front."""

    def __init__(
        self, demo_bugs: str, slow_scale: float = 0.1, password: str | None = None
    ) -> None:
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.port = self.sock.getsockname()[1]
        settings = Settings(
            demo_bugs=demo_bugs,
            demo_slow_scale=slow_scale,
            demo_password=SecretStr(password) if password else None,
        )
        app = create_app(settings)
        self.server = uvicorn.Server(uvicorn.Config(app, log_level="critical"))
        self.error: BaseException | None = None
        self.thread = threading.Thread(target=self._run, daemon=True)

    def _run(self) -> None:
        try:
            self.server.run(sockets=[self.sock])
        except BaseException as exc:
            self.error = exc

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def start(self) -> "LiveServer":
        self.thread.start()
        deadline = time.monotonic() + 30
        while not self.server.started:
            if not self.thread.is_alive() or time.monotonic() > deadline:
                raise RuntimeError(f"demo server did not start: {self.error!r}")
            time.sleep(0.02)
        return self

    def stop(self) -> None:
        self.server.should_exit = True
        self.thread.join(timeout=10)
        self.sock.close()


@pytest.fixture(scope="session")
def servers() -> Iterator[dict[str, LiveServer]]:
    live = {
        "buggy": LiveServer("all").start(),
        "clean": LiveServer("none").start(),
        "other": LiveServer("none").start(),  # a different origin, for domain-lock tests
        # The test account's password: generated, with characters that need escaping in a
        # URL and in JSON, so every redacted form of it is exercised.
        "login": LiveServer("none", password=LOGIN_PASSWORD).start(),
    }
    yield live
    for server in live.values():
        server.stop()


LOGIN_USER = "shopper@example.com"
LOGIN_PASSWORD = secrets.token_urlsafe(9) + ' &"/'


@pytest.fixture(scope="session")
def login_shop(servers: dict[str, LiveServer]) -> str:
    """A clean shop whose test account (LOGIN_USER, LOGIN_PASSWORD) can sign in."""
    return servers["login"].url


@pytest.fixture(scope="session")
def shop(servers: dict[str, LiveServer]) -> str:
    return servers["buggy"].url


@pytest.fixture(scope="session")
def clean_shop(servers: dict[str, LiveServer]) -> str:
    return servers["clean"].url


@pytest.fixture(scope="session")
def other_origin(servers: dict[str, LiveServer]) -> str:
    return servers["other"].url


@pytest.fixture
async def session(shop: str) -> AsyncIterator[BrowserSession]:
    async with BrowserSession(BrowserConfig(base_url=shop)) as s:
        yield s


@pytest.fixture
async def clean_session(clean_shop: str) -> AsyncIterator[BrowserSession]:
    async with BrowserSession(BrowserConfig(base_url=clean_shop)) as s:
        yield s
