"""What a run found: steps, event log, bugs, triage, comparison, screenshots and the report
(FR-14, FR-27 to FR-31, NFR-20)."""

import asyncio
import uuid
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Path, Query, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field

from bughunter_api.api.runs import RUN_NOT_FOUND, RunId
from bughunter_api.dependencies import CurrentUser, DbDep
from bughunter_api.errors import ApiError
from bughunter_api.reports import CSP, render_html, render_pdf
from bughunter_api.repositories.results import ResultRepository
from bughunter_api.repositories.runs import RunRepository
from bughunter_api.services.results import (
    Comparison,
    DifferentProjectError,
    NotFoundError,
    ResultService,
    RunActiveError,
)
from bughunter_db import Bug, Step
from bughunter_db.enums import BugCategory, Severity, StepOutcome, TriageStatus

router = APIRouter()

BUG_NOT_FOUND = "Bug not found."
SCREENSHOT_NOT_FOUND = "Screenshot not found."
STILL_RUNNING = "The run has not finished yet."
NOT_SAME_PROJECT = "Only runs of the same project can be compared."


def omit_none(value: object) -> bool:
    return value is None


class StepOut(BaseModel):
    index: int
    url: str
    page_title: str | None = Field(default=None, exclude_if=omit_none)
    action: dict[str, Any]
    outcome: StepOutcome
    error: str | None
    duration_ms: int
    screenshot_id: uuid.UUID | None

    @classmethod
    def of(cls, step: Step) -> "StepOut":
        return cls(
            index=step.idx,
            url=step.url or "",
            page_title=step.page_title,
            action=step.action,
            outcome=step.outcome,
            error=step.error,
            duration_ms=max(0, step.duration_ms or 0),
            screenshot_id=step.screenshot_id,
        )


class StepPage(BaseModel):
    total: int
    limit: int
    offset: int
    items: list[StepOut]


class BugOut(BaseModel):
    id: uuid.UUID
    run_id: uuid.UUID
    fingerprint: str
    title: str
    description: str | None = Field(default=None, exclude_if=omit_none)
    category: BugCategory
    severity: Severity
    url: str
    detector: str
    confidence: float
    occurrences: int
    screenshot_id: uuid.UUID | None
    repro_steps: list[str]
    evidence: dict[str, Any]
    triage: TriageStatus

    @classmethod
    def of(cls, bug: Bug) -> "BugOut":
        return cls(
            id=bug.id,
            run_id=bug.run_id,
            fingerprint=bug.fingerprint,
            title=bug.title,
            description=bug.description,
            category=bug.category,
            severity=bug.severity,
            url=bug.url,
            detector=bug.detector,
            confidence=bug.confidence if bug.confidence is not None else 0.0,
            occurrences=bug.occurrences,
            screenshot_id=bug.screenshot_id,
            repro_steps=bug.repro_steps,
            evidence=bug.evidence,
            triage=bug.triage,
        )


class SeverityCounts(BaseModel):
    critical: int
    high: int
    medium: int
    low: int


class BugList(BaseModel):
    items: list[BugOut]
    counts: SeverityCounts = Field(description="Bugs of the whole run per severity, unfiltered.")


class BugTriage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    triage: TriageStatus


class RunComparison(BaseModel):
    base_run_id: uuid.UUID
    head_run_id: uuid.UUID
    new: list[BugOut]
    fixed: list[BugOut]
    persisting: list[BugOut]

    @classmethod
    def of(cls, c: Comparison) -> "RunComparison":
        return cls(
            base_run_id=c.base.id,
            head_run_id=c.head.id,
            new=[BugOut.of(b) for b in c.new],
            fixed=[BugOut.of(b) for b in c.fixed],
            persisting=[BugOut.of(b) for b in c.persisting],
        )


def get_service(request: Request, user: CurrentUser, db: DbDep) -> ResultService:
    return ResultService(
        RunRepository(db, user.id), ResultRepository(db, user.id), request.app.state.screenshots
    )


Service = Annotated[ResultService, Depends(get_service)]
BugId = Annotated[uuid.UUID, Path(alias="bugId")]
ScreenshotId = Annotated[uuid.UUID, Path(alias="screenshotId")]


def not_found(detail: str) -> ApiError:
    return ApiError(404, detail)


