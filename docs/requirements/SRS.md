# Software Requirements Specification: Bug Hunter

| | |
|---|---|
| **Document** | SRS, structured after ISO/IEC/IEEE 29148:2018 (successor of IEEE 830) |
| **Version** | 1.0 (Phase 1 baseline) |
| **Date** | 2026-12-05 |
| **Status** | Draft, awaiting approval |
| **Course** | AI in Software Quality |

## 1. Introduction

### 1.1 Purpose
This document specifies the requirements for **Bug Hunter**, a web application in which an AI
agent tests websites automatically. It is the baseline for design (Phase 2), implementation
(Phases 3–6), verification (Phase 7) and evaluation (Phase 8). Its readers are the developer,
the course instructor (evaluator), and the presenters who explain the system in class.

### 1.2 Scope
The user enters a website URL. Bug Hunter opens a real Chromium browser and explores the site the
way a human exploratory tester would: clicking, navigating, and filling forms with edge-case
inputs. It detects bugs and produces a report with screenshots, reproduction steps and severity.

Core loop: **Observe** (screenshot + interactive elements) → **Think** (LLM chooses the next
action) → **Act** (Playwright executes it) → **Check** (bug detectors) → repeat → **Report**.

**In scope:** web applications reachable over HTTP(S); desktop Chromium; English UI; one user
account per person; local or self-hosted deployment via Docker Compose.

**Out of scope:** native mobile apps, mobile viewports (first release), load and security
penetration testing, multi-tenant SaaS hosting, testing sites without the user's permission.

**Benefit:** finds common defects (crashes, broken links, missing validation, layout breakage)
without hand-written test scripts. It complements, but does not replace, scripted test suites.

### 1.3 Definitions and abbreviations

| Term | Meaning |
|---|---|
| Agent | The AI component that runs the observe/think/act/check loop |
| Run (test run) | One execution of the agent against a project's target URL |
| Step | One loop iteration: observation, LLM decision, executed action, checks |
| Detector | Pluggable component that inspects a step's evidence and reports bugs |
| Planted bug | A deliberate, documented defect in the demo site, used as ground truth |
| Recall | Planted bugs found ÷ total planted bugs |
| Precision | Real bugs reported ÷ all bugs reported |
| LLM provider | An adapter to a large language model service (Gemini, Ollama, …) |
| Target domain | The origin (scheme + host + port) of the project's base URL |
| MoSCoW | Must / Should / Could / Won't (this release) prioritisation |

### 1.4 References
- ISO/IEC/IEEE 29148:2018, *Requirements engineering*.
- ISO/IEC 25010:2023, *Product quality model*.
- WCAG 2.1, *Web Content Accessibility Guidelines*, level AA.
- OWASP Top 10 (2021) and the OWASP ASVS.
- Project decision records: [docs/adr](../adr/README.md).

### 1.5 Document overview
Section 2 describes the product in context. Section 3 lists the functional requirements (FR) and
non-functional requirements (NFR). Section 4 lists constraints, assumptions and dependencies.
User stories with acceptance criteria are in [user-stories.md](user-stories.md).

## 2. Overall description

### 2.1 Product perspective
Bug Hunter is a new, self-contained system made of a Next.js dashboard, a FastAPI backend, a
background worker that runs the agent, PostgreSQL, Redis, and external LLM providers.

```mermaid
flowchart LR
    U[User] -->|browser| FE[Dashboard<br/>Next.js]
    FE -->|REST + WebSocket| API[Backend API<br/>FastAPI]
    API --> DB[(PostgreSQL)]
    API -->|jobs / progress| R[(Redis)]
    R --> W[Worker<br/>agent + Playwright]
    W -->|Chromium| T[Target website]
    W -->|prompts + screenshots| L[LLM providers<br/>Gemini / Ollama]
    W --> DB
```

### 2.2 Stakeholders and user classes

| Stakeholder | Role / interest | Key concerns |
|---|---|---|
| Developer (project owner) | Designs, builds, tests and documents the whole system | Feasible scope for one person, quality grade |
| Presenters (3 classmates) | Present and demo the system in class | Reliable demo, clear explanations, Q&A material |
| Course instructor | Evaluates the project | Engineering process, quality evidence, AI evaluation |
| End user: developer / QA tester | Runs scans on sites they own | Useful bugs, few false positives, quick setup |
| Target website owner | Owns the site being tested | Only authorised testing, no damage, no data abuse |
| LLM provider | External service (Gemini free tier, local Ollama) | Rate limits and terms of use |

### 2.3 Product functions (summary)
1. Account management and per-user data isolation.
2. Projects: a target URL, optional encrypted test credentials, and a recorded testing consent.
3. Configurable test runs, executed in the background, cancellable.
4. An AI agent that explores the site with strict guardrails.
5. Bug detection in five categories, with deduplication and severity.
6. A live run view, a results view with triage, run history and comparison, report export.
7. A demo site with planted bugs, and an evaluation harness that measures the agent's quality.

