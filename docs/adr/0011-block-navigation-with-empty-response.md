# 0011: Block off-site navigation with an empty response, not an abort

**Status:** Accepted, 2026-12-05

## Context
Guardrail layer 2 (agent-design §11) stops the browser from leaving the tested origin or
reaching payment providers, whatever the page does (links, redirects, scripts). Playwright
can abort such a request. Aborting a main-frame navigation leaves the tab on Chrome's error
page (`chrome-error://chromewebdata/`). The agent then observes an error page that is not
part of the site, and the detectors may report it as a bug.

## Decision
- Cross-origin **main-frame navigations** are answered with `route.fulfill(status=204)`.
  A 204 response makes the browser keep the current page, as if nothing happened.
- Sub-resources from payment hosts are aborted (nothing is displayed for them).
- Every blocked request is recorded in the step's evidence (`blocked`), and new tabs are
  closed and recorded the same way.

## Consequences
- After a blocked navigation the agent is still on a real page of the site and can go on.
- Blocking is visible in the step log, so a reviewer can see that a guardrail fired.
- Tests cover both layers: an off-site link, a scripted redirect, a payment host and a
  pop-up window all leave the browser on the tested origin.
