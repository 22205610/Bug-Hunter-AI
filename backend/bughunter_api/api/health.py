"""Liveness endpoint used by Docker healthchecks and the frontend."""

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel

from bughunter_api import __version__
from bughunter_api.dependencies import SettingsDep

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    status: Literal["ok"]
    version: str
    environment: str


@router.get("/health")
async def health(settings: SettingsDep) -> HealthResponse:
    return HealthResponse(status="ok", version=__version__, environment=settings.environment)
