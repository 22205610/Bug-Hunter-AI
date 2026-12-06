# 0017: The agent logs in with placeholders; the password never reaches the LLM

**Status:** Accepted, 2026-12-06

## Context
A project can store a test login for its site, encrypted at rest (FR-5, NFR-8). For the agent
to test pages behind that login, something must type the username and password into the
site's login form. The agent decides what to type by asking an LLM, which may be a hosted
service (Gemini). Sending it the password would hand a secret to a third party and put it in
every prompt, screenshot description and stored step that repeats what was typed.

Options:
- **Give the LLM the values.** Simplest, and it leaks the password to the provider and into
  stored steps, events and reports.
- **A scripted login before the run** (configure the login URL and field selectors per
  project). Reliable on one site, but every project needs extra setup, and a selector breaks
  when the site changes.
- **Placeholders.** The LLM is told that a login exists and types `{{username}}` and
  `{{password}}`; the browser types the real values. It finds the login form the same way it
  finds every other form.

## Decision
Placeholders, with these rules:
- **Substitution at the last moment.** The executor replaces a typed text by the real value
  only when the whole text is exactly one placeholder (`Credentials.resolve`). Nothing else
  in the agent holds the real values: the action, the history and the step record keep the
  placeholder.
- **Guard rules** (layer 1, before the action runs): `{{password}}` only into an
  `input type=password`; `{{username}}` never into one; placeholders only as the whole text,
  only on the project's origin, and only when the project has a saved login.
- **Prompt.** A line in the system prompt explains the placeholders, and every step prompt
  reminds the model to sign in until it has typed `{{password}}`: in the first end-to-end run,
  told only once, Gemini explored for 11 steps and finished without signing in; with the
  reminder it signed in at steps 3 and 4. Both appear only in runs with a login; without one
  the prompts are unchanged (same `PROMPT_VERSION`).
- **Redaction as a second layer.** A page can echo what was typed (the username in an input's
  value, a password in the address after a GET form, an error message). Every LLM request
  goes through `RedactingProvider`, every step, bug and status message through
  `RedactingSink`, and every worker log line through the log formatter; each replaces the
  real values, typed, URL-encoded or JSON-escaped, by their placeholders.
- **Decryption in the worker, per run.** The worker reads `project_credentials` when it claims
  the run and decrypts with `CREDENTIALS_KEY` (the backend's key). The values live only in
  memory for that run. If the project has a login the worker cannot decrypt (no key, invalid
  key, another key), the run fails with a clear message instead of testing logged out.
- **Demo shop.** `/login`, `/account` and sign-out with one test account,
  `shopper@example.com`; its password comes only from `DEMO_PASSWORD` (no password is in the
  code), so integration tests and Docker runs generate one.

## Consequences
- The LLM provider never receives the password; tests prove it end to end on the demo shop
  (agent and worker), including the stored rows, events and log lines.
- The agent finds and uses the login form on its own; no per-project login configuration.
- The deny-list still blocks "sign out", so a run stays logged in once it has signed in.
- **Residual risks.**
  - Screenshots are not changed. Browsers mask password fields, but a site that shows the
    password in clear text (a "show password" toggle, a page that prints it) would put it in
    a screenshot, which is stored and, for the visual judge, sent to the LLM.
  - Values shorter than 4 characters are not redacted, because they cannot be told apart
    from ordinary text; the substitution and guard rules still apply to them.
  - A login that needs more than a username and a password (a one-time code, a CAPTCHA) is
    not supported.
