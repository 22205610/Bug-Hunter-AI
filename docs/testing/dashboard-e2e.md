# Dashboard end-to-end, accessibility and keyboard tests

The dashboard's unit and component tests (`frontend/src/**/*.test.ts(x)`, vitest with a mock API)
check each part on its own. The tests here check the whole product in a real browser against the
real stack: dashboard, API, PostgreSQL, Redis, the worker with Chromium, and the demo shop. They
run in CI in the "Docker Compose smoke and end-to-end tests" job on every push.

## Running them

```bash
docker compose up -d --wait          # the whole stack
cd frontend && npm run e2e           # Playwright, Chromium, one test at a time
```

Runs started by the tests always use the **Ollama** provider, so nothing is sent to a hosted
model. In CI, `scripts/fake_ollama.py` answers in Ollama's place (the whole suite takes about a
minute). Locally, your own Ollama answers; a real model is slower (a 3-step run takes 1–3
minutes), so the run journey allows for that.

| Setting (environment) | Default | Meaning |
|---|---|---|
| `E2E_BASE_URL` | `http://localhost:3000` | The dashboard |
| `E2E_API_URL` | `http://localhost:8000` | The API (test set-up goes through it) |
| `E2E_TARGET_URL` | `http://demo-site:8080` | The site tested, as the worker reaches it |
| `E2E_MAX_STEPS` | `3` | Steps per run |
| `E2E_RUN_TIMEOUT_MS` | `240000` | How long one run may take |
| `E2E_A11Y_LOG` | unset | Set to print every axe finding, not only blocking ones |

Every test creates its own account (`e2e-…@example.com`), so tests do not depend on each
other. CI removes everything with the stack; on a long-lived local stack, delete those
accounts afterwards (their projects, runs and bugs go with them; screenshot folders under
`/data/screenshots/<run id>` in the backend container do not).

## What is covered

| Spec | Stories and requirements | What it proves |
|---|---|---|
| `e2e/auth.spec.ts` | US-1, US-2 | Register, sign out, signed-in pages refused afterwards, sign in; wrong password and taken address refused with a message |
| `e2e/projects.spec.ts` | US-3, US-4, US-5, US-6 | Create (with a URL check), edit, confirm permission, save a site login whose password never reaches the page or the API, remove it, delete; another user's project and run are "not found" |
| `e2e/runs.spec.ts` | US-6..9, US-23..27, NFR-20 | Run form defaults and the permission check; a run started from the form is followed live (steps, screenshot) to its end; results match the API, a review is saved and counts in the precision; the bug page; HTML and PDF reports contain every bug; a second run is compared (new, fixed, still there, checked against fingerprints); screenshots deleted, bugs kept; a run is cancelled |
| `e2e/keyboard.spec.ts` | NFR-16 | Register, create a project, confirm permission, choose the model, start and cancel a run with the keyboard alone; the skip link works; focus is visible on links, fields, check boxes and buttons |
| `e2e/a11y.spec.ts` | NFR-16 | The axe gate fails on a planted problem (so a pass means something); lists and pages with content |

## Accessibility (NFR-16)

`expectAccessible()` in `e2e/support.ts` runs axe-core with the WCAG 2.0/2.1 A and AA rules on
the page as the user sees it at that moment, and fails the test on any **serious** or
**critical** finding. It is called on 16 page states across the specs: sign-in (also with an
error), registration, the empty and the filled project list, the new-project form (also with
an error), a project (new, with a saved login, with run history), the run form, a run during
and after the run, a cancelled run, a bug page, and a "not found" page.

Result on 2026-12-07: **no findings of any impact** on those pages (not only no serious ones).
The planted-problem test confirms the gate catches an unlabelled field and an image without
a text alternative.

Known and accepted:

- After a page change inside the app, the skip link is the second Tab stop rather than the
  first: Next keeps the previous page hidden in the document, and the browser's Tab starting
  point can still be in it. The test accepts it within the first three.
- For the same reason two `main` elements with `id="main"` can be in the document, one of them
  hidden. The skip link reaches the visible one (tested); WCAG 2.2 no longer has the parsing
  criterion that flagged duplicate IDs.

What automated checks cannot judge (contrast in every hover state, how understandable the
texts are, screen-reader flow) is part of the usability test below.

## Usability test (NFR-15) — manual, to do

NFR-15: 3 of 3 first-time users start a run in at most 3 minutes without reading
documentation. This needs people, so it is a protocol, not a script.

1. Participants: three people who have not seen Bug Hunter. Record nothing that identifies
   them beyond a number (P1–P3).
2. Set-up: the compose stack with the demo shop; a fresh browser window on
   `http://localhost:3000`; nothing else open.
3. Task, read aloud once: "Find bugs on the demo shop at http://demo-site:8080 with this tool."
   No other help. Start a timer at the first click.
4. Success: a run reaches "Running" within 3 minutes. Note the time, every hesitation longer
   than about 10 seconds, and every wrong turn.
5. Afterwards: ask what was unclear. Fix what two or more stumbled on, then test again.

Results are recorded in `docs/evaluation/` with the date.
