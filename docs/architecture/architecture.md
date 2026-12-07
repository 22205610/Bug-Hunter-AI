# Architecture: Bug Hunter

| | |
|---|---|
| **Version** | 1.0 (Phase 2 baseline) · 2026-12-05 |
| **Notation** | C4 model (context → containers → components), drawn in Mermaid |
| **Related** | [SRS](../requirements/SRS.md) · [Data model](data-model.md) · [Agent design](agent-design.md) · [OpenAPI](openapi.yaml) · [ADRs](../adr/README.md) |

## 1. Quality goals that drive the design

| Priority | Goal | Main requirements | Design response |
|---|---|---|---|
| 1 | **Safety and reliability of runs.** A run never harms the target and never crashes the system. | NFR-5, NFR-11, FR-16 | Guardrails in two layers; every step wrapped in error handling; runs isolated in the worker process |
| 2 | **Changeable AI parts.** Swap LLMs, add detectors, tune prompts without touching the loop. | NFR-12, NFR-18, FR-18 | Agent is a pure library with `LLMProvider` and `Detector` interfaces (ADR 0007) |
| 3 | **Responsive UI during long runs.** | NFR-2, FR-8, FR-27 | Runs execute in a background worker; progress is pushed over WebSocket (ADR 0006) |
| 4 | **Measurable quality.** The agent can be evaluated without the web app. | FR-33, NFR-19 | The same agent library runs from a CLI script and from the evaluation harness |

## 2. System context (C4 level 1)

```mermaid
flowchart TB
    dev(["👤 Developer / QA tester<br/><i>Runs scans on sites they own</i>"])
    pres(["👤 Presenter<br/><i>Demos the system in class</i>"])
    bh["<b>Bug Hunter</b><br/>AI exploratory-testing system"]
    target["Target website<br/><i>Site under test, owned by the user</i>"]
    gemini["Google Gemini API<br/><i>Cloud LLM, free tier</i>"]
    ollama["Ollama<br/><i>Local LLM on the host</i>"]

    dev -->|"configures runs, reads reports"| bh
    pres -->|"starts demo runs"| bh
    bh -->|"browses with Chromium"| target
    bh -->|"prompts + screenshots (HTTPS)"| gemini
    bh -->|"prompts + screenshots (HTTP, local)"| ollama

    classDef person fill:#08427b,color:#fff,stroke:#052e56
    classDef system fill:#1168bd,color:#fff,stroke:#0b4884
    classDef external fill:#999,color:#fff,stroke:#6b6b6b
    class dev,pres person
    class bh system
    class target,gemini,ollama external
```

The target website and the LLM providers are outside our control. Every interaction with them
is bounded by timeouts, retries and guardrails.

## 3. Containers (C4 level 2)

```mermaid
flowchart TB
    user(["👤 User"])
    subgraph bh["Bug Hunter (Docker Compose)"]
        fe["<b>Dashboard</b><br/>Next.js · TypeScript<br/><i>UI, live run view</i>"]
        api["<b>Backend API</b><br/>FastAPI · Python<br/><i>Auth, projects, runs, reports, WebSocket</i>"]
        worker["<b>Worker</b><br/>ARQ · Python · Playwright<br/><i>Executes runs with the agent library</i>"]
        db[("<b>PostgreSQL</b><br/><i>Users, projects, runs,<br/>steps, bugs, events</i>")]
        redis[("<b>Redis</b><br/><i>Job queue, pub/sub,<br/>cancel flags</i>")]
        files[("<b>Screenshot volume</b><br/><i>PNG files</i>")]
    end
    target["Target website"]
    llm["LLM providers<br/>Gemini · Ollama"]

    user -->|"HTTPS"| fe
    fe -->|"REST/JSON + WebSocket<br/>cookie auth"| api
    api -->|"SQL"| db
    api -->|"jobs · events · cancel"| redis
    api -->|"read"| files
    worker -->|"jobs · events · cancel"| redis
    worker -->|"SQL"| db
    worker -->|"write"| files
    worker -->|"Chromium (Playwright)"| target
    worker -->|"HTTPS / HTTP"| llm

    classDef c fill:#438dd5,color:#fff,stroke:#2e6295
    classDef store fill:#438dd5,color:#fff,stroke:#2e6295
    classDef ext fill:#999,color:#fff,stroke:#6b6b6b
    class fe,api,worker c
    class db,redis,files store
    class target,llm ext
```

| Container | Responsibility | Technology | Scales by |
|---|---|---|---|
| Dashboard | UI; never talks to the worker directly | Next.js 16 (App Router), Tailwind | Stateless |
| Backend API | Auth, validation, ownership checks, persistence, WebSocket fan-out | FastAPI, SQLAlchemy 2 (async), Alembic | Stateless; the API never runs browsers |
| Worker | Executes runs: browser, agent loop, detectors; writes results | ARQ, Playwright, agent library | `max_jobs` per worker, more worker containers |
| PostgreSQL | Durable state | PostgreSQL 17 | n/a |
| Redis | Queue, pub/sub for live events, cancel flags | Redis 7 | n/a |
| Screenshot volume | PNG files, referenced from the DB | Docker volume (MinIO optional later) | n/a |

## 4. Components (C4 level 3)

### 4.1 Backend API

```mermaid
flowchart LR
    subgraph api["Backend API"]
        direction LR
        subgraph routers["Routers (HTTP / WS)"]
            r_auth["auth"]
            r_proj["projects"]
            r_runs["runs"]
            r_bugs["bugs"]
            r_rep["reports"]
            r_ws["ws (live events)"]
        end
        subgraph services["Services (business rules)"]
            s_auth["AuthService<br/><i>hashing, JWT, CSRF, rate limit</i>"]
            s_proj["ProjectService<br/><i>ownership, consent, credentials</i>"]
            s_run["RunService<br/><i>start, cancel, compare</i>"]
            s_rep["ReportService<br/><i>HTML + PDF</i>"]
            s_ev["EventService<br/><i>replay + subscribe</i>"]
        end
        subgraph infra["Infrastructure"]
            repo["Repositories<br/><i>SQLAlchemy</i>"]
            crypto["Crypto<br/><i>Fernet</i>"]
            queue["JobQueue<br/><i>ARQ client</i>"]
            bus["EventBus<br/><i>Redis pub/sub</i>"]
        end
    end
    r_auth --> s_auth
    r_proj --> s_proj
    r_runs --> s_run
    r_bugs --> s_run
    r_rep --> s_rep
    r_ws --> s_ev
    s_auth --> repo
    s_proj --> repo
    s_proj --> crypto
    s_run --> repo
    s_run --> queue
    s_run --> bus
    s_rep --> repo
    s_ev --> repo
    s_ev --> bus
```

Layering rule: routers → services → repositories and infrastructure. Routers contain no
business logic; services contain no SQL or HTTP details. Ownership (FR-3) is enforced in the
service layer by querying with `owner_id`, so a forgotten check in a router cannot leak data.

### 4.2 Worker and agent library

```mermaid
flowchart LR
    subgraph worker["Worker (ARQ job: execute_run)"]
        job["RunJob<br/><i>loads config, decrypts credentials,<br/>owns lifecycle + persistence</i>"]
        sink["DbEventSink<br/><i>persist steps/bugs/events,<br/>publish to Redis</i>"]
        cancel["CancelToken<br/><i>Redis flag</i>"]
    end
    subgraph agent["Agent library (pure, no DB)"]
        loop["AgentLoop<br/><i>state machine</i>"]
        browser["BrowserSession<br/><i>Playwright wrapper</i>"]
        observer["Observer<br/><i>elements + stable IDs</i>"]
        planner["Planner<br/><i>prompts, parse, repair</i>"]
        guard["Guardrails<br/><i>domain lock, payment,<br/>deny-list, limits</i>"]
        dets["Detectors<br/><i>console · network ·<br/>performance · visual · validation</i>"]
        agg["BugAggregator<br/><i>fingerprint, dedupe, severity</i>"]
        subgraph llm["LLM layer"]
            chain["FallbackChain + RetryPolicy"]
            gem["GeminiProvider"]
            oll["OllamaProvider"]
        end
    end
    job --> loop
    loop -->|"events"| sink
    loop --> cancel
    loop --> browser
    loop --> observer
    loop --> planner
    loop --> guard
    loop --> dets
    dets --> agg
    planner --> chain
    dets -->|"visual / logic judgement"| chain
    chain --> gem
    chain --> oll
    observer --> browser
```

The agent library knows nothing about PostgreSQL, Redis or FastAPI. It reports progress through
an `EventSink` interface and checks a `CancelToken`. The worker provides database-backed
implementations; the CLI script and the evaluation harness provide in-memory ones (ADR 0007).
Details of the loop, schemas, prompts and interfaces are in [agent-design.md](agent-design.md).

## 5. Runtime view: start a run → live updates → report

```mermaid
sequenceDiagram
    autonumber
    actor U as User
    participant FE as Dashboard
    participant API as Backend API
    participant DB as PostgreSQL
    participant R as Redis
    participant W as Worker
    participant A as Agent loop
    participant T as Target site
    participant L as LLM

    U->>FE: Configure run, click "Start"
    FE->>API: POST /api/projects/{id}/runs (RunConfig)
    API->>DB: check owner + consent, INSERT run (queued)
    API->>R: enqueue execute_run(run_id)
    API-->>FE: 202 Run {status: queued}
    FE->>API: WebSocket /api/ws/runs/{run_id}?after_seq=0
    API->>DB: replay stored events (seq > 0)
    API->>R: SUBSCRIBE run:{run_id}
    W->>R: dequeue job
    W->>DB: run → running (seq 1 stored)
    W->>R: PUBLISH run.status
    R-->>API: event
    API-->>FE: run.status running
    loop each step, until finish / max steps / max time / cancel
        A->>T: observe (screenshot, elements)
        A->>L: observation + history
        L-->>A: action JSON (validated, repaired if needed)
        A->>A: guardrails check
        A->>T: execute action
        A->>A: detectors check console, network, timing, validation
        opt new page or form result
            A->>L: judge screenshot / input result
            L-->>A: findings JSON
        end
        W->>DB: INSERT step (+ bugs, events)
        W->>R: PUBLISH step.completed / bug.found
        R-->>API: events
        API-->>FE: events (≤ 2 s)
    end
    W->>DB: run → completed, stats
    W->>R: PUBLISH run.finished
    API-->>FE: run.finished
    U->>FE: Open results, export
    FE->>API: GET /api/runs/{id}/bugs, GET /api/runs/{id}/report?format=pdf
    API->>DB: read bugs + steps
    API-->>FE: results / report file
```

**Cancel:** `POST /api/runs/{id}/cancel` ends a run that is still `queued` at once (a
conditional UPDATE, so a worker that claims it at the same moment skips it). For a `running`
run it sets the Redis key `bh:run:{id}:cancel`. The worker polls the key every second. The
agent checks its `CancelToken` before every step and stops there; a step still busy 5 s later
(a slow LLM answer, a hanging page) is interrupted. Either way the browser is closed and the
run finishes as `cancelled` with its partial results within 10 s (FR-9).

**Orphaned runs:** while it executes a run, the worker refreshes `bh:run:{id}:heartbeat`
(TTL 30 s) every 10 s. Every worker checks at start-up and every 15 s for `running` runs without
a heartbeat and for `queued` runs whose job is gone, and ends them as `failed` with their partial
results, so a crashed worker's runs are failed within 45 s (NFR-6). Exactly one final status is
ever recorded: every transition is a conditional UPDATE from the expected status.

**Execution limits:** a job is never retried (`max_tries=1`). The agent stops itself at
`max_duration_s`; a step that overruns it by more than 60 s is interrupted (`timed_out`). A crash
fails the run with `internal error: <type>`; details go to the log, not to the user.

**Reconnect:** events are stored with a gap-free `seq` per run. A client that reconnects with
`after_seq=N` first receives the stored events after N, then live ones, so no event is lost or
duplicated (ADR 0006).

**WebSocket handshake:** browsers attach cookies to WebSockets opened by any page and CORS does
not apply to them, so the API refuses a handshake whose `Origin` is not an allowed origin
(cross-site WebSocket hijacking). Then it checks the access cookie and the run's owner (close
codes 4401 and 4404). While streaming it re-reads the stored log every few seconds, so even a
lost publish reaches the client.

**Reports:** the API renders a finished run's report as one self-contained HTML file (escaped
values, a Content Security Policy without scripts, screenshots embedded) and the same document
as PDF with WeasyPrint, which may fetch nothing but those embedded images (ADR 0016).

**Deleting data (NFR-20):** deleting a run's screenshots removes their rows and files; steps
and bugs stay. Deleting a project removes its rows (cascade) and its runs' screenshot folders,
and tells a run that is still executing to stop. A worker that can no longer store a step
removes the file it just wrote, and a run whose project disappeared leaves no folder behind.

## 6. Deployment view

```mermaid
flowchart TB
    subgraph host["Developer laptop (macOS / Linux / WSL2)"]
        browser["Web browser"]
        ollama["Ollama (native, GPU)<br/>:11434"]
        subgraph compose["Docker Compose network"]
            fe["frontend :3000"]
            api["backend :8000"]
            worker["worker<br/>shm 1 GB"]
            pg[("postgres :5432<br/>127.0.0.1 only")]
            rd[("redis :6379<br/>127.0.0.1 only")]
            demo["demo-site :8080<br/>planted bugs"]
            vol[("volumes: pgdata,<br/>screenshots")]
        end
    end
    cloud["Gemini API (internet)"]
    site["Any target website<br/>(internet)"]

    browser --> fe
    browser --> api
    api --> pg
    api --> rd
    worker --> pg
    worker --> rd
    worker --> vol
    api --> vol
    worker -->|"host.docker.internal"| ollama
    worker --> cloud
    worker --> site
    worker -->|"http://demo-site:8080"| demo
```

The demo shop (Phase 3, [ADR 0009](../adr/0009-demo-site-with-switchable-bugs.md)) runs as a
Compose service, so demos and evaluation need no internet access when Ollama is used (risk R-5).

## 7. Cross-cutting concepts

| Concern | Approach |
|---|---|
| Configuration | Environment variables via pydantic-settings; `.env.example` documents all of them; no secrets in code (gitleaks in CI) |
| Errors | API: RFC 9457 problem+json, never stack traces; a database or Redis outage is a 503 with Retry-After on every operation. Agent: each step in try/except; failures are recorded as a step outcome, never raised out of the loop (NFR-5) |
| Logging | Worker: one JSON object per line, with `run_id` on every line written while a run executes, the agent's and libraries' own lines included (NFR-14) |
| Security | Argon2 password hashes, JWT in httpOnly cookies, CSRF double-submit, CORS allow-list, login rate limit, Fernet-encrypted target credentials, 404 for foreign resources (ADR 0003); security headers on every response; bandit and npm audit in CI ([security review](../security/review.md)) |
| Time limits | Run: `max_duration_s`; step actions: 10 s; navigation: 15 s; LLM call: 30 s; all configurable |
| Concurrency | One browser context per run; `max_jobs` per worker; runs never share state |
| Data retention | Deleting a project or a run's screenshots removes the DB rows and files (NFR-20) |
| Testing | Unit tests per component; agent integration tests against the demo site with a mock LLM; API integration tests with a test database, every response validated against `openapi.yaml`; fault injection in the API (database or Redis down) and through the worker job (LLM, target site, Redis, database); NFR-2 measured in CI ([results](../evaluation/nfr-2-latency.md)); E2E tests of the dashboard with Playwright |

## 8. Requirements → design traceability

| Requirement(s) | Realised by |
|---|---|
| FR-1–3, NFR-8, NFR-9 | AuthService, ownership checks in services, Crypto |
| FR-4–6 | ProjectService; `projects` and `project_credentials` tables |
| FR-7–10 | RunService, JobQueue, RunJob; run lifecycle state machine ([agent-design §2](agent-design.md#2-run-lifecycle)) |
| FR-11 | Observer, `observation.schema.json` |
| FR-12–13 | Planner, `action.schema.json`, repair loop |
| FR-14 | AgentLoop + BrowserSession, `steps` table |
| FR-15 | Edge-case input catalogue in the prompt ([agent-design §6](agent-design.md#6-edge-case-input-catalogue)) |
| FR-16, NFR-11 | Guardrails (action level + Playwright route level) |
| FR-17–18, NFR-18 | LLM layer: RetryPolicy, FallbackChain, providers |
| FR-19–23 | Detectors |
| FR-24–26 | BugAggregator (fingerprint, dedupe, severity rules) |
| FR-27 | EventSink → Redis pub/sub → WebSocket; `run_events` table for replay |
| FR-28–31 | Bugs router, ReportService, compare by fingerprint |
| FR-32–33 | Demo-site container; evaluation harness reusing the agent library |
| FR-34–35 | Docker Compose, health checks (done in Phase 0) |
| NFR-1 | Step time budget ([agent-design §10](agent-design.md#10-performance-budget)) |
| NFR-12 | `Detector` and `LLMProvider` interfaces, registry |
