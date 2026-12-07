# 0006: Live events via Redis pub/sub, with a persisted log for replay

**Status:** Accepted, 2026-12-05

## Context
The dashboard shows run progress live (FR-27, ≤ 2 s). The worker and the API are separate
processes. WebSocket connections drop (laptop sleep, network). Redis pub/sub alone is
fire-and-forget: events published while a client is disconnected are lost.

## Decision
- The worker (the single writer per run) assigns each event a gap-free `seq`, **stores it** in
  `run_events` and then **publishes** it on Redis channel `run:{run_id}`.
- The API's WebSocket endpoint accepts `after_seq`. It subscribes first, then replays stored
  events with `seq > after_seq` from PostgreSQL, then forwards live events, dropping any
  `seq` already sent.
- The same log is available over REST (`GET /api/runs/{id}/events`) for clients without
  WebSocket support and for tests.

## Consequences
- No lost or duplicated events across reconnects; the client can detect gaps by `seq`.
- Slightly more writes (one row per event: about 30–100 per run), which is negligible.
- Alternatives rejected: Redis Streams (more operational complexity than needed); polling the
  REST API (higher latency, more load).

## The dashboard client (Phase 6)
`frontend/src/lib/live.ts` follows this decision: it connects with `after_seq` set to the last
event it applied, applies events strictly in `seq` order, and fetches a gap from the REST log
before going on. An event whose envelope is valid but whose type or data it does not understand
(for example a type added later) still advances `seq` and is otherwise skipped, so the view
never waits for an event it could not apply. Step numbers are shown as the agent sends them
(counted from 1).
