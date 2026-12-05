# 0007: The agent is a pure library behind interfaces

**Status:** Accepted, 2026-12-05

## Context
The agent must run from three places: the background worker (product), a CLI script (Phase 4
"done when"), and the evaluation harness (Phase 8, many runs). It must also be unit-testable
without PostgreSQL, Redis or a real LLM.

## Decision
`bughunter_agent` depends only on Playwright, Pydantic and HTTP clients. It talks to the outside
world through four protocols: `LLMProvider`, `Detector`, `EventSink` and `CancelToken`
([agent-design §8](../architecture/agent-design.md#8-interfaces)). The worker supplies
database/Redis implementations; the CLI and the harness supply in-memory ones; tests supply fakes
(for example a scripted LLM that returns a fixed sequence of actions).

## Consequences
- The same code is evaluated and shipped, so evaluation results describe the real product.
- Fast, deterministic tests: the agent can be run against the demo site with a fake LLM in CI.
- A little extra indirection (adapters in the worker).
