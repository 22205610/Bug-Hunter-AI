# Bug Hunter — frontend

Next.js dashboard. See the root README for full setup, and
[ADR 0018](../docs/adr/0018-dashboard-calls-the-api-from-the-browser.md) for how it talks to
the API.

```bash
npm install
npm run dev        # http://localhost:3000 (the API at NEXT_PUBLIC_API_URL, default :8000)
npm run lint
npm run typecheck
npm test
npm run e2e         # needs the compose stack running; see docs/testing/dashboard-e2e.md
npm run api:types  # after changing docs/architecture/openapi.yaml
```

`NEXT_PUBLIC_DEFAULT_LLM_PROVIDER` (`gemini` or `ollama`, set at build time) is the run form's
default AI model; Docker Compose passes the worker's `LLM_PROVIDER`.

## Layout

| Path | What |
|---|---|
| `src/lib/api/client.ts` | The typed API client: cookies, CSRF header, one shared session refresh, `ApiError` |
| `src/lib/api/schema.d.ts` | Generated from the OpenAPI contract; do not edit (a test checks it is current) |
| `src/lib/api/provider.tsx` | TanStack Query and the API client for the app |
| `src/lib/auth.ts` | The session: `useMe`, `useLogin`, `useRegister`, `useLogout` |
| `src/proxy.ts`, `src/lib/security-headers.ts` | The Content-Security-Policy with a nonce per page, and the other security headers ([ADR 0019](../docs/adr/0019-strict-csp-with-per-request-nonces.md)) |
| `src/lib/projects.ts` | Projects: queries, changes, consent, the saved site login, and the checks before sending |
| `src/components/projects/` | The project list, the new-project form and the project page (permission, site login, details, delete) |
| `src/lib/runs.ts` | Runs: start, follow (polled while active), cancel, history; the run form's rules |
| `src/lib/live-events.ts`, `src/lib/live.ts` | The live view (US-23): run events checked and applied in `seq` order; the WebSocket with replay from the last event, gap filling over REST and reconnecting ([ADR 0006](../docs/adr/0006-live-events-pubsub-with-replay.md)) |
| `src/components/runs/` | The run form (with the Gemini privacy notice), the run page with its live view (latest screenshot, action log, bug counter) and the run history |
| `src/lib/results.ts` | A finished run's results: bugs, triage and precision, comparison, report download, screenshot deletion; filtering and evidence labels |
| `src/components/results/` | The results on the run page (counts, filters, triage, compare, report, delete screenshots) and the bug page |
| `src/app/(app)/` | Pages for signed-in users, behind `AuthGuard` and `AppShell` |
| `src/components/ui/` | Accessible form parts: `TextField`, `Button`, `FormError` |
| `e2e/` | Playwright end-to-end, accessibility (axe-core) and keyboard tests against the compose stack ([how to run](../docs/testing/dashboard-e2e.md)) |
| `src/test/` | Test helpers: the mock API (MSW), an in-memory projects and runs API (with a run's live WebSocket), providers, a `next/navigation` stand-in |
