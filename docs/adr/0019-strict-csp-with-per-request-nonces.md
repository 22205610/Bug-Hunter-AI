# 0019: A strict Content-Security-Policy with a nonce per page; pages render per request

**Status:** Accepted, 2026-12-07 (refines the rendering part of ADR 0018)

## Context
The dashboard will show text that comes from the sites under test: bug titles, page titles,
console messages, LLM explanations. An attacker who controls a tested page controls that text.
React escapes everything it renders, which is the first defence against cross-site scripting.
A Content-Security-Policy is the second: if some escaping mistake ever lets markup through, the
browser still refuses to run it.

The dashboard first sent no security headers at all. Next.js puts several inline scripts in
every page (its bootstrap and the React Server Components payload), so a policy without
`'unsafe-inline'` breaks the app unless those scripts are allowed some other way. Tested in
Chromium against the compose stack:
- **`'unsafe-inline'`.** Works, but then an injected `<script>` or `onload=` handler runs too,
  which removes most of the policy's value.
- **Hashes via the experimental `sri` option.** Next adds integrity hashes to its script files
  only; the 10 inline scripts on `/login` were still blocked and the page did not render.
  Hashing the inline scripts by hand fails as soon as a page carries per-request data.
- **A nonce per response.** A proxy makes a random nonce for each request and puts it in the
  CSP; Next.js adds it to every script it renders. This needs the page to be rendered for that
  request: a prerendered page has no request, so no nonce.

## Decision
- `src/proxy.ts` sets a CSP with a fresh 128-bit nonce on every page response:
  `script-src 'self' 'nonce-…' 'strict-dynamic'`, `style-src 'self' 'nonce-…'`,
  `connect-src` and `img-src` limited to the dashboard and the API (HTTP and WebSocket),
  `frame-ancestors 'none'`, `object-src 'none'`, `base-uri 'self'`, `form-action 'self'`, and
  `upgrade-insecure-requests` when the API is on HTTPS. No `'unsafe-inline'` and no
  `'unsafe-eval'` in production (`next dev` gets both for its tooling).
- The root layout waits for the request (`connection()`), so every page renders per request.
- `next.config.ts` adds the headers that are the same everywhere (`X-Frame-Options: DENY`,
  `nosniff`, `Referrer-Policy: no-referrer`, `Cross-Origin-Opener-Policy`, a
  `Permissions-Policy` that turns off camera, microphone, location, payment and USB) and drops
  `X-Powered-By`.
- Lint forbids `dangerouslySetInnerHTML` (`react/no-danger`), the one way around React's
  escaping.

## Consequences
- Verified by planting payloads in the real `/login` response: an injected `<script>`, an
  `onload=` handler, a script from another origin and `eval` were all blocked, while a script
  carrying the page's nonce ran and the app worked. Requests to other origins are blocked by
  `connect-src`, so injected code could not send data out either.
- Pages are no longer prerendered (ADR 0018 said every route was static). Each page is a small
  shell whose data loads in the browser, so rendering it per request costs little; client-side
  navigation is unchanged.
- The nonce comes from `crypto.getRandomValues`, so it cannot be predicted. It is never
  stored or reused.
- A new origin the dashboard must reach (a CDN, a font host) has to be added to the policy, and
  the unit tests in `src/lib/security-headers.test.ts` show the whole policy at a glance.
