# 0001: ARQ for background jobs

**Status:** Accepted, 2026-12-05

## Context
Test runs take minutes and drive a browser via Playwright's **async** API. They must run outside
the request cycle. The stack fixes Redis as the broker; the candidates were ARQ and Celery.

## Decision
Use **ARQ**. It is asyncio-native, so agent code (`async` Playwright and LLM calls) runs in jobs
directly, with no sync/async bridging. It needs little configuration and has a built-in
health check (`arq --check`) that Docker uses.

## Consequences
- Simpler worker code and a smaller dependency footprint than Celery.
- ARQ is in maintenance mode, with a smaller ecosystem (no Flower-style dashboard). Acceptable
  for a project of this size. Job functions are plain `async def`, so moving to another queue
  later is cheap.
