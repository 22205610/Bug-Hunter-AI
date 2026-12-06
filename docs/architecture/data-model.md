# Data Model: Bug Hunter

PostgreSQL 17, managed with SQLAlchemy 2.0 models and Alembic migrations (Phase 5).
All primary keys are UUIDv4 (not guessable in URLs) except `run_events.id`. All timestamps are
`timestamptz` in UTC.

## 1. Entity-relationship diagram

```mermaid
erDiagram
    users ||--o{ projects : owns
    projects ||--o| project_credentials : "has (optional)"
    projects ||--o{ test_runs : has
    test_runs ||--o{ steps : records
    test_runs ||--o{ bugs : finds
    test_runs ||--o{ screenshots : stores
    test_runs ||--o{ run_events : emits
    steps |o--o| screenshots : "shows"
    bugs }o--o| steps : "first seen at"
    bugs |o--o| screenshots : "evidence"

    users {
        uuid id PK
        citext email UK
        text password_hash
        timestamptz created_at
        timestamptz last_login_at
    }
    projects {
        uuid id PK
        uuid owner_id FK
        varchar name
        text base_url
        text description
        timestamptz consent_confirmed_at
        uuid consent_confirmed_by FK
        timestamptz created_at
        timestamptz updated_at
    }
    project_credentials {
        uuid project_id PK, FK
        bytea username_enc
        bytea password_enc
        timestamptz updated_at
    }
    test_runs {
        uuid id PK
        uuid project_id FK
        run_status status
        jsonb config
        text error
        int steps_count
        int bugs_count
        int llm_calls
        int llm_fallbacks
        int invalid_llm_outputs
        timestamptz created_at
        timestamptz started_at
        timestamptz finished_at
    }
    steps {
        uuid id PK
        uuid run_id FK
        int idx
        text url
        text page_title
        jsonb action
        step_outcome outcome
        text error
        int duration_ms
        int llm_latency_ms
        uuid screenshot_id FK
        timestamptz created_at
    }
    screenshots {
        uuid id PK
        uuid run_id FK
        text path
        int width
        int height
        int size_bytes
        char64 sha256
        timestamptz created_at
    }
    bugs {
        uuid id PK
        uuid run_id FK
        char40 fingerprint
        bug_category category
        severity severity
        text title
        text description
        text url
        text detector
        real confidence
        int occurrences
        jsonb evidence
        jsonb repro_steps
        uuid first_step_id FK
        uuid screenshot_id FK
        triage_status triage
        timestamptz triaged_at
        timestamptz created_at
    }
    run_events {
        bigint id PK
        uuid run_id FK
        int seq
        text type
        jsonb payload
        timestamptz created_at
    }
```

## 2. Data dictionary

### users
| Column | Type | Constraints | Notes |
|---|---|---|---|
| id | uuid | PK | |
| email | citext | UNIQUE, NOT NULL | Case-insensitive uniqueness (FR-1) |
| password_hash | text | NOT NULL | Argon2id hash, never the password (NFR-8) |
| created_at | timestamptz | NOT NULL, default now() | |
| last_login_at | timestamptz | NULL | |

### projects
| Column | Type | Constraints | Notes |
|---|---|---|---|
| id | uuid | PK | |
| owner_id | uuid | FK → users ON DELETE CASCADE, NOT NULL, indexed | Every query filters by it (FR-3) |
| name | varchar(100) | NOT NULL | |
| base_url | text | NOT NULL, CHECK `^https?://` | Defines the target domain for the domain lock |
| description | text | NULL | |
| consent_confirmed_at | timestamptz | NULL | NULL = no consent; runs are refused (FR-6). Reset when base_url changes |
| consent_confirmed_by | uuid | FK → users ON DELETE SET NULL, NULL | Audit: who confirmed. SET NULL so deleting that user is never blocked |
| created_at, updated_at | timestamptz | NOT NULL | |

### project_credentials
| Column | Type | Constraints | Notes |
|---|---|---|---|
| project_id | uuid | PK, FK → projects ON DELETE CASCADE | 1:0..1; separate table keeps secrets out of ordinary project queries. Deleted when the project's site (scheme, host, port) changes |
| username_enc | bytea | NOT NULL | Fernet ciphertext; key from env `CREDENTIALS_KEY`, comma-separated for rotation (FR-5); `bughunter_db.crypto` |
| password_enc | bytea | NOT NULL | Fernet ciphertext; never returned by the API |
| updated_at | timestamptz | NOT NULL | |

### test_runs
| Column | Type | Constraints | Notes |
|---|---|---|---|
| id | uuid | PK | |
| project_id | uuid | FK → projects ON DELETE CASCADE, indexed with created_at DESC | History query (FR-30) |
| status | enum run_status | NOT NULL | queued, running, completed, failed, cancelled, timed_out (FR-10) |
| config | jsonb | NOT NULL | Validated `RunConfig`, stored for reproducibility |
| error | text | NULL | Set when status = failed |
| steps_count, bugs_count | int | NOT NULL default 0 | Denormalised for fast lists |
| llm_calls, llm_fallbacks, invalid_llm_outputs | int | NOT NULL default 0 | Evaluation metrics (FR-33) |
| created_at | timestamptz | NOT NULL | |
| started_at, finished_at | timestamptz | NULL | CHECK finished_at ≥ started_at |

