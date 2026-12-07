# 0018: The dashboard calls the API from the browser, with typed requests and a query cache

**Status:** Accepted, 2026-12-07; the rendering is refined by ADR 0019 (pages render per
request for the CSP nonce)

## Context
The dashboard (Next.js 16, Phase 6) shows projects, runs, live events and results, all owned by
the signed-in user. ADR 0003 puts the session in httpOnly cookies set by the API, with a
readable `csrf_token` cookie for the double-submit check, and ADR 0015 rotates the refresh token
on every use. The dashboard has to fetch data, keep it current, sign the user in and out, and
stay in step with `docs/architecture/openapi.yaml`, which the backend tests already enforce on
every response.

Options for where the data is fetched:
- **Server Components fetching the API on the server.** The Next server would have to forward
  the user's cookies to the API and pass `Set-Cookie` back (a rotated refresh token must reach
  the browser), and every page would render per request. A second hop and a second place that
  handles session tokens.
- **A Next.js backend-for-frontend (route handlers proxying the API).** Puts both on one origin,
  but duplicates the API surface and again handles the tokens in Next.
- **The browser calls the API directly** with `credentials: "include"`, as ADR 0003 assumed.
  The pages are a static shell; the data loads on the client.

Options for the client code: hand-written `fetch` wrappers and types, or types generated from
the OpenAPI contract. Options for state: component state with `useEffect`, or a query cache.

## Decision
- **The browser calls the API directly.** Next.js serves a small page shell; data is fetched on
  the client. (The shell is rendered per request since ADR 0019.) The Next server never sees a session token.
- **Types are generated from the contract.** `npm run api:types` turns `openapi.yaml` into
  `src/lib/api/schema.d.ts` (openapi-typescript); a test fails when the file is stale. Requests
  go through `openapi-fetch`, so a wrong path, parameter or body is a compile error. The spec's
  required `X-CSRF-Token` header is dropped from the request types because the client adds it.
- **One client handles the session rules** (`src/lib/api/client.ts`):
  - every request carries the cookies; unsafe methods copy `csrf_token` into `X-CSRF-Token`;
  - a 401 triggers one `POST /api/auth/refresh` and one repeat of the request. Requests that
    fail together share a single refresh, because each refresh replaces the refresh token and a
    second one would look like token reuse (ADR 0015). Login, register and refresh are never
    retried: their 401 means wrong credentials or no session;
  - if the refresh fails the session is over, and the signed-in user becomes `null`;
  - errors become an `ApiError` from the problem+json body (title, detail, field errors,
    `Retry-After`). A network failure is status 0.
- **TanStack Query holds server state.** The signed-in user is the `["me"]` query; a 401 there
  means "nobody", not an error. Only network failures and 503s are retried (twice). Signing in
  or out drops every cached answer except `["me"]`, so nothing of a previous user is shown.
- **Route protection is a convenience.** A client-side guard on the `(app)` route group sends a
  visitor to `/login?next=…`; `next` must be a path of this app (no open redirect). The API's
  own checks protect the data (every resource is looked up through its owner).
- **The API exposes `Retry-After` via CORS** (`expose_headers`), so the dashboard can say how
  long to wait after a 429 or 503.

## Consequences
- No token handling in Next.js; the API stays the single place that sets and checks sessions.
- A contract change that breaks the dashboard fails its type check, and a forgotten
  regeneration fails its tests.
- The first paint of a signed-in page is a loading state until `/api/auth/me` answers. The pages
  hold no user data.
- **Deployment constraint:** the dashboard must be able to read the `csrf_token` cookie, which
  the API sets for its own host. That works when both are served from the same host (ports may
  differ, as in local development: `localhost:3000` and `localhost:8000`), or behind one reverse
  proxy that routes `/api` to the backend. With the API on a different subdomain
  (`api.example.com` beside `app.example.com`) the cookie is not visible to the dashboard, and
  state-changing requests fail with 403 until the API sets the cookie for the parent domain.
- Tests run the real client against a mock API (MSW), so the CSRF, refresh and error rules are
  tested as the browser uses them.
