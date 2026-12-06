"""SQLAlchemy models of the eight tables in docs/architecture/data-model.md.

Tests check that these models, the migrations and the document stay identical, so a change
here needs a migration (``alembic revision --autogenerate``) and a data-model.md update.
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    CHAR,
    REAL,
    BigInteger,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Identity,
    Index,
    Integer,
    LargeBinary,
    MetaData,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import CITEXT, JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from bughunter_db.enums import BugCategory, RunStatus, Severity, StepOutcome, TriageStatus

# Stable constraint names, so migrations can drop or alter them by name.
NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


def pg_enum(enum: type[Any], name: str) -> Enum:
    """A native PostgreSQL enum that stores the values (``'timed_out'``), not member names."""
    return Enum(
        enum,
        name=name,
        values_callable=lambda members: [m.value for m in members],
        validate_strings=True,
    )


RUN_STATUS = pg_enum(RunStatus, "run_status")
STEP_OUTCOME = pg_enum(StepOutcome, "step_outcome")
BUG_CATEGORY = pg_enum(BugCategory, "bug_category")
SEVERITY = pg_enum(Severity, "severity")
TRIAGE_STATUS = pg_enum(TriageStatus, "triage_status")


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


def uuid_pk() -> Mapped[uuid.UUID]:
    """UUIDv4 primary key: generated in Python, with a database default for raw SQL inserts."""
    return mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=func.gen_random_uuid(),
    )


def created_at() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


def updated_at() -> Mapped[datetime]:
    return mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


def counter() -> Mapped[int]:
    return mapped_column(Integer, nullable=False, default=0, server_default=text("0"))


def run_fk(*, index: bool = False) -> Mapped[uuid.UUID]:
    return mapped_column(
        ForeignKey("test_runs.id", ondelete="CASCADE"), nullable=False, index=index
    )


def screenshot_fk() -> Mapped[uuid.UUID | None]:
    return mapped_column(ForeignKey("screenshots.id", ondelete="SET NULL"), nullable=True)


class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = uuid_pk()
    email: Mapped[str] = mapped_column(CITEXT, nullable=False, unique=True)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = created_at()
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Project(Base):
    __tablename__ = "projects"
    __table_args__ = (CheckConstraint("base_url ~ '^https?://'", name="base_url_http"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    owner_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    base_url: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    consent_confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # SET NULL, not NO ACTION: PostgreSQL checks a NO ACTION reference before the owner_id
    # cascade has removed the project, so deleting a user who confirmed consent would fail.
    consent_confirmed_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = created_at()
    updated_at: Mapped[datetime] = updated_at()


class ProjectCredentials(Base):
    __tablename__ = "project_credentials"

    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True
    )
    username_enc: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    password_enc: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    updated_at: Mapped[datetime] = updated_at()


class TestRun(Base):
    __tablename__ = "test_runs"
    __test__ = False  # not a pytest test class, despite the name
    __table_args__ = (
        CheckConstraint(
            "finished_at IS NULL OR started_at IS NULL OR finished_at >= started_at",
            name="finished_after_start",
        ),
        Index("ix_test_runs_project_id_created_at", "project_id", text("created_at DESC")),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    status: Mapped[RunStatus] = mapped_column(RUN_STATUS, nullable=False)
    config: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    error: Mapped[str | None] = mapped_column(Text)
    steps_count: Mapped[int] = counter()
    bugs_count: Mapped[int] = counter()
    llm_calls: Mapped[int] = counter()
    llm_fallbacks: Mapped[int] = counter()
    invalid_llm_outputs: Mapped[int] = counter()
    created_at: Mapped[datetime] = created_at()
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Screenshot(Base):
    __tablename__ = "screenshots"

    id: Mapped[uuid.UUID] = uuid_pk()
    run_id: Mapped[uuid.UUID] = run_fk(index=True)
    path: Mapped[str] = mapped_column(Text, nullable=False)
    width: Mapped[int] = mapped_column(Integer, nullable=False)
    height: Mapped[int] = mapped_column(Integer, nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    created_at: Mapped[datetime] = created_at()


class Step(Base):
    __tablename__ = "steps"
    __table_args__ = (UniqueConstraint("run_id", "idx"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    run_id: Mapped[uuid.UUID] = run_fk()
    idx: Mapped[int] = mapped_column(Integer, nullable=False)
    url: Mapped[str | None] = mapped_column(Text)
    page_title: Mapped[str | None] = mapped_column(Text)
    action: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    outcome: Mapped[StepOutcome] = mapped_column(STEP_OUTCOME, nullable=False)
    error: Mapped[str | None] = mapped_column(Text)
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    llm_latency_ms: Mapped[int | None] = mapped_column(Integer)
    screenshot_id: Mapped[uuid.UUID | None] = screenshot_fk()
    created_at: Mapped[datetime] = created_at()


class Bug(Base):
    __tablename__ = "bugs"
    __table_args__ = (
        UniqueConstraint("run_id", "fingerprint"),
        CheckConstraint("confidence >= 0 AND confidence <= 1", name="confidence_range"),
        CheckConstraint("occurrences >= 1", name="occurrences_positive"),
        Index("ix_bugs_run_id_severity", "run_id", "severity"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    run_id: Mapped[uuid.UUID] = run_fk()
    fingerprint: Mapped[str] = mapped_column(CHAR(40), nullable=False, index=True)
    category: Mapped[BugCategory] = mapped_column(BUG_CATEGORY, nullable=False)
    severity: Mapped[Severity] = mapped_column(SEVERITY, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    detector: Mapped[str] = mapped_column(Text, nullable=False)
    confidence: Mapped[float | None] = mapped_column(REAL)
    occurrences: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default=text("1")
    )
    evidence: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    repro_steps: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    first_step_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("steps.id", ondelete="SET NULL")
    )
    screenshot_id: Mapped[uuid.UUID | None] = screenshot_fk()
    triage: Mapped[TriageStatus] = mapped_column(
        TRIAGE_STATUS,
        nullable=False,
        default=TriageStatus.UNTRIAGED,
        server_default=TriageStatus.UNTRIAGED.value,
    )
    triaged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = created_at()


class RunEvent(Base):
    __tablename__ = "run_events"
    __table_args__ = (UniqueConstraint("run_id", "seq"),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    run_id: Mapped[uuid.UUID] = run_fk()
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    type: Mapped[str] = mapped_column(Text, nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = created_at()
