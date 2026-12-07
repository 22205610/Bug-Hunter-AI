# Security review

Status of NFR-8, NFR-9 and NFR-10: what is checked automatically, what was reviewed by hand,
and what is still open. Reviewed 2026-12-07, at the end of Phase 5 (backend and worker).

## Automated gates (CI job "Security scans", `make security`)

| Gate | Scope | Fails the build on | Result |
|---|---|---|---|
| bandit 1.9 | `db`, `backend`, `agent`, `worker`, `demo-site` packages and `scripts/` | medium or high severity | 0 medium, 0 high; 4 low, reviewed below |
| npm audit | `frontend` (all dependencies) | high or critical | 0 vulnerabilities |
| npm audit | `scripts` (diagram tooling, never deployed) | high or critical | 5 low (mermaid's katex), accepted: build-time only |
| gitleaks | every commit (pre-commit and CI) | any secret | none |
| Contract validation | every API response in the backend tests (`backend/tests/contract.py`) | an undocumented status, content type, body or header | 0 violations; every documented response produced |

NFR-10 asks for no high or critical issues; the bandit gate is one level stricter (medium).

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
| A02 Security Misconfiguration | Production refuses the public development `SECRET_KEY` and `CREDENTIALS_KEY`. Cookies are `Secure` outside local development. CORS and WebSocket `Origin` allow-lists. All containers run as non-root users. PostgreSQL and Redis publish their ports on 127.0.0.1 only. Every API response has `nosniff`, `X-Frame-Options: DENY` and `Referrer-Policy: no-referrer`; reports add a CSP without scripts. | `test_config.py`, `test_headers.py`, `test_reports_api.py`, `docker-compose.yml` | HSTS and TLS belong to the reverse proxy of a production deployment, which is not part of this project. |
| A03 Software Supply Chain Failures | npm lockfiles; `npm audit` and bandit in CI; the internal `bughunter-db` package is not listed as a dependency, so it cannot be resolved from PyPI (dependency confusion); tool versions pinned in `scripts/requirements*.txt`; gitleaks. | CI jobs | Python application dependencies use minimum versions without a lockfile, and no Python vulnerability audit (for example `pip-audit`) runs yet. GitHub Actions are pinned to major versions, not commit SHAs. |
| A04 Cryptographic Failures | Argon2id password hashes. Fernet (AES-CBC with HMAC) for stored site credentials, with key rotation. HS256 tokens with a key of at least 32 bytes. Constant-time comparisons. SHA-1 only for IDs. | `test_security.py`, `db/tests/test_crypto.py`, `test_config.py` | — |
| A05 Injection | SQL through SQLAlchemy with bound parameters only. HTML escaped by Jinja (demo shop) and by the report renderer, whose CSP forbids scripts. WeasyPrint may fetch only `data:` URIs (ADR 0016). LLM output must match a strict JSON schema before it becomes an action (ADR 0004). | `test_reports_api.py` (escaping, no outside fetch), agent model tests | A tested page can try to steer the LLM (prompt injection). The guardrails bound what it can do: the target origin only, the deny-list, no payment forms, and no saved password in any prompt (ADR 0017). |
| A06 Insecure Design | Design-first API contract with every response validated in tests. Guardrails in two independent layers (agent-design §11). The login placeholders keep the password away from the LLM (ADR 0017). Decisions recorded as ADRs. | `test_contract.py`, guardrail tests, ADRs | — |
| A07 Authentication Failures | Passwords of at least 10 characters, hashed with Argon2. Login rate limit (10 failures per minute, then 429). An unknown e-mail takes as long as a wrong password. Server-side sessions that logout ends at once; refresh-token rotation with reuse detection (ADR 0015). httpOnly cookies. | `test_auth_api.py` | — |
| A08 Software or Data Integrity Failures | CSRF token tied to the session (HMAC) on every state-changing request. Signed tokens. Fernet ciphertexts are authenticated. Run events carry a gap-free sequence, so a client detects and fills losses. No untrusted data is deserialised beyond JSON. | `test_auth_api.py` (CSRF), `test_live_api.py` | — |
| A09 Security Logging and Alerting Failures | Structured JSON logs with the run id on every worker line (NFR-14). The saved site login is redacted from every log line (ADR 0017). Dependency outages and unexpected errors are logged without request bodies; validation errors never echo values. | `worker/tests/test_logs.py`, `worker/tests/test_login.py`, `test_faults.py` | No alerting: failed-login bursts are rate-limited but not reported to an operator. |
| A10 Mishandling of Exceptional Conditions | Every API error is an RFC 9457 problem without internals. A database or Redis outage answers 503 with Retry-After on every operation. A run always ends in one final state, keeping its steps (NFR-5); runs orphaned by a worker or database failure are failed by recovery (NFR-6). Registration stores nothing if Redis fails midway. | `backend/tests/test_faults.py`, `worker/tests/test_faults.py`, `test_recovery.py` | — |

## Open items

1. A Python dependency audit (`pip-audit`) with a lockfile for the deployed images.
2. Pin GitHub Actions to commit SHAs.
3. Operator alerting on authentication anomalies (outside the project's scope; noted for a
   production deployment).
4. The remaining Phase 7 work in T-3: the written test plan and end-to-end tests of the
   dashboard.