### 2.4 Operating environment
- Server side: Docker Compose on macOS (Apple silicon / Intel), Linux, or Windows (WSL2), on a
  laptop with 8 GB of RAM or more.
- Client side: a current desktop version of Chrome, Firefox or Edge.
- Optional: Ollama running natively on the host for local LLM inference.

### 2.5 Design and implementation constraints
See section 4.1. The tech stack is fixed (FastAPI, Playwright, Next.js, PostgreSQL, Redis + ARQ,
Docker) and the project must cost $0.

### 2.6 User documentation
README (quick start), user guide, developer guide, auto-generated API docs (OpenAPI), and a
presenter's demo script with a Q&A brief.

## 3. Specific requirements

Priority uses MoSCoW: **M**ust, **S**hould, **C**ould, **W**on't (this release).

### 3.1 Functional requirements

#### 3.1.1 Accounts and access

| ID | Requirement | Description | Priority |
|---|---|---|---|
| FR-1 | User registration | The system shall let a visitor register with an email address and a password of at least 10 characters; emails are unique. | M |
| FR-2 | Login and logout | The system shall authenticate users and maintain the session in an httpOnly cookie (ADR 0003); logout invalidates the session. | M |
| FR-3 | Data isolation | The system shall restrict every project, run, bug and report to its owner; requests for another user's resources return 404. | M |

#### 3.1.2 Projects

| ID | Requirement | Description | Priority |
|---|---|---|---|
| FR-4 | Manage projects | The user shall be able to create, view, edit and delete projects with a name, a base URL (http/https) and an optional description. | M |
| FR-5 | Test credentials | The user shall be able to store optional login credentials for the target site; they are encrypted at rest and never returned in full by the API. | S |
| FR-6 | Testing consent | Before the first run of a project, the user shall confirm that they own the site or have permission to test it; the system records who confirmed and when, and refuses runs without consent. | M |

#### 3.1.3 Test runs

| ID | Requirement | Description | Priority |
|---|---|---|---|
| FR-7 | Run configuration | The user shall be able to set max steps (1–100, default 30), max duration (1–15 min, default 5), LLM provider, enabled detectors, and optional focus instructions (for example "test the checkout form"). | M |
| FR-8 | Start run | Starting a run shall queue it for the background worker and immediately return a run ID; the UI never blocks while the run executes. | M |
| FR-9 | Cancel run | The user shall be able to cancel a queued or running run; the agent stops within 10 s and partial results are kept. | M |
| FR-10 | Run lifecycle | Each run shall have exactly one state: queued, running, completed, failed, cancelled or timed_out, with start and end timestamps. | M |

#### 3.1.4 AI agent

| ID | Requirement | Description | Priority |
|---|---|---|---|
| FR-11 | Observe | At every step the agent shall capture a screenshot, the URL, the page title, and a list of visible interactive elements, each with a stable ID, role, label and type. | M |
| FR-12 | Think | The agent shall send the observation, recent history and goal to the LLM and receive one action in a strict JSON schema: click, type, select, navigate, back, scroll or finish. | M |
| FR-13 | Invalid LLM output | The agent shall validate every LLM response against the schema; if it is invalid it re-prompts with the validation error (at most 2 times), then performs a safe fallback action. Invalid output never ends a run. | M |
| FR-14 | Act and record | The agent shall execute the action with Playwright and record the step: action, target element, input value, outcome, duration and screenshot. | M |
| FR-15 | Edge-case inputs | When filling forms the agent shall use boundary and invalid inputs: empty, very long (≥ 5,000 chars), negative and zero numbers, special and Unicode characters, and script- or SQL-like strings. | M |
| FR-16 | Guardrails | The agent shall stay within the target domain, respect max steps and max duration, never submit payment forms (for example forms with card-number fields), and skip actions on a configurable deny-list (for example "delete account"). | M |
| FR-17 | LLM resilience | On HTTP 429/5xx or a timeout the agent shall retry with exponential backoff and jitter, then switch to the next configured fallback provider (ADR 0002); if all providers fail, the run ends as failed with its partial results kept. | M |
| FR-18 | Pluggable providers | LLM providers shall be selectable by configuration behind one interface; Gemini and Ollama are provided, and adding another (OpenAI, Claude) requires no change to the agent loop. | M |

#### 3.1.5 Bug detection

| ID | Requirement | Description | Priority |
|---|---|---|---|
| FR-19 | Console errors | The system shall report JavaScript console errors and uncaught exceptions, with the message and source location. | M |
| FR-20 | HTTP errors and broken links | The system shall report 4xx/5xx responses and failed requests for documents, XHR and fetch calls, and same-domain links that return 4xx/5xx. | M |
| FR-21 | Slow pages | The system shall report page loads slower than a threshold (default 3 s) and navigation timeouts (default 15 s). | M |
| FR-22 | Visual problems | When enabled, a vision-capable LLM shall judge screenshots for layout problems (overlapping or cut-off elements, broken images, unreadable text) and report them with a confidence value. | S |
| FR-23 | Input-validation and logic problems | The system shall report forms that accept clearly invalid input (for example a negative age) and errors caused by inputs (a 5xx response or JS error after a submission). | M |
| FR-24 | Bug record | Each bug shall have a title, category, severity, description, URL, screenshot, reproduction steps derived from the action history, evidence (console text or HTTP status), the detector that found it, and a confidence value. | M |
| FR-25 | Deduplication | Within a run, bugs with the same category, normalised URL and signature shall be merged into one bug with an occurrence count. | M |
| FR-26 | Severity | Severity (critical, high, medium, low) shall come from deterministic rules for technical bugs; for visual and logic bugs the LLM proposes a severity that the rules then bound. | M |

#### 3.1.6 Live view, results and reports

| ID | Requirement | Description | Priority |
|---|---|---|---|
| FR-27 | Live run view | While a run executes, the dashboard shall show the current screenshot, an action log and the bugs found so far, streamed over WebSocket. | M |
| FR-28 | Results view | The user shall see a run's bugs grouped and filterable by severity and category, with a detail view showing the screenshot, reproduction steps and evidence. | M |
| FR-29 | Bug triage | The user shall be able to mark a bug as confirmed or false positive; the marks are stored and used in precision statistics. | S |
| FR-30 | Run history and comparison | The user shall see a project's run history and compare two runs, showing new, fixed and persisting bugs. | S |
| FR-31 | Report export | The user shall be able to export a run report as a self-contained HTML file and as PDF. | S |

#### 3.1.7 Demo site and evaluation

| ID | Requirement | Description | Priority |
|---|---|---|---|
| FR-32 | Demo site | The project shall include a deliberately buggy demo website with at least 15 planted bugs covering all five detection categories, documented in a machine-readable `planted_bugs.json`. | M |
| FR-33 | Evaluation harness | A script shall run the agent N times against the demo site and compute recall, precision, false-positive rate, mean time, mean LLM calls per run and per-category results, comparing at least two configurations. | M |

#### 3.1.8 Operation

| ID | Requirement | Description | Priority |
|---|---|---|---|
| FR-34 | One-command startup | The whole system shall start with `docker compose up`, without manual configuration. | M |
| FR-35 | Health endpoints | Every service shall expose a health check used by Docker and CI. | M |

#### 3.1.9 Stretch goals

| ID | Requirement | Description | Priority |
|---|---|---|---|
| FR-36 | CLI | A command-line tool shall run a scan and write a report: `bughunter scan <url> --steps 50 --report report.html`. | C |
| FR-37 | CI integration | A GitHub Action shall run a scan on pull requests and post a summary. | C |
| FR-38 | Session recording | The system shall record a video or GIF of the steps that led to each bug. | C |
| FR-39 | Mobile viewport runs | The user shall be able to run scans with a mobile viewport and user agent. | W |

### 3.2 Non-functional requirements (ISO/IEC 25010:2023)

ISO/IEC 25010:2023 renamed *usability* to **interaction capability** and *portability* to
**flexibility**, and added **safety**. The former names are given in brackets.

