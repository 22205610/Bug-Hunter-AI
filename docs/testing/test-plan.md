# Test plan (T-3)

How Bug Hunter is tested: what each level covers, where it runs, when a change may be merged,
and which test proves each quality requirement (SRS §5, NFR-1 to NFR-20). It describes the
tests as they are on 2026-12-07 (commit `917fe80`); the numbers are from that commit's CI run.

## 1. Scope

**In scope:** the six parts of the system and their contracts.

| Part | What it is | Main risks tested |
|---|---|---|
| `agent` | The exploring agent: browser control, planner, detectors, guardrails | Wrong actions, leaving the target site, missed or false bugs, crashes |
| `backend` | FastAPI: accounts, projects, runs, results, reports, live events | Access control, sessions, CSRF, contract drift, outages |
| `worker` | Runs the agent for queued runs and stores the results | Lost steps, orphaned runs, two runs mixing data, secrets in logs |
| `db` | Shared models, migrations, encryption | Schema drift, constraint gaps, key rotation |
| `frontend` | Next.js dashboard | Broken flows, accessibility, keyboard use, CSP |
| `demo-site` | The shop with 20 switchable planted bugs (the evaluation target) | Bugs not reproducible, hints that give bugs away |

**Out of scope:** load beyond one laptop (the system is a single-user tool), browsers other
than Chromium (the agent drives Chromium; the dashboard targets current evergreen browsers),
and production TLS and reverse-proxy settings (security review, A02).

## 2. Test levels

| Level | What it proves | Tools | Where it runs |
|---|---|---|---|
| **Unit** | One function or component: models, parsing, classifiers, prompts, hooks, label maps | pytest, vitest + Testing Library | Every package's test job |
| **Integration** | Parts together against real dependencies: the API against PostgreSQL and Redis, the agent against the demo shop in Chromium, the worker end to end with a scripted LLM | pytest against real PostgreSQL, Redis and Chromium; Playwright | Python jobs in CI |
| **Contract** | The API and the agent keep to the design: every response matches `openapi.yaml`, every action and observation matches its JSON Schema, valid and invalid examples behave as documented | `test_contract.py`, schema example tests, `check_design.py` | Backend job, Docs & design job |
| **System / end-to-end** | The whole product in Docker Compose: a run started from the dashboard goes through API, queue, worker, Chromium and the demo shop; the user journeys of US-1..9 and US-23..27 | Compose smoke probes, Playwright E2E (`frontend/e2e`) | "Docker Compose smoke and end-to-end tests" job |
| **Non-functional** | Latency, fault tolerance, security, accessibility, agent quality | `measure_latency.py`, fault-injection tests, bandit / npm audit / pip-audit / gitleaks, axe-core, `bughunter evaluate` | CI jobs; the agent evaluation is run by hand (§6) |
| **Acceptance** | User stories' acceptance criteria and the usability target | E2E specs (automated); usability protocol (manual) | CI; manual session |

The LLM is never called in automated tests. The agent's tests use `ScriptedProvider` (a
scripted tour of the demo shop), and the compose job uses `scripts/fake_ollama.py`. Only the
evaluation (§6) calls a real model, and only against the demo shop.

## 3. Environments and test data

- **Local:** `make check` runs everything CI runs except Docker; `make up` plus
  `npm run e2e` runs the system tests on the compose stack.
- **CI (GitHub Actions, Ubuntu):** 10 jobs on every push and pull request.
- **Test data:** every test creates its own data and tears it down. Accounts, projects and
  runs come from factories or from the API (E2E accounts are `e2e-…@example.com`); passwords
  and keys are generated (`secrets.token_urlsafe`), never written in the repository
  (gitleaks checks). The demo shop's bugs are switched per test (`DEMO_BUGS`).
- **Targets:** the demo shop only. No test touches a third-party site.

## 4. Entry and exit criteria

**A change may be merged (exit criteria for a commit):**

1. All 10 CI jobs pass: lint (ruff, eslint), types (mypy, tsc), tests, security scans,
   docs consistency, compose smoke and E2E.
