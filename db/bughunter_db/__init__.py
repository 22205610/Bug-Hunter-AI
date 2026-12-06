"""Bug Hunter database layer, shared by the API (backend) and the worker.

It holds the SQLAlchemy models of the eight tables in docs/architecture/data-model.md,
the async engine/session helpers and the Alembic migrations. It does not depend on
FastAPI or on the agent (ADR 0014).
"""

from bughunter_db.models import (
    Base,
    Bug,
    Project,
    ProjectCredentials,
    RunEvent,
    Screenshot,
    Step,
    TestRun,
    User,
)
from bughunter_db.session import create_engine, session_factory

__all__ = [
    "Base",
    "Bug",
    "Project",
    "ProjectCredentials",
    "RunEvent",
    "Screenshot",
    "Step",
    "TestRun",
    "User",
    "create_engine",
    "session_factory",
]