@router.get("/runs/{runId}/steps", tags=["runs"], summary="Recorded steps of a run, in order")
async def list_steps(
    run_id: RunId,
    service: Service,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> StepPage:
    try:
        steps, total = await service.steps(run_id, limit, offset)
    except NotFoundError as exc:
        raise not_found(RUN_NOT_FOUND) from exc
    return StepPage(total=total, limit=limit, offset=offset, items=[StepOut.of(s) for s in steps])


@router.get(
    "/runs/{runId}/events",
    tags=["runs"],
    summary="Replay live events after a sequence number (WebSocket reconnect)",
)
async def list_events(
    run_id: RunId, service: Service, after_seq: Annotated[int, Query(ge=0)] = 0
) -> list[dict[str, Any]]:
    try:
        return await service.events(run_id, after_seq)
    except NotFoundError as exc:
        raise not_found(RUN_NOT_FOUND) from exc


@router.get("/runs/{runId}/bugs", tags=["bugs"], summary="Bugs of a run, most severe first")
async def list_bugs(
    run_id: RunId,
    service: Service,
    severity: Annotated[list[Severity] | None, Query()] = None,
    category: Annotated[list[BugCategory] | None, Query()] = None,
    triage: TriageStatus | None = None,
) -> BugList:
    try:
        bugs, counts = await service.bugs(
            run_id, severities=severity or (), categories=category or (), triage=triage
        )
    except NotFoundError as exc:
        raise not_found(RUN_NOT_FOUND) from exc
    return BugList(
        items=[BugOut.of(b) for b in bugs],
        counts=SeverityCounts(**{s.value: n for s, n in counts.items()}),
    )


@router.get(
    "/runs/{runId}/compare",
    tags=["runs"],
    summary="Compare this run with an earlier run of the same project",
)
async def compare_runs(
    run_id: RunId,
    service: Service,
    with_: Annotated[uuid.UUID, Query(alias="with", description="The earlier (baseline) run")],
) -> RunComparison:
    try:
        return RunComparison.of(await service.compare(run_id, with_))
    except NotFoundError as exc:
        raise not_found(RUN_NOT_FOUND) from exc
    except DifferentProjectError as exc:
        raise ApiError(422, NOT_SAME_PROJECT) from exc


@router.delete(
    "/runs/{runId}/screenshots",
    status_code=204,
    tags=["runs"],
    summary="Delete all screenshots of a run (privacy)",
    responses={409: {"description": "The run has not finished yet"}},
)
async def delete_run_screenshots(run_id: RunId, service: Service) -> Response:
    try:
        await service.delete_screenshots(run_id)
    except NotFoundError as exc:
        raise not_found(RUN_NOT_FOUND) from exc
    except RunActiveError as exc:
        raise ApiError(409, STILL_RUNNING) from exc
    return Response(status_code=204)


@router.get(
    "/bugs/{bugId}", tags=["bugs"], summary="Bug details with evidence and reproduction steps"
)
async def get_bug(bug_id: Annotated[uuid.UUID, Path(alias="bugId")], service: Service) -> BugOut:
    try:
        return BugOut.of(await service.bug(bug_id))
    except NotFoundError as exc:
        raise not_found(BUG_NOT_FOUND) from exc


@router.patch("/bugs/{bugId}", tags=["bugs"], summary="Mark a bug as confirmed or false positive")
async def triage_bug(bug_id: BugId, body: BugTriage, service: Service) -> BugOut:
    try:
        return BugOut.of(await service.triage(bug_id, body.triage))
    except NotFoundError as exc:
        raise not_found(BUG_NOT_FOUND) from exc


@router.get(
    "/screenshots/{screenshotId}",
    tags=["runs"],
    summary="Screenshot image (owner only)",
    response_class=FileResponse,
    responses={200: {"content": {"image/jpeg": {}}, "description": "JPEG image"}},
)
async def get_screenshot(screenshot_id: ScreenshotId, service: Service) -> FileResponse:
    try:
        file = await service.screenshot_file(screenshot_id)
    except NotFoundError as exc:
        raise not_found(SCREENSHOT_NOT_FOUND) from exc
    return FileResponse(
        file,
        media_type="image/jpeg",
        # Private: only this user's browser may keep it; short, so a deletion takes effect.
        headers={"Cache-Control": "private, max-age=300", "X-Content-Type-Options": "nosniff"},
    )


REPORT_TYPES = {"html": "text/html; charset=utf-8", "pdf": "application/pdf"}


@router.get(
    "/runs/{runId}/report",
    tags=["reports"],
    summary="Export the run report",
    response_class=Response,
    responses={
        200: {
            "description": "Self-contained report file",
            "content": {"text/html": {}, "application/pdf": {}},
        },
        409: {"description": "Run has not finished yet"},
    },
)
async def export_report(
    run_id: RunId, service: Service, format: Literal["html", "pdf"] = "html"
) -> Response:
    try:
        data = await service.report(run_id)
    except NotFoundError as exc:
        raise not_found(RUN_NOT_FOUND) from exc
    except RunActiveError as exc:
        raise ApiError(409, STILL_RUNNING) from exc
    document = render_html(data)
    body = await asyncio.to_thread(render_pdf, document) if format == "pdf" else document.encode()
    return Response(
        body,
        media_type=REPORT_TYPES[format],
        headers={
            "Content-Disposition": f'attachment; filename="bughunter-report-{run_id}.{format}"',
            "Content-Security-Policy": CSP,  # also when opened from the API, not only the file
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )
