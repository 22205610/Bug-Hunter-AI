# Architecture Decision Records

Short records of significant decisions: context, decision, consequences.
Add a new numbered file for each decision; supersede old ones rather than editing history.

| # | Decision | Status |
|---|---|---|
| [0001](0001-arq-for-background-jobs.md) | ARQ (not Celery) for background jobs | Accepted |
| [0002](0002-ollama-local-llm-fallback.md) | Ollama as local fallback LLM provider | Accepted |
| [0003](0003-jwt-in-httponly-cookies.md) | JWT in httpOnly cookies, not localStorage | Accepted (refined by 0015) |
| [0004](0004-strict-json-action-schema.md) | Strict JSON action schema with validation and repair | Accepted |
| [0005](0005-stable-element-ids.md) | Stable, content-derived element IDs | Accepted |
| [0006](0006-live-events-pubsub-with-replay.md) | Live events via Redis pub/sub with a persisted replay log | Accepted |
| [0007](0007-agent-as-pure-library.md) | The agent is a pure library behind interfaces | Accepted |
| [0008](0008-deterministic-detectors-first.md) | Deterministic detectors first; LLM only where code cannot judge | Accepted |
| [0009](0009-demo-site-with-switchable-bugs.md) | Demo shop with switchable planted bugs as ground truth | Accepted |
| [0010](0010-flat-decoding-schema.md) | A flat schema for constrained decoding, the strict schema for validation | Accepted |
| [0011](0011-block-navigation-with-empty-response.md) | Block off-site navigation with an empty response, not an abort | Accepted |
| [0012](0012-deterministic-layout-checks.md) | Deterministic layout checks; the LLM visual judge is opt-in | Accepted |
| [0013](0013-page-evidence-overrules-the-logic-judge.md) | The page's own rejection overrules the logic judge | Accepted |
| [0014](0014-shared-database-package.md) | A shared database package, migrated by the backend at start-up | Accepted |
| [0015](0015-server-side-sessions-in-redis.md) | Server-side sessions in Redis, with refresh-token rotation | Accepted |
| [0016](0016-pdf-reports-with-weasyprint.md) | PDF reports rendered in the API with WeasyPrint, from the HTML report | Accepted |
| [0017](0017-login-with-placeholders.md) | The agent logs in with placeholders; the password never reaches the LLM | Accepted |
| [0018](0018-dashboard-calls-the-api-from-the-browser.md) | The dashboard calls the API from the browser, with generated types and a query cache | Accepted (rendering refined by 0019) |
| [0019](0019-strict-csp-with-per-request-nonces.md) | A strict Content-Security-Policy with a nonce per page; pages render per request | Accepted |
| [0020](0020-fill-action-and-coverage-lists.md) | A "fill" action, real form submission and coverage lists in the prompt | Accepted |
