# 🐞 Bug Hunter — AI Exploratory Testing Agent

> Enter a URL. An AI agent opens a real browser, explores the site like a human QA tester, and
> reports the bugs it finds, with screenshots, reproduction steps and severity.

**Status:** Phases 0–2 ✅ · Phase 3 (demo shop with 20 planted bugs) in review. See the [roadmap](#roadmap) and [docs](docs/README.md).

## How it works

```
Observe (screenshot + interactive elements) → Think (LLM picks next action)
      → Act (Playwright executes) → Check (bug detectors) → repeat → Report
```

Detected bug classes: JavaScript console errors, HTTP 4xx/5xx and broken links, slow pages,
visual/layout problems (vision LLM), and input-validation and logic issues.

## Quick start

Requirements: Docker with Docker Compose v2 ([OrbStack](https://orbstack.dev) or Docker Desktop on macOS).

```bash
git clone <repo-url> bug-hunter && cd bug-hunter
cp .env.example .env      # optional; development defaults work without it
docker compose up --build
```

| Service  | URL                                  |
|----------|--------------------------------------|
| Frontend | http://localhost:3000                |
| API      | http://localhost:8000/api/health     |
| API docs | http://localhost:8000/docs           |
| Demo shop (buggy test target) | http://localhost:8080 ([planted bugs](demo-site/README.md)) |

## Optional: local LLM with Ollama

Ollama is the fallback when Gemini is rate-limited, and gives a fully private mode
(`LLM_PROVIDER=ollama`) in which screenshots never leave your machine. Run it natively, not in
Docker (Docker on macOS has no GPU access):

```bash
brew install ollama && brew services start ollama   # or the installer from ollama.com
ollama pull gemma3:4b                               # ~3.3 GB, vision-capable
```

Containers reach it at `http://host.docker.internal:11434`. See
[ADR 0002](docs/adr/0002-ollama-local-llm-fallback.md).

## Local development (without Docker)

Requirements: Python 3.12+, Node.js 24.15+.

```bash
make install     # venv, all Python packages (editable), npm deps, git hooks
make check       # lint + type-check + all tests with coverage gates (same as CI)
```

Run the services individually:

```bash
cd backend && ../.venv/bin/uvicorn bughunter_api.main:app --reload   # :8000
cd frontend && npm run dev                                          # :3000
.venv/bin/arq bughunter_worker.main.WorkerSettings                  # needs Redis
```

## Repository layout

```
backend/    FastAPI app (API routes, DB models, services)       → package bughunter_api
agent/      AI agent loop, bug detectors, LLM providers         → package bughunter_agent
worker/     ARQ background job runner                           → package bughunter_worker
frontend/   Next.js dashboard (App Router, TypeScript, Tailwind)
cli/        Command-line tool (stretch goal)
demo-site/  Demo shop with 20 switchable planted bugs (test target) → package bughunter_demo
docs/       SRS, architecture, test plan, evaluation report, guides
scripts/    Dev utilities
```

## Tech stack

FastAPI · Pydantic v2 · Playwright · Google Gemini (pluggable LLM providers) · Redis + ARQ ·
WebSockets · PostgreSQL + SQLAlchemy 2.0 + Alembic · Next.js + Tailwind · Docker Compose ·
GitHub Actions · pytest · Vitest

## Quality gates

Every push and PR runs, per package: **ruff** (lint and format), **mypy --strict**, **pytest** with
≥ 70% coverage, **eslint**, **tsc**, **Vitest** with ≥ 70% coverage, a production build, and a
Docker Compose smoke test that boots the whole stack and probes it.
Pre-commit hooks (also enforced in CI) run ruff, actionlint, **gitleaks** secret scanning,
private-key detection and file hygiene checks. **Dependabot** opens weekly grouped update PRs.

Key design decisions are recorded in [docs/adr](docs/adr/README.md).

## Responsible use

Only scan sites you own or have written permission to test. Runs are limited by max steps and
max duration, stay on the target domain, and never submit payments. Free-tier LLM providers
may use submitted data (screenshots and page content) to improve their models.

## Roadmap

- [x] Phase 0: Project setup
- [x] Phase 1: Requirements (SRS, user stories, backlog, risks)
- [x] Phase 2: Architecture and design
- [ ] Phase 3: Demo site with planted bugs
- [ ] Phase 4: Agent core
- [ ] Phase 5: Backend API and worker
- [ ] Phase 6: Frontend dashboard
- [ ] Phase 7: QA of our own system
- [ ] Phase 8: AI evaluation
- [ ] Phase 9: Stretch goals
- [ ] Phase 10: Documentation and delivery

## License

[MIT](LICENSE)