### steps
| Column | Type | Constraints | Notes |
|---|---|---|---|
| id | uuid | PK | |
| run_id | uuid | FK → test_runs ON DELETE CASCADE | |
| idx | int | NOT NULL, UNIQUE (run_id, idx) | Step number, from 1 (step 1 opens the start page) |
| url, page_title | text | | Page before the action |
| action | jsonb | NOT NULL | Matches [action.schema.json](schemas/action.schema.json) |
| outcome | enum step_outcome | NOT NULL | success, failed, blocked (guardrail), skipped |
| error | text | NULL | |
| duration_ms, llm_latency_ms | int | | Performance budget tracking (NFR-1) |
| screenshot_id | uuid | FK → screenshots ON DELETE SET NULL | Screenshots can be deleted for privacy (NFR-20) |

### screenshots
| Column | Type | Constraints | Notes |
|---|---|---|---|
| id | uuid | PK | |
| run_id | uuid | FK → test_runs ON DELETE CASCADE | |
| path | text | NOT NULL | Relative to the screenshot volume: `{run_id}/{step_idx:04d}.jpg` (JPEG, as the agent captures it); built from ids only, never user-controlled |
| width, height, size_bytes | int | NOT NULL | |
| sha256 | char(64) | NOT NULL | Integrity, and skipping visual judgement of identical screens |

### bugs
| Column | Type | Constraints | Notes |
|---|---|---|---|
| id | uuid | PK | |
| run_id | uuid | FK → test_runs ON DELETE CASCADE | |
| fingerprint | char(40) | NOT NULL, UNIQUE (run_id, fingerprint), indexed | SHA-1 of the dedupe signature; stable across runs (FR-25, FR-30) |
| category | enum bug_category | NOT NULL | console, network, performance, visual, validation |
| severity | enum severity | NOT NULL | critical, high, medium, low (FR-26) |
| title, description, url | text | NOT NULL (description NULL) | |
| detector | text | NOT NULL | Name of the detector plug-in |
| confidence | real | CHECK 0 ≤ confidence ≤ 1 | 1.0 for deterministic detectors |
| occurrences | int | NOT NULL default 1, CHECK ≥ 1 | Incremented on duplicates |
| evidence | jsonb | NOT NULL | Category-specific details |
| repro_steps | jsonb | NOT NULL | List of human-readable steps |
| first_step_id | uuid | FK → steps ON DELETE SET NULL | |
| screenshot_id | uuid | FK → screenshots ON DELETE SET NULL | |
| triage | enum triage_status | NOT NULL default 'untriaged' | FR-29 |
| triaged_at | timestamptz | NULL | |

### run_events
| Column | Type | Constraints | Notes |
|---|---|---|---|
| id | bigint | PK (identity) | |
| run_id | uuid | FK → test_runs ON DELETE CASCADE | |
| seq | int | NOT NULL, UNIQUE (run_id, seq) | Gap-free per run; assigned by the worker (single writer per run) |
| type | text | NOT NULL | One of the [RunEvent](schemas/run-event.schema.json) types |
| payload | jsonb | NOT NULL | The full event as sent over WebSocket |

## 3. Design notes
- **Ownership** is a single join path, `users → projects → everything else`, so every read can
  be scoped with `projects.owner_id = :user` (FR-3).
- **Cascade deletes** remove all run data with a project. Screenshot files are deleted by the
  service in the same operation; a periodic job removes orphaned files.
- **Fingerprints** are computed from data that does not depend on the run (normalised URL path,
  category and signature), so the same bug in two runs has the same fingerprint (run comparison).
- **Statistics** (`steps_count`, `llm_calls`, …) are updated by the single worker that owns the
  run, so there are no concurrent writers.
- **Indexes:** `projects(owner_id)`, `test_runs(project_id, created_at DESC)`,
  `steps(run_id, idx)`, `bugs(run_id, severity)`, `bugs(fingerprint)`, `screenshots(run_id)`,
  `run_events(run_id, seq)`.

## 4. Redis keys

Short-lived state lives in Redis, not PostgreSQL. Every key has a TTL, so nothing piles up.

| Key | Type | TTL | Holds | Written by |
|---|---|---|---|---|
| `bh:session:{sid}` | hash | refresh lifetime (7 days), renewed on refresh | `user`, the current refresh-token `jti`, the previous `jti` and when it was replaced | API: login, refresh, logout ([ADR 0015](../adr/0015-server-side-sessions-in-redis.md)) |
| `bh:login-failures:ip:{ip}` | counter | 60 s from the first failure | Failed logins from one client IP | API: login |
| `bh:login-failures:email:{sha256}` | counter | 60 s from the first failure | Failed logins for one e-mail (hashed, so the key does not reveal it) | API: login |
| `bh:run:{run_id}:cancel` | string | 24 h | Set when the user cancels a running run; the worker polls it every second (FR-9) | API: cancel |
| `bh:run:{run_id}:heartbeat` | string | 30 s, refreshed every 10 s | Present while a worker is executing the run; a running run without it is orphaned (NFR-6) | Worker |
| `arq:job:run:{run_id}` (and ARQ's queue keys) | ARQ job | ARQ's own | The queued `execute_run` job; the job id is the run's, so a run is queued at most once | API: start; ARQ |

Live events go over the pub/sub channel `run:{run_id}` (ADR 0006). A channel stores nothing: an
event is first committed to `run_events`, then published, so a client that missed it replays it.
The names are defined once, in `bughunter_db.runs`, for both the API and the worker.
