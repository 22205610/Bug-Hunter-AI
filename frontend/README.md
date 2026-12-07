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
npm run api:types  # after changing docs/architecture/openapi.yaml
```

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
| `src/app/(app)/` | Pages for signed-in users, behind `AuthGuard` and `AppShell` |
| `src/components/ui/` | Accessible form parts: `TextField`, `Button`, `FormError` |
| `src/test/` | Test helpers: the mock API (MSW), an in-memory projects API, providers, a `next/navigation` stand-in |
