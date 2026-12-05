from collections.abc import AsyncIterator

import pytest
from httpx import ASGITransport, AsyncClient

from bughunter_api.config import Settings
from bughunter_api.main import create_app


@pytest.fixture
def settings() -> Settings:
    return Settings(environment="test", cors_origins=["http://testclient"])


@pytest.fixture
async def client(settings: Settings) -> AsyncIterator[AsyncClient]:
    app = create_app(settings)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac
