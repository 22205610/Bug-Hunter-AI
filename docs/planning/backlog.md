# Product Backlog and Sprint Plan

**Team:** one developer (does all roles: product owner, Scrum master, development and testing),
plus three presenters who present the finished system. **Cadence:** 2-week sprints.
**Horizon:** 2026-12-07 → 2027-02-26 (assumption A-5 in the SRS; re-plan if the deadline differs).

## Prioritisation (MoSCoW)
- **Must:** the product fails without it; every Must item is scheduled.
- **Should:** important; scheduled where capacity allows; first to drop if a sprint slips.
- **Could:** stretch goals (Phase 9); only done if buffer remains.
- **Won't (this release):** FR-39, mobile viewport runs.

## Capacity
Velocity is an **assumption of 30 points per sprint** for one developer pairing with an AI
assistant, reduced to 20 in the holiday sprint. Recalibrate after Sprint 1 using the actual
points completed. 1 point ≈ half a day of focused work.

| Sprint | Start | End | Capacity | Goal | Phase(s) |
|---|---|---|---|---|---|
| S1 | 2026-12-07 | 2026-12-18 | 30 | Requirements and design approved; demo site with planted bugs; agent can observe pages | 1, 2, 3, 4 (start) |
| S2 | 2026-12-21 | 2027-01-01 | 20 | Agent loop runs end-to-end from a script: think → act → record (holiday capacity) | 4 |
| S3 | 2027-01-04 | 2027-01-15 | 30 | All detectors, guardrails and LLM fallback; **recall ≥ 50% from the CLI script** | 4 |
| S4 | 2027-01-18 | 2027-01-29 | 30 | Accounts, projects and runs through the API and worker, with basic UI | 5, 6 (start) |
| S5 | 2027-02-01 | 2027-02-12 | 30 | Live run view, results, triage, history and report export | 6 |
| S6 | 2027-02-15 | 2027-02-26 | 30 | QA of our own system, AI evaluation, documentation, presentation prep | 7, 8, 10 |

## Backlog

Types: **Story** (US-*, see [user stories](../requirements/user-stories.md)) or **Task**
(T-*, technical and process work that is not a user-visible story).

