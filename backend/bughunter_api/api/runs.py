"""Test runs: /api/projects/{projectId}/runs and /api/runs/{runId} (US-6, US-7, FR-7 to FR-10)."""

import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Query, Request
from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator

from bughunter_api.api.projects import NOT_FOUND as PROJECT_NOT_FOUND
from bughunter_api.api.projects import ProjectId
from bughunter_api.dependencies import CurrentUser, DbDep
from bughunter_api.errors import ApiError
from bughunter_api.services.runs import (
    ConsentRequiredError,
    ProjectNotFoundError,
    QueueUnavailableError,
    RunFinishedError,
    RunNotFoundError,
    RunService,
)
from bughunter_db import TestRun
from bughunter_db.enums import BugCategory, RunStatus

router = APIRouter(tags=["runs"])

RUN_NOT_FOUND = "Run not found."
NO_CONSENT = "Confirm that you own this site or have permission to test it before starting a run."
ALREADY_FINISHED = "The run has already finished."
QUEUE_DOWN = "Runs cannot be started right now; please try again shortly."
RETRY_AFTER_S = "30"


class RunConfig(BaseModel):
    """What a run may do. Strict integers: ``"30"`` or ``true`` are not step counts."""

    model_config = ConfigDict(extra="forbid")

    max_steps: Annotated[StrictInt, Field(ge=1, le=100)] = 30
    max_duration_s: Annotated[StrictInt, Field(ge=60, le=900)] = 300
    llm_provider: Literal["gemini", "ollama"] = "gemini"
    detectors: Annotated[list[BugCategory], Field(min_length=1)] = Field(
        default_factory=lambda: list(BugCategory),
        json_schema_extra={"uniqueItems": True},
    )
    # The contract's focus is a string, not nullable: no focus means no key in the output.
    focus: Annotated[str, Field(max_length=500)] | None = Field(
        default=None,
        description='Optional instruction, e.g. "test the checkout form".',
        exclude_if=lambda value: value is None,
    )

    @field_validator("detectors")
    @classmethod
    def _unique(cls, value: list[BugCategory]) -> list[BugCategory]:
        if len(set(value)) != len(value):
            raise ValueError("each detector may be listed once")
        return value

    @field_validator("focus")
    @classmethod
    def _blank_is_none(cls, value: str | None) -> str | None:
        return value.strip() or None if value is not None else None


class RunStats(BaseModel):
    steps: int
    bugs: int
    llm_calls: int
    llm_fallbacks: int
    invalid_llm_outputs: int


class RunOut(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    status: RunStatus
    config: RunConfig
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    error: str | None
    stats: RunStats

    @classmethod
    def of(cls, run: TestRun) -> "RunOut":
        return cls(
            id=run.id,
            project_id=run.project_id,
            status=run.status,
            config=RunConfig.model_validate(run.config),
            created_at=run.created_at,
            started_at=run.started_at,
            finished_at=run.finished_at,
            error=run.error,
            stats=RunStats(
                steps=run.steps_count,
                bugs=run.bugs_count,
                llm_calls=run.llm_calls,
                llm_fallbacks=run.llm_fallbacks,
                invalid_llm_outputs=run.invalid_llm_outputs,
            ),
        )


class RunPage(BaseModel):
    total: int
    limit: int
    offset: int
    items: list[RunOut]


def get_service(request: Request, user: CurrentUser, db: DbDep) -> RunService:
    state = request.app.state
    return RunService(db, user.id, queue=state.queue, redis=state.redis)


Service = Annotated[RunService, Depends(get_service)]
RunId = Annotated[uuid.UUID, Path(alias="runId")]


@router.get("/projects/{projectId}/runs", summary="Run history of a project, newest first")
async def list_runs(
    project_id: ProjectId,
    service: Service,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> RunPage:
    try:
        runs, total = await service.page(project_id, limit, offset)
    except ProjectNotFoundError as exc:
        raise ApiError(404, PROJECT_NOT_FOUND) from exc
    return RunPage(total=total, limit=limit, offset=offset, items=[RunOut.of(r) for r in runs])


@router.post(
    "/projects/{projectId}/runs",
    status_code=202,
    summary="Queue a new test run",
    responses={
        409: {"description": "No testing consent recorded for this project"},
        503: {"description": "The job queue is unavailable; the run is recorded as failed"},
    },
)
async def start_run(project_id: ProjectId, body: RunConfig, service: Service) -> RunOut:
    config = body.model_dump(mode="json")
    try:
        return RunOut.of(await service.start(project_id, config))
    except ProjectNotFoundError as exc:
        raise ApiError(404, PROJECT_NOT_FOUND) from exc
    except ConsentRequiredError as exc:
        raise ApiError(409, NO_CONSENT) from exc
    except QueueUnavailableError as exc:
        raise ApiError(503, QUEUE_DOWN, headers={"Retry-After": RETRY_AFTER_S}) from exc


@router.get("/runs/{runId}", summary="Run status, configuration and statistics")
async def get_run(run_id: RunId, service: Service) -> RunOut:
    try:
        return RunOut.of(await service.get(run_id))
    except RunNotFoundError as exc:
        raise ApiError(404, RUN_NOT_FOUND) from exc


@router.post(
    "/runs/{runId}/cancel",
    status_code=202,
    summary="Cancel a queued or running run",
    responses={409: {"description": "Run already finished"}},
)
async def cancel_run(run_id: RunId, service: Service) -> RunOut:
    try:
        return RunOut.of(await service.cancel(run_id))
    except RunNotFoundError as exc:
        raise ApiError(404, RUN_NOT_FOUND) from exc
    except RunFinishedError as exc:
        raise ApiError(409, ALREADY_FINISHED) from exc
