# 0014: A shared database package, migrated by the backend at start-up

**Status:** Accepted, 2026-12-06

## Context
Two processes write to PostgreSQL. The API stores users, projects and triage. The worker
stores each run's steps, bugs, screenshots and live events (ADR 0006). Both need the same
models. The worker must not depend on FastAPI, and the agent stays free of storage
(ADR 0007).

The schema also has to reach every environment the same way: a developer's laptop, CI and
`docker compose up`. More than one process may start at the same moment.

## Decision
- **One package, `bughunter_db`** (folder `db/`). It holds the SQLAlchemy 2 async models of
  the eight tables in [data-model.md](../architecture/data-model.md), the engine/session
  helpers and the Alembic migrations. Its only dependencies are SQLAlchemy, asyncpg and
  Alembic. It reads no settings; callers pass the URL.
- **Migrations ship inside the package** and run with `bughunter-db upgrade`. There is no
  `alembic.ini`: the configuration is built in code, so the command works from any folder and
  inside an image.
- **The backend container migrates before it serves** (`bughunter-db upgrade && uvicorn …`).
  The migration takes a PostgreSQL advisory lock inside its transaction. A second process that
  starts at the same time waits, then finds the schema at head and does nothing.
- **The design is tested.** Tests check that the models, the migrations and the documents
  agree:
  - The migrated database equals the models (Alembic's autogenerate comparison is empty).
  - The models match data-model.md: columns, types, nullability, foreign keys and their delete
    rules, unique keys and indexes.
  - The enums match the API contract.
  - The tests run against a real PostgreSQL 17, never SQLite, because citext, enums, JSONB and
    CHECK constraints behave differently there.

## Consequences
- The backend image is built from the repository root. `backend/Dockerfile.dockerignore`
  sends only the two packages it needs, so `.env` and local data never reach the build.
- Database tests need PostgreSQL: `docker compose up -d postgres` locally, a service
  container in CI. `POSTGRES_PORT` moves the host port when 5432 is taken.
- A schema change needs three edits that the tests hold together: the model, a new
  migration (`bughunter-db revision -m …`), and data-model.md.
- Migrations run automatically on start. A destructive migration must therefore be written
  to be safe for the running version (expand, then contract in a later release).
- Writing the constraint tests found one design flaw. `projects.consent_confirmed_by` had no
  delete rule, and PostgreSQL then refused to delete a user who had confirmed consent on
  their own project. It is now `ON DELETE SET NULL`.