| ID | Characteristic | Sub-characteristic | Requirement | Fit criterion (how it is verified) | Priority |
|---|---|---|---|---|---|
| NFR-1 | Performance efficiency | Time behaviour | A 30-step run finishes quickly. | 90% of 30-step runs on the demo site finish in ≤ 5 min (Phase 8 measurements). | M |
| NFR-2 | Performance efficiency | Time behaviour | The UI stays responsive during runs. | Non-run API endpoints p95 < 300 ms with a run in progress; live events reach the UI in ≤ 2 s. | M |
| NFR-3 | Performance efficiency | Resource utilisation | The system runs on a student laptop. | The full stack plus one run uses ≤ 4 GB RAM (excluding Ollama), measured with `docker stats`. | S |
| NFR-4 | Performance efficiency | Capacity | Several runs can execute at once. | One worker executes ≥ 2 concurrent runs without failures (integration test). | S |
| NFR-5 | Reliability | Fault tolerance | Failures inside a run never crash the worker. | Fault-injection tests (invalid LLM JSON, LLM outage, page crash, navigation timeout) all end in a terminal state with steps kept. | M |
| NFR-6 | Reliability | Recoverability | Interrupted runs are cleaned up. | After a worker restart, orphaned runs are marked failed within 60 s; completed steps are not lost. | S |
| NFR-7 | Reliability | Faultlessness (maturity) | Results are repeatable enough to evaluate. | Across 10 runs with the same configuration, the recall standard deviation is reported, with a target ≤ 15 percentage points. | S |
| NFR-8 | Security | Confidentiality | Secrets and credentials are protected. | Passwords hashed with Argon2 or bcrypt; target credentials encrypted (AES-based Fernet) with a key from the environment; gitleaks finds no secrets. | M |
| NFR-9 | Security | Authenticity | Sessions resist common web attacks. | httpOnly + SameSite cookies, CSRF token on state-changing requests, CORS allow-list, login rate limiting (tests for each). | M |
| NFR-10 | Security | Integrity | Code has no known high-severity vulnerabilities. | bandit and `npm audit` report no high or critical issues in CI; OWASP Top 10 checklist completed. | M |
| NFR-11 | Safety | Operational constraint | The agent cannot harm targets or wander off. | Guardrail tests: 0 navigations outside the target domain, 0 payment-form submissions, max steps and max duration always enforced. | M |
| NFR-12 | Maintainability | Modularity | Detectors and LLM providers are plug-ins. | Adding a detector or provider needs no change to the agent loop (shown by adding one in a test). | M |
| NFR-13 | Maintainability | Testability | The code is covered by automated tests. | Coverage ≥ 70% per Python package and for the frontend; the CI gate fails below that. | M |
| NFR-14 | Maintainability | Analysability | Problems can be diagnosed from logs. | Structured JSON logs carry a `run_id` on every agent and worker line. | S |
| NFR-15 | Interaction capability (usability) | Learnability | New users get started quickly. | 3 of 3 first-time test users start a run in ≤ 3 min without reading documentation. | S |
| NFR-16 | Interaction capability (usability) | Inclusivity / accessibility | The dashboard meets basic accessibility. | WCAG 2.1 AA basics: axe-core reports no serious violations; full keyboard navigation; labelled form fields. | S |
| NFR-17 | Flexibility (portability) | Installability | The system is easy to install. | A fresh clone runs with one command on macOS and Linux (CI); Windows WSL2 documented. | M |
| NFR-18 | Compatibility | Interoperability | LLM providers are interchangeable. | The same run configuration works with Gemini and Ollama (integration test with a mock provider plus a manual check). | M |
| NFR-19 | Functional suitability | Functional correctness | The agent finds most planted bugs. | Recall ≥ 50% at the end of Phase 4; final target recall ≥ 70% and precision ≥ 70% on the demo site (Phase 8). | M |
| NFR-20 | Security | Confidentiality (privacy) | Users control what leaves their machine. | The UI states that free-tier providers may use submitted data; local-only mode (Ollama) is available; screenshots can be deleted per run. | M |

### 3.3 External interfaces
- **User interface:** responsive web dashboard (desktop first), English.
- **Software interfaces:** LLM provider HTTP APIs (Gemini REST, Ollama `/api/generate` and
  `/api/chat`); the Playwright Chromium DevTools protocol; PostgreSQL; Redis.
- **Communication:** REST/JSON and WebSocket over HTTP(S). The API is described with OpenAPI 3.

## 4. Constraints, assumptions and dependencies

### 4.1 Constraints
| ID | Constraint |
|---|---|
| C-1 | **Cost:** $0. Only free and open-source tools and free LLM tiers or local models. |
| C-2 | **Tech stack** fixed as in the README; changes need an ADR. |
| C-3 | **Team:** one developer builds the system; three classmates present it. Scope is sized for one person. |
| C-4 | **Ethics:** only targets the user owns or may test; a consent record is required (FR-6). |
| C-5 | **Schedule:** 6 two-week sprints, 2026-12-07 to 2027-02-26 (assumed; see A-5). |
| C-6 | **Hardware:** must work on an 8 GB RAM Apple-silicon laptop. |

### 4.2 Assumptions
| ID | Assumption |
|---|---|
| A-1 | The Gemini free tier stays available with a vision-capable model during the project. |
| A-2 | Target sites used in evaluation are reachable without CAPTCHA or bot protection. |
| A-3 | Users run Bug Hunter locally or self-hosted; there is no public multi-tenant deployment. |
| A-4 | Bugs that need multi-user interaction or long workflows (> 100 steps) are out of reach. |
| A-5 | The course deadline is around the end of February 2027. If it differs, the sprint plan is re-baselined. |

### 4.3 Dependencies
Google Gemini API, Ollama with the `gemma3:4b` model, Playwright with Chromium, Docker,
GitHub Actions, and the npm and PyPI package registries.

## 5. Traceability
Each FR is covered by one or more user stories ([user-stories.md](user-stories.md)), and each
story is scheduled in the [backlog](../planning/backlog.md). `scripts/check_docs.py` verifies
these links automatically in CI. Test cases (Phase 7) will reference FR and NFR IDs.
