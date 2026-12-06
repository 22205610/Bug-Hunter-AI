"""Projects, consent and stored site credentials: /api/projects/* (FR-3 to FR-6)."""

import uuid
from datetime import datetime
from typing import Annotated, Self
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Path, Query, Request, Response
from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    field_validator,
    model_validator,
)

from bughunter_api.dependencies import CurrentUser, DbDep
from bughunter_api.errors import ApiError
from bughunter_api.repositories.projects import ProjectRepository
from bughunter_api.services.projects import ProjectNotFoundError, ProjectService, ProjectView

router = APIRouter(prefix="/projects", tags=["projects"])

URL_MESSAGE = "enter an http(s) URL"  # wording from US-4


def check_base_url(value: str) -> str:
    """An absolute http(s) URL with a host, no embedded login, no whitespace.

    The scheme is lower-cased (the database check expects ``http://`` or ``https://``).
    """
    value = value.strip()
    parts = urlsplit(value)
    scheme = parts.scheme.lower()
    if (
        scheme not in {"http", "https"}
        or not parts.hostname
        or parts.username is not None  # "https://user:pass@site" would leak a login
        or any(c.isspace() for c in value)
    ):
        raise ValueError(URL_MESSAGE)
    try:
        parts.port  # noqa: B018 (raises ValueError for a port outside 0-65535)
    except ValueError as exc:
        raise ValueError(URL_MESSAGE) from exc
    return scheme + value[len(parts.scheme) :]


Name = Annotated[str, Field(min_length=1, max_length=100)]
BaseUrl = Annotated[str, Field(max_length=2048)]
Description = Annotated[str, Field(max_length=1000)]


class ProjectCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: Name
    base_url: BaseUrl
    description: Description | None = None

    _url = field_validator("base_url")(check_base_url)


class ProjectUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: Name | None = None
    base_url: BaseUrl | None = None
    description: Description | None = None

    @field_validator("base_url")
    @classmethod
    def _url(cls, value: str | None) -> str | None:
        return None if value is None else check_base_url(value)

    @field_validator("name")
    @classmethod
    def _name_not_null(cls, value: str | None) -> str | None:
        if value is None:
            raise ValueError("name cannot be null")
        return value

    @model_validator(mode="after")
    def _something_to_change(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("send at least one of name, base_url, description")
        if "base_url" in self.model_fields_set and self.base_url is None:
            raise ValueError("base_url cannot be null")
        return self


class ProjectOut(BaseModel):
    id: uuid.UUID
    name: str
    base_url: str
    description: str | None
    has_consent: bool
    consent_confirmed_at: datetime | None
    has_credentials: bool
    credentials_username: str | None = Field(
        description="Shown so the user knows which account is used; the password never is."
    )
    created_at: datetime
    updated_at: datetime

    @classmethod
    def of(cls, view: ProjectView) -> "ProjectOut":
        return cls(**vars(view))


class ProjectPage(BaseModel):
    total: int
    limit: int
    offset: int
    items: list[ProjectOut]


def must_be_true(value: bool) -> bool:
    if value is not True:
        raise ValueError("consent must be confirmed with true")
    return value


class ConsentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # StrictBool, not Literal[True]: since 1 == True in Python, a Literal would accept 1.
    confirmed: Annotated[StrictBool, AfterValidator(must_be_true)] = Field(
        description="The user confirms they own the site or have permission to test it.",
        json_schema_extra={"const": True},
    )


class TargetCredentials(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=1, max_length=200)


def get_service(request: Request, user: CurrentUser, db: DbDep) -> ProjectService:
    state = request.app.state
    return ProjectService(
        ProjectRepository(db, user.id),
        state.cipher,
        redis=state.redis,
        screenshots=state.screenshots,
    )


Service = Annotated[ProjectService, Depends(get_service)]
ProjectId = Annotated[uuid.UUID, Path(alias="projectId")]
NOT_FOUND = "Project not found."


@router.get("", summary="List my projects")
async def list_projects(
    service: Service,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ProjectPage:
    views, total = await service.page(limit, offset)
    return ProjectPage(
        total=total, limit=limit, offset=offset, items=[ProjectOut.of(v) for v in views]
    )


@router.post("", status_code=201, summary="Create a project")
async def create_project(body: ProjectCreate, service: Service) -> ProjectOut:
    description = body.description or None
    return ProjectOut.of(await service.create(body.name, body.base_url, description))


@router.get("/{projectId}", summary="Get a project")
async def get_project(project_id: ProjectId, service: Service) -> ProjectOut:
    try:
        return ProjectOut.of(await service.get(project_id))
    except ProjectNotFoundError as exc:
        raise ApiError(404, NOT_FOUND) from exc


@router.patch("/{projectId}", summary="Update name, URL or description")
async def update_project(
    project_id: ProjectId, body: ProjectUpdate, service: Service
) -> ProjectOut:
    fields = body.model_fields_set
    try:
        view = await service.update(
            project_id,
            name=body.name,
            base_url=body.base_url,
            description=body.description or None,
            clear_description="description" in fields and not body.description,
        )
    except ProjectNotFoundError as exc:
        raise ApiError(404, NOT_FOUND) from exc
    return ProjectOut.of(view)


@router.delete(
    "/{projectId}", status_code=204, summary="Delete a project with all runs, bugs and screenshots"
)
async def delete_project(project_id: ProjectId, service: Service) -> Response:
    try:
        await service.delete(project_id)
    except ProjectNotFoundError as exc:
        raise ApiError(404, NOT_FOUND) from exc
    return Response(status_code=204)


@router.post("/{projectId}/consent", summary="Confirm permission to test the project's site")
async def confirm_consent(
    project_id: ProjectId, body: ConsentRequest, service: Service, user: CurrentUser
) -> ProjectOut:
    try:
        return ProjectOut.of(await service.confirm_consent(project_id, user.id))
    except ProjectNotFoundError as exc:
        raise ApiError(404, NOT_FOUND) from exc


@router.put(
    "/{projectId}/credentials",
    status_code=204,
    summary="Store login credentials for the target site (encrypted at rest)",
)
async def set_credentials(
    project_id: ProjectId, body: TargetCredentials, service: Service
) -> Response:
    try:
        await service.set_credentials(project_id, body.username, body.password)
    except ProjectNotFoundError as exc:
        raise ApiError(404, NOT_FOUND) from exc
    return Response(status_code=204)


@router.delete("/{projectId}/credentials", status_code=204, summary="Remove stored credentials")
async def delete_credentials(project_id: ProjectId, service: Service) -> Response:
    try:
        await service.delete_credentials(project_id)
    except ProjectNotFoundError as exc:
        raise ApiError(404, NOT_FOUND) from exc
    return Response(status_code=204)