2. Coverage is at least **70%** in every Python package and in the frontend (the CI gate
   fails below it, NFR-13). Today it is 99–100% in every Python package and 99.5% (statements)
   in the frontend.
3. No high or critical finding from bandit, npm audit or pip-audit; gitleaks finds no secret.
4. A changed API, schema or prompt has its contract, examples and version updated (prompt
   versions are stored with each run).

**Entry criteria for the agent evaluation:** the commit has passed CI; both demo shops run
the same commit (check `lsof -iTCP:8080` and `:8081` for older processes); the LLM quota
allows a full evaluation that day (Gemini free tier: one per day).

**A failed test is handled** by reproducing it locally, fixing the cause, and adding a test
for it when the bug was not already covered. A test that fails only sometimes is fixed, not
retried away: for example the demo shop's no-hints test no longer reuses idle connections
(`917fe80`).

## 5. Test inventory (CI run of `917fe80`)

| Suite | Tests | Coverage | Notes |
|---|---:|---:|---|
| `db` | 121 | 99.5% | Migrations up and down, constraints, encryption and key rotation |
| `backend` | 452 | 100% | Every endpoint, contract validation of every response, faults, headers |
| `agent` | 527 | 99.4% | Real Chromium against the demo shop with scripted LLMs |
| `worker` | 64 | 99.8% | Runner, recovery, faults, logs, login redaction |
| `demo-site` | 190 | 99.8% | Every planted bug reproduces when on and is absent when off |
| `frontend` (unit) | 316 | 99.5% | Hooks, components, live events, CSP |
| `frontend` (E2E) | 9 | — | Journeys, keyboard, axe-core on 16 page states |
| `scripts` | 83 | — | Docs, design and compose checkers, latency tool, workflows |
| **Total** | **1,762** | | |

## 6. Requirements traceability (NFR-1 to NFR-20)

Status: ✅ met and tested · 🟡 partly met · ❌ not met · ⏳ not measured yet.

| NFR | Target (short) | How it is tested | Where | Status |
|---|---|---|---|---|
| 1 | 90% of 30-step runs ≤ 5 min | Measured in the agent evaluation (runs within 5 minutes) | `docs/evaluation/results.md` | ✅ 100% |
| 2 | API p95 < 300 ms during a run; events ≤ 2 s | `measure_latency.py` against the compose stack, every push | Compose job; `docs/evaluation/nfr-2-latency.md` | ✅ 10.5 ms / 14 ms |
| 3 | Stack + one run ≤ 4 GB RAM | `docker stats` during a run (procedure below) | — | ⏳ |
| 4 | One worker runs ≥ 2 runs at once | Two concurrent runs keep their data apart | `worker/tests/test_runner.py` | ✅ |
| 5 | Faults end in a final state, steps kept | Fault injection: invalid LLM JSON, LLM outage, navigation timeout, broken page, detector errors, browser that will not start, database outage | `agent/tests/test_loop.py`, `worker/tests/test_faults.py`, `backend/tests/test_faults.py` | ✅ |
| 6 | Orphaned runs failed within 60 s | Recovery at start-up and by the cron job; a database outage mid-run | `worker/tests/test_recovery.py`, `test_main.py`, `test_faults.py` | ✅ (45 s) |
| 7 | Recall SD reported, ≤ 15 pp | Evaluation over 10 runs | `docs/evaluation/results.md` | ✅ 9 pp |
| 8 | Argon2, Fernet, no secrets in git | Hash and encryption tests, key rotation; gitleaks in pre-commit and CI | `backend/tests/test_security.py`, `db/tests/test_crypto.py` | ✅ |
| 9 | httpOnly/SameSite, CSRF, CORS, login rate limit | A test for each control | `backend/tests/test_auth_api.py`, `test_headers.py` | ✅ |
| 10 | No high/critical findings; OWASP checklist | bandit, npm audit, pip-audit (packages and images) in CI; OWASP Top 10:2025 review | Security scans job; `docs/security/review.md` | ✅ |
| 11 | No navigation off-site, no payment forms, limits enforced | Guardrail layer 1 (actions) and layer 2 (browser requests, redirects, new tabs); step and time limits; blocked actions recorded, not run | `agent/tests/test_browser.py`, `test_loop.py`, `test_fill.py` | ✅ |
| 12 | New detector or provider without changing the loop | Tests plug in their own detector and LLM provider through the interfaces | `agent/tests/test_loop.py`, `test_detectors.py`, `llm/fake.py` | ✅ |
| 13 | ≥ 70% coverage, gate in CI | Coverage gate in every test job | CI | ✅ (§5) |
| 14 | JSON logs with `run_id` | Worker log lines parsed and checked for JSON and the run id | `worker/tests/test_logs.py`, `test_runner.py` | ✅ |
| 15 | 3 of 3 new users start a run in ≤ 3 min | Manual protocol with three people | `docs/testing/dashboard-e2e.md` | ⏳ |
| 16 | axe-core no serious violations; keyboard; labels | axe-core on 16 page states (gate fails on serious or critical); keyboard-only journey; focus visible | `frontend/e2e/a11y.spec.ts`, `keyboard.spec.ts` | ✅ (0 findings) |
| 17 | One command on macOS and Linux; WSL2 documented | `docker compose up` in CI (Linux) and on the development Mac | Compose job | 🟡 WSL2 not documented yet |
| 18 | Same configuration with Gemini and Ollama | Provider chain and both clients tested with mock servers; real runs with both (evaluations use Gemini, local E2E uses Ollama) | `agent/tests/test_providers.py`, `test_llm.py` | ✅ |
| 19 | Recall ≥ 70%, precision ≥ 70% | `bughunter evaluate`: 10 AI runs, 10 random, 2 clean-shop runs | `docs/evaluation/results.md` | 🟡 precision 100%; recall 63% (5 completed runs), to be repeated |
| 20 | Privacy notice, local mode, screenshot deletion | Notice and deletion in component and E2E tests; Ollama runs | `frontend` tests, `frontend/e2e/runs.spec.ts` | ✅ |

