# 🐞 Bug Hunter — AI Exploratory Testing Agent

> Enter a URL. An AI agent opens a real browser, explores the site like a human QA tester, and
> reports the bugs it finds, with screenshots, reproduction steps and severity.

**Status:** the agent, API, worker and dashboard are complete and tested (1,700+ automated
tests, CI on every push). Open: the final agent evaluation run and a usability test with three
people. See the [roadmap](#roadmap) and [docs](docs/README.md).

**Guides:** [using the dashboard](docs/guides/user-guide.md) ·
[working on the code](docs/guides/developer-guide.md) · [the API](docs/guides/api.md)

## How it works

```
Observe (screenshot + interactive elements) → Think (LLM picks next action)
      → Act (Playwright executes) → Check (bug detectors) → repeat → Report
```

Detected bug classes: JavaScript console errors, HTTP 4xx/5xx and broken links, slow pages,
visual/layout problems (vision LLM), and input-validation and logic issues.

## Quick start

Requirements: Docker with Docker Compose v2: [OrbStack](https://orbstack.dev) or Docker
Desktop on macOS, Docker Engine on Linux, Docker Desktop with WSL2 on Windows
([below](#windows-with-wsl2)). The stack needs about 0.6 GB of RAM while a run is in progress
([NFR-3 measurement](docs/evaluation/nfr-3-memory.md)); a local Ollama model needs more.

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

### Windows with WSL2

Bug Hunter runs on Windows inside WSL2 (Windows Subsystem for Linux). CI tests it on Linux
only; these steps are the documented path, not a tested one.

1. Install WSL2 with Ubuntu: in an administrator PowerShell, `wsl --install -d Ubuntu`, then
   restart and create the Linux user it asks for.
2. Install [Docker Desktop](https://docs.docker.com/desktop/setup/install/windows-install/),
   and in *Settings → Resources → WSL integration* turn it on for Ubuntu. (Docker Engine
   installed inside Ubuntu also works.)
3. Open the Ubuntu terminal and clone **inside the Linux file system** (for example
   `~/bug-hunter`), not under `/mnt/c`. Files on the Windows drive are much slower in
   containers, and Windows Git may turn line endings into CRLF.
4. Run the Quick start commands above in that terminal. The dashboard, API and demo shop open
   in a Windows browser at the same `localhost` addresses.

Ollama: install the Windows version from ollama.com. Containers reach it at
`host.docker.internal:11434`, as on macOS (Docker Desktop provides that name; with Docker
Engine inside Ubuntu the compose file maps it to the host). For local development without
Docker, run the commands of [Local development](#local-development-without-docker) in the
Ubuntu terminal.

## Optional: local LLM with Ollama

Ollama is the fallback when Gemini is rate-limited, and gives a fully private mode
(`LLM_PROVIDER=ollama`) in which screenshots never leave your machine. Run it natively, not in
Docker (Docker on macOS has no GPU access):

```bash
brew install ollama && brew services start ollama   # or the installer from ollama.com
ollama pull gemma3:4b                               # ~3.3 GB, vision-capable
```

Containers reach it at `http://host.docker.internal:11434`. The agent asks Ollama for a
context of 8,192 tokens (`OLLAMA_NUM_CTX`); Ollama's own default of 4,096 is too small for a
page with many elements. See
[ADR 0002](docs/adr/0002-ollama-local-llm-fallback.md).

On a machine with 8 GB of RAM, turn off llama.cpp's prompt cache before long runs:

```bash
launchctl setenv LLAMA_ARG_CACHE_RAM 0 && brew services restart ollama
```

Recent Ollama versions keep about 200 MB per agent prompt in RAM by default. In a long run
the server grew to 11 GB, the machine swapped, and Ollama answered with HTTP 500. Every step
sends a new screenshot, so the cache saves almost nothing. `launchctl unsetenv` (or a
reboot) undoes the setting.

## Scan from the command line

After `make install` (see below), the agent runs without the rest of the system:

```bash
.venv/bin/bughunter scan http://localhost:8080 --steps 30 --minutes 5
.venv/bin/bughunter scan https://example.test --focus "the checkout flow" --report report.html
```

LLM settings come from the environment and `.env` (`LLM_PROVIDER`, `LLM_FALLBACK_PROVIDERS`,
`GEMINI_API_KEY`, `GEMINI_MODEL`, `OLLAMA_BASE_URL`, `OLLAMA_MODEL`, `OLLAMA_NUM_CTX`); `--provider` and
`--fallback` override them. Gemini without a key is skipped, so a fresh checkout uses Ollama.

Each run writes `report.html` (self-contained), `report.md`, `report.json` and one screenshot
per bug into `reports/<host>-<time>/` (or `--out DIR`). Ctrl-C stops after the current step
and still writes the reports. Exit codes, for use in CI: `0` no bug at or above `--fail-on`
(default `critical`), `1` such a bug was found, `2` bad arguments or settings, `3` the run
failed, `130` cancelled. Only scan sites you own or may test (see
[Responsible use](#responsible-use)).

## Measure the agent (evaluation)

`bughunter evaluate` runs configurations of the agent several times against the demo shop,
matches every report with the planted bugs in `demo-site/planted_bugs.json` and writes
`summary.html` (charts), `summary.md` and `results.json`, plus each run's full report, into
`reports/eval-<time>/` (or `--out DIR`). Configurations: `ai` (LLM chooses actions, detectors
and the logic judge), `ai-visual` (plus the visual judge), `ai-no-judges` and `random` (a
seeded random-click baseline with the same detectors). To reproduce the comparison, start a
buggy and a clean shop, then run from the repository root:

```bash
DEMO_BUGS=all  .venv/bin/uvicorn bughunter_demo.main:create_app --factory --port 8080 &
DEMO_BUGS=none .venv/bin/uvicorn bughunter_demo.main:create_app --factory --port 8081 &
.venv/bin/bughunter evaluate --config ai --config random --runs 10 --seed 1 \
    --clean-target http://localhost:8081 --clean-runs 2
```

**Latest results:** [docs/evaluation/results.md](docs/evaluation/results.md). On the demo shop, the
agent found 66% of planted bugs per run (76% of the holdout bugs) against 40% for
random clicking, and every bug it reported was real, in about 3 minutes per run with Gemini.

It reports recall (overall, per category, for the holdout bugs alone), precision, false
positives per run, false alarms on the clean shop, mean time, the share of runs within five
minutes and LLM calls per run. The random baseline repeats exactly for the same seed; LLM runs
vary, which the recall standard deviation shows (NFR-7). Results are rewritten after every run,
so Ctrl-C keeps what is done.

A run that fails before its first step (the browser or the LLM did not start) is retried twice.
If it still fails it is counted as failed and left out of the scores. A run that fails
part-way is scored on what it found until then. `bughunter evaluate --rescore DIR` rebuilds a
finished evaluation's summaries from its `results.json` with the current scoring rules, without
repeating any run.

## Local development (without Docker)

Requirements: Python 3.12+, Node.js 24.15+, and the Pango library for PDF reports
(macOS: `brew install pango`; Debian/Ubuntu: `apt install libpango-1.0-0 libpangoft2-1.0-0`).

```bash
make install     # venv, all Python packages (editable), npm deps, git hooks
make check       # lint + type-check + all tests with coverage gates (same as CI)
```

The database tests need PostgreSQL. Start it, and apply the migrations for local runs:

```bash
docker compose up -d postgres redis   # set POSTGRES_PORT=5433 in .env if 5432 is taken
DATABASE_URL=postgresql+asyncpg://bughunter:change-me@localhost:5432/bughunter .venv/bin/bughunter-db upgrade
```

Run the services individually:

```bash
cd backend && ../.venv/bin/uvicorn --factory bughunter_api.main:create_app --reload   # :8000
cd frontend && npm run dev                                          # :3000
.venv/bin/arq bughunter_worker.main.WorkerSettings                  # needs Redis
```

## Repository layout

```
backend/    FastAPI app (API routes, services)                  → package bughunter_api
db/         Database models, sessions, Alembic migrations       → package bughunter_db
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
Docker Compose job that boots the whole stack, runs a real test run through it, measures API
latency (NFR-2) and runs the dashboard's end-to-end, accessibility (axe-core) and keyboard
tests with Playwright. Security scans: **bandit**, **npm audit** and **pip-audit** (packages
and images). What each test proves: the [test plan](docs/testing/test-plan.md).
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
- [x] Phase 3: Demo site with planted bugs
- [x] Phase 4: Agent core
- [x] Phase 5: Backend API and worker
- [x] Phase 6: Frontend dashboard
- [x] Phase 7: QA of our own system ([test plan](docs/testing/test-plan.md), [security review](docs/security/review.md))
- [x] Phase 8: AI evaluation: recall 48% → 66% (target 70% not reached), precision 100%; external site tested, 3 faults found and fixed ([results](docs/evaluation/results.md))
- [ ] Phase 9: Stretch goals (optional; not planned)
- [ ] Phase 10: Documentation and delivery: guides, demo script and Q&A brief done; backup video to record

## License

[MIT](LICENSE)
