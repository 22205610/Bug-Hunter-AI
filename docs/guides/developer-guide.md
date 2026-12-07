# Developer guide

How to work on Bug Hunter: how the parts fit together, the everyday commands, and the steps
for the most common changes. Set-up (`make install`, services without Docker) is in the
[README](../../README.md#local-development-without-docker); the design itself is in
[`docs/architecture/`](../architecture/).

## How the parts fit together

```
Browser ──► frontend (Next.js) ──► backend (FastAPI) ──► PostgreSQL
                  ▲                    │   ▲
                  │ WebSocket          ▼   │ events (Redis pub/sub)
                  └────────────── Redis queue ──► worker (ARQ) ──► agent ──► Chromium ──► target site
                                                                    │
                                                                    └──► LLM (Gemini or Ollama)
```

| Package | Role | Read first |
|---|---|---|
| `agent` | The library that explores a site: observe → plan (LLM) → guard → act → detect, step after step. No web framework, no database: it reports through an `EventSink`. | `loop.py`, [agent design](../architecture/agent-design.md) |
| `worker` | Takes queued runs, runs the agent, stores steps, bugs and screenshots, publishes live events, recovers orphaned runs | `runner.py`, `sink.py` |
| `backend` | REST API and WebSocket for the dashboard: accounts, projects, runs, results, reports | `main.py`, `api/`, `services/` |
| `db` | SQLAlchemy models, Alembic migrations, encryption of saved site logins (shared by backend and worker) | `models.py`, [data model](../architecture/data-model.md) |
| `frontend` | The dashboard; calls the API from the browser with a generated, typed client | `src/lib/`, `src/components/` |
| `demo-site` | The shop with 20 switchable planted bugs, the evaluation target | [demo-site README](../../demo-site/README.md) |

Why it is built this way is recorded in the [architecture decision records](../adr/README.md);
read the ADR before changing what it decides.

## Everyday commands

| Command | What it does |
|---|---|
| `make check` | Everything CI runs except Docker: lint, types, all tests with coverage gates, docs checks, security scans |
| `make test` | All test suites |
| `make up` / `make down` / `make logs` | The full stack in Docker Compose |
| `cd <package> && ../.venv/bin/pytest -k name` | One package's tests, or some of them |
| `cd frontend && npm test` / `npm run e2e` | Dashboard unit tests / end-to-end tests (stack running) |
| `bughunter scan <url>` | Run the agent alone, from the command line |
| `bughunter evaluate …` | Measure the agent on the demo shop ([results](../evaluation/results.md)) |

## Ways of working

- **Commits:** [Conventional Commits](https://www.conventionalcommits.org) (`feat(agent): …`,
  `fix: …`, `docs(testing): …`), each explaining *why* in its body. The pre-commit hooks
  (installed by `make install`) run ruff, the format check, actionlint and gitleaks.
- **Done means:** tests for the change, all 10 CI jobs green, coverage of at least 70% per
  package (today 99–100%), docs and contracts updated (see the [test plan](../testing/test-plan.md#4-entry-and-exit-criteria)).
- **Decisions:** a choice others would ask "why?" about gets an ADR in `docs/adr/`.
- **Secrets:** only in the gitignored `.env`. Tests generate passwords and keys
  (`secrets.token_urlsafe`); gitleaks blocks a commit that contains one.
- **Tests never call a real AI model.** The agent's tests use `ScriptedProvider` with a
  scripted tour of the demo shop (`agent/tests/helpers.py`, `Tour`); the compose job uses
  `scripts/fake_ollama.py`.

## Common changes

### Add a detector (a new kind of bug check)

1. Write a class with `name`, `category` and `async def on_step(ctx) -> list[Finding]` (and
   `on_run_end` if it judges the whole run). Subclass `BaseDetector` in
   `agent/bughunter_agent/detectors/base.py`; `StepContext` gives you the step's action, the
   page before and after, and the evidence the browser collected (console messages,
   responses, load time).
2. Give each finding a `signature` that is the same for the same defect, so the bug tracker
   counts repeats instead of reporting them again.
3. Register its factory in `REGISTRY` in `detectors/__init__.py`. The loop does not change
   (NFR-12).
4. Test it with hand-made contexts (`agent/tests/test_detectors.py`) and on the demo shop
   (`test_loop.py`). Check that the clean shop still gives no bugs.

### Add an LLM provider

1. Implement the `LLMProvider` protocol (`agent/bughunter_agent/llm/base.py`): a `name` and
   `async def complete(request) -> LLMResponse`. Raise `ProviderUnavailableError` when the
   service cannot answer, so the chain falls back to the next provider.
2. Add it to `KNOWN` and `build_chain` in `agent/bughunter_agent/providers.py`, with its
   settings in `.env.example`.
3. Test it against a mock HTTP server (`agent/tests/test_llm.py`).

### Change a prompt

Prompts are versioned text files in `agent/bughunter_agent/prompts/v{N}/`. Never edit a version
that an evaluation used: copy it to `v{N+1}`, change the copy and set `PROMPT_VERSION`. Every
run stores the version it used, so results stay comparable. Then run the evaluation
([test plan §4](../testing/test-plan.md#4-entry-and-exit-criteria) lists what to check first).

### Change the API

The API is design-first:

1. Change `docs/architecture/openapi.yaml` (and a JSON Schema in `schemas/`, with an example
   in `examples/`, if a payload changes).
2. Implement it in `backend/`. `test_contract.py` validates every response the tests produce
   against the file, so a mismatch fails.
3. Regenerate the dashboard's types: `cd frontend && npm run api:types`.

### Change the database

1. Change `db/bughunter_db/models.py`.
2. `bughunter-db revision -m "what changed"` creates a migration from the models; review it.
3. `bughunter-db upgrade` applies it. `db/tests/test_migrations.py` checks that the migrated
   database matches the models exactly and that migrations go up and down.
4. Update [`data-model.md`](../architecture/data-model.md): `scripts/check_design.py` checks
   that its diagram and its data dictionary describe the same tables.

### Change the demo shop's bugs

`demo-site/planted_bugs.json` is the ground truth of the evaluation and is frozen: changing it
makes earlier results incomparable. Five bugs are holdout bugs, kept out of view while the
agent is improved (risk R-13): do not tune the agent for them.

## Where problems show up

- **Logs:** every worker line is JSON with the run id (`make logs`, or
  `docker compose logs worker`).
- **A run's own record:** steps with the agent's reasoning, errors and screenshots, in the
  dashboard or `GET /api/runs/{id}/steps`.
- **The agent alone:** `bughunter scan <url> --headed` shows the browser while it works.
