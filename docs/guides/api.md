# API guide

Everything the dashboard does goes through the REST API, so a script or another tool can do
the same. This page is the short version; the full contract, with every field and error, is
[`docs/architecture/openapi.yaml`](../architecture/openapi.yaml) (OpenAPI 3.1).

## Where to read it

| What | Where |
|---|---|
| Interactive documentation (try requests in the browser) | http://localhost:8000/docs, with the stack running |
| The contract, as a file | [`openapi.yaml`](../architecture/openapi.yaml) |
| Live run events (WebSocket) | [`run-event.schema.json`](../architecture/schemas/run-event.schema.json), [ADR 0006](../adr/0006-live-events-pubsub-with-replay.md) |
| Typed client for TypeScript | `frontend/src/lib/api/schema.d.ts`, generated with `npm run api:types` |

The implementation is checked against the contract: every response in the backend's tests is
validated against `openapi.yaml`, so the file and the API cannot drift apart.

## Rules that apply to every request

- **Sign-in is a cookie.** Register or log in, and the API sets an httpOnly `access_token`
  cookie (short-lived) and a `refresh_token` cookie. When the access token expires, call
  `POST /api/auth/refresh` (the dashboard does this by itself).
- **CSRF token on every change.** Every `POST`, `PUT`, `PATCH` and `DELETE` except register
  and login must send the header `X-CSRF-Token` with the value of the `csrf_token` cookie.
- **Errors** are `application/problem+json` (RFC 9457): `status`, `title`, `detail`, and for
  invalid input a list of the fields at fault.
- **Other people's data is "not found".** A project, run or bug of another user answers 404,
  never 403, so its existence is not revealed.
- **Busy or down:** 429 after too many failed logins, 503 with `Retry-After` when the
  database or Redis is unavailable.

## Example: from an account to a run, with curl

```bash
API=http://localhost:8000
JAR=$(mktemp)                                # holds the cookies between requests
csrf() { awk '$6 == "csrf_token" { print $7 }' "$JAR"; }

# 1. Create an account (password: at least 10 characters). The cookies land in $JAR.
curl -s -c "$JAR" -H 'Content-Type: application/json' \
  -d '{"email": "me@example.com", "password": "a-long-password"}' "$API/api/auth/register"

# 2. A project for the site to test.
PROJECT=$(curl -s -b "$JAR" -c "$JAR" -H 'Content-Type: application/json' \
  -H "X-CSRF-Token: $(csrf)" \
  -d '{"name": "Demo shop", "base_url": "http://demo-site:8080"}' "$API/api/projects" |
  python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])')

# 3. Confirm you may test it (needed before the first run).
curl -s -b "$JAR" -H 'Content-Type: application/json' -H "X-CSRF-Token: $(csrf)" \
  -d '{"confirmed": true}' "$API/api/projects/$PROJECT/consent"

# 4. Start a run (answers 202; the worker picks it up).
RUN=$(curl -s -b "$JAR" -H 'Content-Type: application/json' -H "X-CSRF-Token: $(csrf)" \
  -d '{"max_steps": 10, "max_duration_s": 300, "llm_provider": "ollama"}' \
  "$API/api/projects/$PROJECT/runs" | python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])')

# 5. Follow it, then read its bugs and download the report.
curl -s -b "$JAR" "$API/api/runs/$RUN"                 # status, steps, bugs so far
curl -s -b "$JAR" "$API/api/runs/$RUN/bugs"
curl -s -b "$JAR" -o report.pdf "$API/api/runs/$RUN/report?format=pdf"
```

The site URL is the address **the worker** uses: inside Docker Compose the demo shop is
`http://demo-site:8080`, not `localhost`.

## Endpoints

| Area | Endpoints |
|---|---|
| Health | `GET /api/health` |
| Account | `POST /api/auth/register`, `login`, `refresh`, `logout`; `GET /api/auth/me` |
| Projects | `GET`, `POST /api/projects`; `GET`, `PATCH`, `DELETE /api/projects/{id}`; `POST …/consent`; `PUT`, `DELETE …/credentials` (the site login, stored encrypted and never returned) |
| Runs | `GET`, `POST /api/projects/{id}/runs`; `GET /api/runs/{id}`; `POST …/cancel`; `GET …/steps`, `…/events`, `…/bugs`; `GET …/compare?with={other run}`; `GET …/report?format=html\|pdf`; `DELETE …/screenshots` |
| Bugs | `GET`, `PATCH /api/bugs/{id}` (the review: `confirmed` or `false_positive`) |
| Screenshots | `GET /api/screenshots/{id}` |
| Live events | `GET /api/ws/runs/{id}` (WebSocket; reconnect with `?after_seq=N`) |
