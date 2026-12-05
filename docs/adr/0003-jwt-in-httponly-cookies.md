# 0003: JWT in httpOnly cookies, not localStorage

**Status:** Accepted, 2026-12-05. Implement in Phase 5 (backend auth) and Phase 6 (frontend).

## Context
The API uses JWT auth. Tokens kept in `localStorage` can be read by any script on the page, so a
single XSS bug leaks the session.

## Decision
- On login the backend sets the access token in a cookie with `HttpOnly; Secure; SameSite=Lax;
  Path=/`. Short lifetime (15 min) plus a refresh-token cookie scoped to the refresh endpoint.
- The frontend sends requests with `credentials: "include"` and never touches the token.
- CSRF protection for state-changing requests: `SameSite=Lax` plus a double-submit CSRF token
  header (`X-CSRF-Token`).
- CORS keeps an explicit origin allow-list with `allow_credentials=True` (already configured).
- WebSocket auth uses the same cookie, checked during the handshake, with an Origin check.
- `Secure` is relaxed only when `ENVIRONMENT=development` (plain-HTTP localhost).

## Consequences
- XSS cannot exfiltrate tokens. The CSRF token adds a small amount of complexity.
- Frontend and API must share a site (same domain or subdomains) for cookies to flow.