The functional requirements (FR-1 to FR-39) and user stories are traced to their tests in
the backlog and checked by `scripts/check_docs.py` in CI.

**NFR-3 procedure (to do):** start the stack (`make up`) and a 30-step run on the demo shop
with Ollama; every 5 s record `docker stats --no-stream --format '{{.Name}} {{.MemUsage}}'`
for all containers except Ollama; the requirement is met if the largest total stays at or
below 4 GB. Record the result in `docs/evaluation/`.

## 7. Agent quality evaluation

The agent's bug-finding is not a pass/fail test: it is measured (FR-33, NFR-19).
`bughunter evaluate` runs the agent and a random-click baseline 10 times each on the shop with
its 20 planted bugs, and 2 times each on the same shop with no bugs (false alarms). Every
report is matched to the ground truth (`demo-site/planted_bugs.json`). Five bugs are holdout
bugs, not looked at while the agent was built; their recall is reported separately because
it is the better guide to sites the agent has never seen (risk R-13). The method, the command
and every result so far are in [`docs/evaluation/results.md`](../evaluation/results.md).

## 8. Risks to testing

| Risk | Effect | Mitigation |
|---|---|---|
| The free Gemini tier limits requests per day (R-1) | An evaluation can stop part-way, as on 2026-12-07 | One evaluation per day, no check run the same day; failed runs are reported, not hidden |
| One person built the shop and the agent (R-13) | Recall may be too optimistic | Holdout bugs; an external practice site (not done yet) |
| Browser timing (R-7) | Flaky tests | Playwright auto-waiting; flaky tests are fixed at the cause |
| An old process answers on a test port | Results measure the wrong code | Port check before every evaluation (§4) |
| Hosted LLM output varies | Evaluation results vary between runs | 10 runs per configuration; standard deviation reported (NFR-7) |

## 9. Open items

1. NFR-3: measure memory use (§6 procedure).
2. NFR-15: the three-person usability test (protocol in `dashboard-e2e.md`).
3. NFR-17: document installation on Windows with WSL2 in the README.
4. NFR-19: repeat the full evaluation with a working quota; test on an external practice site.
