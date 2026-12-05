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