| ID | Item | Type | Priority | Points | Sprint | Status | Covers |
|---|---|---|---|---|---|---|---|
| T-0 | Project setup: monorepo, Docker Compose, CI, pre-commit | Task | Must | 5 | S0 | Done | FR-34, FR-35, NFR-17 |
| US-30 | Start everything with one command | Story | Must | 3 | S0 | Done | FR-34, FR-35, NFR-17 |
| T-1 | Phase 1: SRS, user stories, backlog, risk register | Task | Must | 5 | S1 | Done | — |
| T-2 | Phase 2: C4 diagrams, ERD, OpenAPI, agent design, sequence diagram | Task | Must | 5 | S1 | Done | NFR-12 |
| US-28 | A buggy demo site | Story | Must | 8 | S1 | Done | FR-32 |
| US-10 | Observe the page like a tester | Story | Must | 5 | S1 | Done | FR-11 |
| US-17 | Detect JavaScript errors | Story | Must | 2 | S1 | Done | FR-19 |
| US-19 | Detect slow pages | Story | Must | 2 | S1 | Done | FR-21 |
| US-11 | Decide the next action with an LLM | Story | Must | 8 | S2 | Done | FR-12, FR-18, NFR-12 |
| US-12 | Recover from invalid LLM output | Story | Must | 3 | S2 | Done | FR-13, NFR-5 |
| US-13 | Execute and record each step | Story | Must | 5 | S2 | Done | FR-14 |
| US-18 | Detect HTTP errors and broken links | Story | Must | 3 | S2 | Done | FR-20 |
| US-14 | Test forms with edge-case inputs | Story | Must | 5 | S3 | Done | FR-15 |
| US-15 | Keep the agent safe | Story | Must | 5 | S3 | Done | FR-16, NFR-11 |
| US-16 | Survive LLM rate limits | Story | Must | 5 | S3 | Done | FR-17, FR-18, NFR-5 |
| US-21 | Detect input-validation and logic problems | Story | Must | 5 | S3 | Done | FR-23 |
| US-22 | Get clear, deduplicated bug reports | Story | Must | 5 | S3 | Done | FR-24, FR-25, FR-26 |
| US-20 | Detect visual and layout problems | Story | Should | 5 | S3 | Done | FR-22, NFR-18 |
| US-1 | Register an account | Story | Must | 2 | S4 | In progress (API and dashboard done; E2E test to do) | FR-1, NFR-8 |
| US-2 | Log in and out securely | Story | Must | 3 | S4 | In progress (API and dashboard done; E2E test to do) | FR-2, NFR-9 |
| US-3 | Keep my data isolated | Story | Must | 2 | S4 | In progress (API and dashboard done; E2E test to do) | FR-3 |
| US-4 | Manage projects | Story | Must | 3 | S4 | In progress (API and dashboard done; E2E test to do) | FR-4 |
| US-5 | Store test credentials safely | Story | Should | 3 | S4 | In progress (API, agent login and dashboard done; E2E test to do) | FR-5, NFR-8 |
| US-6 | Confirm permission to test | Story | Must | 2 | S4 | In progress (API and dashboard done; E2E test to do) | FR-6, NFR-11 |
| US-7 | Configure a run | Story | Must | 3 | S4 | In progress (API and dashboard done; E2E test to do) | FR-7, NFR-18, NFR-20 |
| US-8 | Start a run in the background | Story | Must | 5 | S4 | In progress (API, worker and dashboard done; E2E test to do) | FR-8, FR-10, NFR-2 |
| US-9 | Cancel a run | Story | Must | 3 | S4 | In progress (API, worker and dashboard done; E2E test to do) | FR-9, FR-10 |
| T-6 | Structured JSON logging with run_id; orphaned-run recovery | Task | Should | 3 | S4 | Done | NFR-6, NFR-14 |
| US-23 | Watch a run live | Story | Must | 8 | S5 | API and dashboard done; E2E test to do | FR-27, NFR-2 |
| US-24 | Browse results | Story | Must | 5 | S5 | API and dashboard done; E2E test to do | FR-28 |
| US-25 | Triage bugs | Story | Should | 2 | S5 | API and dashboard done; E2E test to do | FR-29 |
| US-26 | Compare runs over time | Story | Should | 5 | S5 | API and dashboard done; E2E test to do | FR-30 |
| US-27 | Export a report | Story | Should | 5 | S5 | API and dashboard done; E2E test to do | FR-31 |
| T-5 | Accessibility pass (axe-core) and a 3-person usability test | Task | Should | 3 | S5 | To do | NFR-15, NFR-16 |
| T-3 | Phase 7: test plan, E2E tests, bandit / npm audit, OWASP checklist | Task | Must | 8 | S6 | In progress (scans and OWASP checklist done) | NFR-8, NFR-9, NFR-10, NFR-13 |
| US-29 | Measure the agent's quality | Story | Must | 8 | S6 | Done | FR-33, NFR-1, NFR-7, NFR-19 |
| T-4 | Phase 10: README, user and developer guides, API docs | Task | Must | 5 | S6 | To do | NFR-17 |
| US-31 | Present with confidence (demo script, backup video, Q&A brief) | Story | Must | 3 | S6 | To do | NFR-15 |
| US-32 | Scan from the command line | Story | Could | 3 | — | Done | FR-36 |
| US-33 | Scan on every pull request | Story | Could | 3 | — | To do | FR-37 |
| US-34 | Watch a recording of each bug | Story | Could | 5 | — | To do | FR-38 |

## Sprint load

| Sprint | Planned | Capacity | Buffer |
|---|---|---|---|
| S1 | 27 | 30 | 3 |
| S2 | 19 | 20 | 1 |
| S3 | 30 | 30 | 0 |
| S4 | 29 | 30 | 1 |
| S5 | 28 | 30 | 2 |
| S6 | 24 | 30 | 6 |

S3 has no buffer. If it slips, **US-20 (visual, Should)** moves to S6, and the S6 buffer
absorbs it. Could items are only pulled in if a sprint finishes early.

## Definition of Ready
A story is ready when it has acceptance criteria, links to its requirements, an estimate, and no
blocking dependency.

## Definition of Done
Code works and is reviewed; tests are written and passing; CI is green with coverage ≥ 70%;
documentation is updated; there are no secrets in code and no known critical bugs.

## Ceremonies (solo-adapted)
- **Sprint planning:** pick items up to capacity; set the sprint goal (30 min).
- **Daily check-in:** a short written log in the PR or commit messages instead of a stand-up.
- **Sprint review:** demo to the presenters at the end of each sprint, so they learn the
  system incrementally and the presentation is never a surprise.
- **Retrospective:** 3 bullets (keep / change / try) appended to `docs/planning/retros.md`.
