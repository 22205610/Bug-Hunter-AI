# Security review

Status of NFR-8, NFR-9 and NFR-10: what is checked automatically, what was reviewed by hand,
and what is still open. Reviewed 2026-12-07 at the end of Phase 5 (backend and worker), and
again the same day after the first dashboard step (Phase 6), which added the dashboard headers,
the Python dependency audit and pinned CI actions.

## Automated gates (CI jobs "Security scans", "Python", "Docker Compose"; `make security`)

| Gate | Scope | Fails the build on | Result |
|---|---|---|---|
| bandit 1.9 | `db`, `backend`, `agent`, `worker`, `demo-site` packages and `scripts/` | medium or high severity | 0 medium, 0 high; 4 low, reviewed below |
| pip-audit 2.10 | each Python package's resolved dependencies (CI "Python" jobs, `make security`) | any known vulnerability | 0 |
| pip-audit 2.10 | the exact versions inside the backend, worker and demo-shop images (CI "Docker Compose" job, `make audit-images`) | any known vulnerability | 0 |
| npm audit | `frontend` (all dependencies) | high or critical | 0 vulnerabilities |
| npm audit | `scripts` (diagram tooling, never deployed) | high or critical | 5 low (mermaid's katex), accepted: build-time only |
| gitleaks | every commit (pre-commit and CI) | any secret | none |
| Contract validation | every API response in the backend tests (`backend/tests/contract.py`) | an undocumented status, content type, body or header | 0 violations; every documented response produced |
| Dashboard headers | unit tests of the policy (`frontend/src/lib/security-headers.test.ts`, `src/proxy.test.ts`); the compose job checks the served CSP nonce, `X-Frame-Options` and no `X-Powered-By` | a weaker policy or a missing header | pass |
| `react/no-danger` (eslint) | all dashboard code | any `dangerouslySetInnerHTML` | none |
| Pinned actions | every `uses:` in `.github/workflows` (`scripts/tests/test_workflows.py`) | a tag or branch instead of a commit SHA | all pinned |

NFR-10 asks for no high or critical issues; the bandit gate is one level stricter (medium), and
pip-audit fails on any known vulnerability.

### bandit findings below the gate

| Finding | Where | Assessment |
|---|---|---|
| B311 pseudo-random generator | `agent/bughunter_agent/baseline.py` | The random baseline picks test actions for the evaluation; nothing secret depends on it. Accepted. |
| B105 hard-coded password string | `agent/bughunter_agent/credentials.py` | The placeholder `{{password}}` (ADR 0017), not a password. Accepted. |
| B105 hard-coded password string | `backend/bughunter_api/config.py` | The documented development `SECRET_KEY` default; production refuses to start with it (test in `test_config.py`). Accepted. |
| B105 hard-coded password string | `demo-site/bughunter_demo/pages.py` | A validation message of the demo shop. Accepted. |

Fixed in this review: SHA-1 was flagged (high) where it builds element, state and bug IDs. It is
not used for security, which is now declared with `usedforsecurity=False` (same digests, so
stored fingerprints are unchanged). The demo shop's smoke check now refuses any URL that is not
http(s) before opening it (B310).

## OWASP Top 10:2025 checklist

| Risk | Controls in Bug Hunter | Evidence | Open |
|---|---|---|---|
| A01 Broken Access Control | Every project, run, bug and screenshot is looked up through its owner; another user's resource is a 404, not a 403 (ADR 0003). The WebSocket checks the session and the run's owner. Screenshot paths are resolved inside the screenshot folder only. Runs need recorded testing consent (FR-6). | `test_projects_api.py` (isolation), `test_results_api.py`, `test_live_api.py`, `test_screenshots_store.py` | — |
| A02 Security Misconfiguration | Production refuses the public development `SECRET_KEY` and `CREDENTIALS_KEY`. Cookies are `Secure` outside local development. CORS and WebSocket `Origin` allow-lists. All containers run as non-root users. PostgreSQL and Redis publish their ports on 127.0.0.1 only. Every API response has `nosniff`, `X-Frame-Options: DENY` and `Referrer-Policy: no-referrer`; reports add a CSP without scripts. Every dashboard page has a strict CSP with its own nonce, the same three headers, `Cross-Origin-Opener-Policy` and a `Permissions-Policy`, and does not name its framework (ADR 0019). | `test_config.py`, `test_headers.py`, `test_reports_api.py`, `docker-compose.yml`, `security-headers.test.ts`, `proxy.test.ts` | HSTS and TLS belong to the reverse proxy of a production deployment, which is not part of this project. |
| A03 Software Supply Chain Failures | npm lockfiles; `npm audit`, `pip-audit` (on each package and on the exact versions in each image) and bandit in CI; the internal `bughunter-db` package is not listed as a dependency, so it cannot be resolved from PyPI (dependency confusion); tool versions pinned in `scripts/requirements*.txt`; GitHub Actions pinned to commit SHAs, kept current by Dependabot; gitleaks. | CI jobs, `test_workflows.py` | Python application dependencies use minimum versions without a hash-locked lockfile, so an image rebuilt later may resolve newer versions (each build is audited, but not reproducible). |
| A04 Cryptographic Failures | Argon2id password hashes. Fernet (AES-CBC with HMAC) for stored site credentials, with key rotation. HS256 tokens with a key of at least 32 bytes. Constant-time comparisons. SHA-1 only for IDs. | `test_security.py`, `db/tests/test_crypto.py`, `test_config.py` | — |
| A05 Injection | SQL through SQLAlchemy with bound parameters only. HTML escaped by Jinja (demo shop), by the report renderer, whose CSP forbids scripts, and by React in the dashboard, where `dangerouslySetInnerHTML` is a lint error and the nonce CSP blocks injected scripts, inline handlers, `eval` and requests to other origins (verified with planted payloads, ADR 0019). WeasyPrint may fetch only `data:` URIs (ADR 0016). LLM output must match a strict JSON schema before it becomes an action (ADR 0004). | `test_reports_api.py` (escaping, no outside fetch), agent model tests | A tested page can try to steer the LLM (prompt injection). The guardrails bound what it can do: the target origin only, the deny-list, no payment forms, and no saved password in any prompt (ADR 0017). |
| A06 Insecure Design | Design-first API contract with every response validated in tests. Guardrails in two independent layers (agent-design §11). The login placeholders keep the password away from the LLM (ADR 0017). Decisions recorded as ADRs. | `test_contract.py`, guardrail tests, ADRs | — |
| A07 Authentication Failures | Passwords of at least 10 characters, hashed with Argon2. Login rate limit (10 failures per minute, then 429). An unknown e-mail takes as long as a wrong password. Server-side sessions that logout ends at once; refresh-token rotation with reuse detection (ADR 0015). httpOnly cookies. | `test_auth_api.py` | — |
| A08 Software or Data Integrity Failures | CSRF token tied to the session (HMAC) on every state-changing request. Signed tokens. Fernet ciphertexts are authenticated. Run events carry a gap-free sequence, so a client detects and fills losses; the dashboard checks each event's shape before using it and applies events in sequence order only. No untrusted data is deserialised beyond JSON. | `test_auth_api.py` (CSRF), `test_live_api.py`, `live-events.test.ts` | — |
| A09 Security Logging and Alerting Failures | Structured JSON logs with the run id on every worker line (NFR-14). The saved site login is redacted from every log line (ADR 0017). Dependency outages and unexpected errors are logged without request bodies; validation errors never echo values. | `worker/tests/test_logs.py`, `worker/tests/test_login.py`, `test_faults.py` | No alerting: failed-login bursts are rate-limited but not reported to an operator. |
| A10 Mishandling of Exceptional Conditions | Every API error is an RFC 9457 problem without internals. A database or Redis outage answers 503 with Retry-After on every operation. A run always ends in one final state, keeping its steps (NFR-5); runs orphaned by a worker or database failure are failed by recovery (NFR-6). Registration stores nothing if Redis fails midway. | `backend/tests/test_faults.py`, `worker/tests/test_faults.py`, `test_recovery.py` | — |

## Open items

1. A hash-locked lockfile (for example `pip-compile --generate-hashes` or `uv lock`) for the
   deployed images, so a rebuild installs exactly the audited versions.
2. Operator alerting on authentication anomalies (outside the project's scope; noted for a
   production deployment).
3. The remaining Phase 7 work in T-3: the written test plan. (The dashboard's end-to-end
   tests run in CI since Phase 6, see `docs/testing/dashboard-e2e.md`.)
4. HSTS and TLS for a production deployment (the reverse proxy's job, see A02).

Closed in the second review: the Python dependency audit (pip-audit) and SHA-pinned GitHub
Actions.
