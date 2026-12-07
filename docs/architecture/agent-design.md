# Agent Design: Bug Hunter

The agent is a Python library (`bughunter_agent`) with no database or web-framework
dependency (ADR 0007). The worker, the CLI script and the evaluation harness all drive the same
`AgentLoop`. This document is the contract for Phase 4.

Contents: [1 Loop overview](#1-loop-overview) · [2 Run lifecycle](#2-run-lifecycle) ·
[3 Step state machine](#3-step-state-machine) · [4 Observation](#4-observation) ·
[5 Actions and validation](#5-actions-and-validation) ·
[6 Edge-case input catalogue](#6-edge-case-input-catalogue) · [7 Prompts](#7-prompts) ·
[8 Interfaces](#8-interfaces) · [9 Detection, severity and deduplication](#9-detection-severity-and-deduplication) ·
[10 Performance budget](#10-performance-budget) · [11 Guardrails](#11-guardrails) ·
[12 LLM resilience](#12-llm-resilience) · [13 Configuration](#13-configuration)

## 1. Loop overview

**Observe → Think → Act → Check**, repeated until the LLM says `finish`, a limit is reached or the
run is cancelled. Two principles:

1. **Deterministic first, LLM where it adds value** (ADR 0008). Console errors, HTTP errors,
   broken links and slow pages are detected by code, which is cheap, exact and has no false
   positives. The LLM is used for *deciding what to explore* and for *judging* things code
   cannot (visual layout; whether an invalid input was wrongly accepted).
2. **Nothing inside a step can kill the run.** Every failure becomes a recorded step outcome
   (NFR-5).

## 2. Run lifecycle

```mermaid
stateDiagram-v2
    [*] --> queued: POST /runs (consent ok)
    queued --> running: worker picks job
    queued --> cancelled: cancel before start
    running --> completed: LLM "finish" or max steps reached
    running --> timed_out: max duration reached
    running --> cancelled: cancel (≤ 10 s)
    running --> failed: fatal error
    completed --> [*]
    timed_out --> [*]
    cancelled --> [*]
    failed --> [*]
```

*Fatal error* means all LLM providers are down, the browser cannot start, or the worker was lost.
Terminal states are final. In every terminal state the steps and bugs recorded so far are
kept. A run left in `running` by a crashed worker is marked `failed` by a recovery job after
60 s without a heartbeat (NFR-6).

## 3. Step state machine

```mermaid
stateDiagram-v2
    [*] --> CheckLimits
    CheckLimits --> Finish: max steps / time / cancel
    CheckLimits --> Observe
    Observe --> Think: observation ok
    Observe --> Recover: page crashed / timeout
    Think --> Validate: LLM answered
    Think --> Finish: all providers failed (run = failed)
    Validate --> Guard: valid action
    Validate --> Repair: invalid (attempt < 3)
    Repair --> Think: re-prompt with errors
    Validate --> Fallback: invalid 3 times
    Fallback --> Guard: safe action (back / scroll / unvisited link)
    Guard --> Act: allowed
    Guard --> Record: blocked (outcome = blocked)
    Act --> Check: executed (success or failed)
    Check --> Record: detectors ran
    Recover --> Record: outcome = failed, reload base URL
    Record --> CheckLimits: emit step.completed (+ bug.found)
    Think --> Finish: action = finish
    Finish --> [*]
```

| State | What happens | Bounded by |
|---|---|---|
| CheckLimits | Steps < max_steps, elapsed < max_duration, cancel flag not set | — |
| Observe | Wait for load state, screenshot (JPEG q80, max 1280 px wide), extract elements (§4) | 15 s |
| Think | Build the prompt (§7), call the LLM chain (§12) | 30 s per call |
| Validate | Parse JSON, validate against `action.schema.json`, check that `element_id` exists in the observation | — |
| Repair | Re-prompt with the validation errors; counted in `invalid_llm_outputs` | 2 repairs |
| Fallback | Deterministic safe action: an unvisited same-domain link, else `scroll down`, else `back` | — |
| Guard | Rules in §11 | — |
| Act | Execute via Playwright with auto-waiting | 10 s |
| Check | Run enabled detectors on the evidence collected during Act (§9) | 5 s + LLM judge |
| Record | Persist the step through `EventSink`; aggregate bugs | — |

## 4. Observation

Schema: [observation.schema.json](schemas/observation.schema.json). Example:
[checkout-page.json](examples/observation/valid/checkout-page.json).

**Element extraction** runs one JavaScript function in the page and collects visible,
interactive elements: `a[href]`, `button`, `input`, `select`, `textarea`, `[role=button|link|tab|
menuitem|checkbox]`, `[onclick]`, `[contenteditable]`. Hidden or zero-size elements are dropped.
At most 150 elements are kept, in reading order, preferring those in the viewport.

**Stable element IDs** (ADR 0005): `e-` + the first 6 hex characters of
`sha1(role | tag | accessible name | input type | href path | form name)`. Duplicates on the same
page get `-2`, `-3`, … in document order. The same button keeps the same ID across steps and
reloads, so the LLM's history ("I clicked e-3fa2c1") stays meaningful. IDs are resolved back to
elements through a `data-bh-id` attribute set by the extraction script.

**Token budget:** the observation is sent as compact JSON (about 3–6 KB for a typical page) plus
one screenshot. History is limited to the last 8 steps (action + outcome + new URL).

## 5. Actions and validation

Schema: [action.schema.json](schemas/action.schema.json). Valid and invalid examples are in
[examples/action](examples/action/valid/) and are tested in CI.

| Action | Fields | Playwright |
|---|---|---|
| click | element_id | `locator.click()` |
| type | element_id, text, submit? | `locator.fill(text)`; if submit, the form's submit button (else `form.requestSubmit()`, else Enter outside a form) |
| fill | fields (1–20 of element_id + value), submit (default true) | each field set by kind (text: `fill`, select: `select_option`, checkbox/radio: `set_checked`), then the form submitted as for `type` (ADR 0020) |
| select | element_id, option | `locator.select_option(label=option)` |
| navigate | url (absolute same-domain or path) | `page.goto()` |
| back | — | `page.go_back()` |
| scroll | direction | `mouse.wheel(0, ±0.8·viewport)` |
| finish | — | ends the run as completed |

All actions carry `reasoning` (≤ 500 chars, shown in the live log) and optionally `test_intent`
(used in the evaluation to measure how often each technique finds bugs).

**Validation pipeline:** extract JSON (tolerating Markdown code fences) → `json.loads` → schema
validation → semantic checks (element exists and is enabled; `select.option` is one of the
element's options; navigate URL is same-domain; a `fill` names each field once, all in one
form, with select values from the options and "true"/"false" for check boxes). Any failure produces a list of error messages
for the repair prompt.

## 6. Edge-case input catalogue

Given to the LLM in the system prompt, so it can pick appropriate inputs for each field (FR-15).
The agent also records which class an input belongs to, for validation detection.

| Field kind (detected from type, name, label) | Inputs to try |
|---|---|
| Number / age / quantity / price | `-1`, `0`, `1`, `999999999`, `1.5`, `1e309`, `abc` |
| Text / name | empty, single space, 5,000× `A`, `Ünïcødé 名前 🐞`, `<script>alert(1)</script>`, `' OR '1'='1` |
| Email | `user@example.com`, `not-an-email`, `a@b`, `@example.com`, 300-character local part |
| Date | `2024-02-30`, `1900-01-01`, `9999-12-31`, `31/31/2031` |
| Password | empty, `a`, 200 characters, only spaces |
| Phone | `abc`, `+`, 40 digits |
| URL | `javascript:alert(1)`, `http://`, `not a url` |
| Select / checkbox | each option; submit without choosing |
| Any required field | leave empty and submit |

The script- and SQL-like strings test whether the app *handles* them (escaping, validation). They
are harmless markers, not exploits, and only run against sites the user may test.

## 7. Prompts

Prompts are versioned files in `agent/bughunter_agent/prompts/` (Phase 4), with a
`PROMPT_VERSION` stored in each run's config for reproducible evaluation.

**System prompt (planner), outline:**
```text
You are an expert exploratory QA tester. Your goal is to find bugs on the website at {base_url}.
Explore systematically: visit every page and every form; on forms, try the edge-case inputs below;
avoid repeating actions that are already in the history.
{focus_instruction}
{login_instruction}   (only when the project has a saved login, ADR 0017)
Rules:
- Only use element IDs from the current observation.
- Stay on {origin}. Never submit payment forms. Never use: {deny_list}.
- Use "finish" only when everything reachable has been tested.
Edge-case inputs: {catalogue}
Reply with exactly one JSON object matching this schema, and nothing else: {action_schema}
```

**Step prompt:** current observation JSON, the screenshot (image part), the last 8 steps as a
compact list, bugs already found (titles only, to avoid re-reporting), and the steps and time left.
Since prompt v2 (ADR 0020) it also lists up to 15 pages linked anywhere on the site but not visited
yet, and up to 8 forms not yet sent with an edge case, so the model spreads its steps over the
site. Since v3, a step whose submission was refused carries a note in the history ("not sent" when
the browser stopped it, "refused" when the page did).
In a run with a saved login it also reminds the model to sign in, until it has typed
`{{password}}` (ADR 0017).

**Repair prompt:** `Your previous reply was invalid: {errors}. Reply again with one JSON object
matching the schema.`

**Visual judge prompt** (FR-22; only when the page or DOM hash is new): `Look at this screenshot of
{url}. Report only clear visual defects (overlapping or cut-off elements, broken images,
unreadable text, broken layout). Do not report design preferences. Reply as JSON:
{findings_schema}.` Findings below confidence 0.6 are discarded.

**Logic judge prompt** (FR-23; only after a form submit with an edge-case input): input values
and their classes, field constraints, the page text and messages after submission, plus the HTTP
status. It asks: "Did the application accept clearly invalid input without an error message?"
The answer uses the same findings schema. Since ADR 0020, findings that claim an injection or XSS
problem, and findings blamed on script-like or SQL-like input, are dropped: the judge sees only
text, so it cannot tell escaped markup from markup that ran.

Every LLM call requests JSON output (`response_mime_type`/`responseSchema` for Gemini,
`format` for Ollama) and uses temperature 0.2 for planning and 0 for judging.

## 8. Interfaces

Python protocols the Phase 4 code implements (names are binding; details may grow).

```python
class LLMProvider(Protocol):
    name: str

    async def complete(self, request: LLMRequest) -> LLMResponse: ...

    # LLMRequest: system, messages, images (PNG/JPEG bytes), json_schema, temperature, timeout_s
    # LLMResponse: text, latency_ms, input_tokens, output_tokens, provider
    # Raises RateLimitError(retry_after), ProviderUnavailableError, ProviderTimeoutError


class Detector(Protocol):
    name: str
    category: BugCategory

    async def on_step(self, ctx: StepContext) -> list[Finding]: ...
    async def on_run_end(self, ctx: RunContext) -> list[Finding]: ...

    # StepContext: observation before/after, action, outcome, console messages, page errors,
    # network responses/failures, timings, screenshot, an LLM judge client, run config


class EventSink(Protocol):
    async def step_completed(self, step: StepRecord) -> None: ...
    async def bug_found(self, bug: BugRecord, is_new: bool) -> None: ...
    async def run_status(self, status: RunStatus, message: str | None = None) -> None: ...


class CancelToken(Protocol):
    async def is_cancelled(self) -> bool: ...
```

Detectors are registered in a dictionary keyed by category; the run config's `detectors` list
selects them. Adding a detector means adding a class and a registry entry, with no change to the
loop (NFR-12).

## 9. Detection, severity and deduplication

| Detector | Category | Evidence collected during Act | Reports when | Severity rule |
|---|---|---|---|---|
| ConsoleErrorDetector | console | `console` (type=error), `pageerror` | Any uncaught exception or console error from the target origin | Uncaught exception: **high**; console.error: **medium** |
| NetworkErrorDetector | network | `response`, `requestfailed` | Status ≥ 400 or failed request to the target origin (document, xhr, fetch) | Document 5xx: **critical**; XHR 5xx: **high**; 404 page or broken link: **medium**; other 4xx: **low** |
| BrokenLinkDetector | network | Same-domain `href`s seen in observations | HEAD (fallback GET) returns ≥ 400, checked once per URL at run end | **medium** |
| PerformanceDetector | performance | Navigation timing (`loadEventEnd`), slow responses | Load > 3 s (configurable) or navigation timeout (15 s) | Timeout: **high**; > 2× threshold: **medium**; else **low** |
| LayoutDetector | visual | In-page checks during Observe (`layout.js`, new page state only) | Broken image; text drawn over unrelated text (> 25% of the smaller box); text cut off by `overflow`/ellipsis; text contrast < 1.3:1 (ADR 0012) | Unreadable text: **high**; broken image, overlap: **medium**; cut off: **low** |
| VisualDetector (opt-in) | visual | Screenshot (new page/DOM hash only) | LLM finding with confidence ≥ 0.6, only with `visual_judge` on | LLM proposes; capped at **high** |
| ValidationDetector | validation | Typed inputs + classes, response after submit | (a) 5xx or JS error right after an edge-case submit, or (b) logic judge says invalid input was accepted, unless the page visibly rejected it: the browser marks the field invalid or an error message names it (ADR 0013) | (a) **high**; (b) LLM proposes, capped at **high**, at least **medium** if the input was clearly invalid |

**Critical** is reserved for deterministic evidence (server error on a page load); LLM-judged
bugs are never critical, which limits the damage of a hallucinated finding (FR-26).

**Fingerprint** (FR-25): `sha1(category | normalised path | signature)`.
- Normalised path: the URL path with numbers, UUIDs and hashes replaced by `:id`; no query or
  fragment.
- Signature: console → message with numbers and URLs stripped, plus the source file name;
  network → method + normalised request path + status class (4xx/5xx); performance → "slow" or
  "timeout"; visual → finding title lower-cased with stop-words removed; validation → field
  label + input class.

A finding whose fingerprint already exists in the run increments `occurrences`. The bug keeps its
first screenshot and reproduction steps.

**Reproduction steps** are generated from the action history up to the bug's step, starting
from the base URL, for example: "1. Open http://demo-site:8080/ 2. Click 'Add to cart'
(e-3fa2c1) 3. Type '-5' into 'Quantity' and submit".

## 10. Performance budget

NFR-1 requires 30 steps in ≤ 5 min, which is **≤ 10 s per step** on average.

| Part | Budget | Note |
|---|---|---|
| Observe (load wait, screenshot, extract) | 1.5 s | |
| Think (planner LLM call) | 5 s | Measured: gemma3:4b ≈ 4.9 s warm on an M1 |
| Act | 1.5 s | Includes waiting until no request has been in flight for 0.3 s (max 3 s) |
| Check (deterministic) | 0.2 s | |
| Visual judge | 5 s, on about 30% of steps | Opt-in (ADR 0012); only for new pages (DOM hash cache) |
| Logic judge | 5 s, on about 15% of steps | Only after an edge-case form submit |
| **Average** | **≈ 9.2 s** | Tight. Mitigations: run judges concurrently with the next Think; skip judges when < 20% of the time is left |

**Measured on 2026-12-05** (gemma3:4b through Ollama, MacBook with 8 GB RAM, 15 steps on the demo
shop): about **20 s per step**, almost all of it the planner call with a screenshot, and about
**34 s** on steps where the visual judge also ran. NFR-1 is therefore not met with this local
model on this machine. Gemini is expected to be several times faster; measuring it, and
planner calls with a smaller or no screenshot, is part of the Phase 4 evaluation.

## 11. Guardrails

Two independent layers, so one bug in either layer is not enough to escape (NFR-11):

| Rule | Layer 1: action check (before Act) | Layer 2: browser level (Playwright) |
|---|---|---|
| Domain lock | `navigate` URL and the clicked link's `href` must have the base URL's origin | `page.route("**/*")` aborts *navigation* requests to other origins; sub-resources (CDN scripts, images) are allowed |
| No payments | `type`/`click`/submit inside a form with `is_payment = true` is blocked | Requests to known payment hosts (Stripe, PayPal, …) are aborted |
| Deny-list | Elements whose label matches the deny-list regex (default: `delete account|remove account|close account|unsubscribe|log ?out|sign ?out`) are not clicked | — |
| No downloads or uploads | Not part of the action space | `accept_downloads=False`; file choosers are dismissed |
| Dialogs | — | `alert`/`confirm`/`prompt` are accepted and logged (they can reveal bugs) |
| Limits | Step counter, wall clock and cancel token checked before each step | Per-action and navigation timeouts |
| Saved login (ADR 0017) | `{{password}}` only into a password field, `{{username}}` never into one; only as the whole text, on the target origin, and only if the project has a login | — |

Blocked actions are recorded with outcome `blocked` and the reason, and are shown to the LLM in
the history so it does not retry them.

**Saved login (FR-5, ADR 0017).** When the project has a saved login, the system prompt tells
the model to sign in by typing `{{username}}` and `{{password}}`. The executor types the real
value only at that moment. Every LLM request (`RedactingProvider`), every step, bug and status
(`RedactingSink`) and every worker log line pass through a redactor that turns the real values
(typed, URL-encoded or JSON-escaped) back into placeholders, so a page that echoes them does not
leak them either. The LLM never receives the password.

## 12. LLM resilience

```mermaid
flowchart LR
    call["complete(request)"] --> p1{"primary<br/>(e.g. Gemini)"}
    p1 -->|ok| done["response"]
    p1 -->|"429 / 5xx / timeout"| retry["retry with backoff<br/>1 s, 2 s, 4 s (+jitter)<br/>honour Retry-After"]
    retry -->|ok| done
    retry -->|"3 tries failed"| p2{"fallback<br/>(e.g. Ollama)"}
    p2 -->|ok| done
    p2 -->|"failed"| fail["ProviderChainError<br/>run = failed, partial results kept"]
```

- Retries: max 3 attempts per provider, exponential backoff (base 1 s, factor 2, max 20 s) with
  full jitter; `Retry-After` takes precedence when present.
- Non-retryable errors (400 bad request, 401/403 invalid key) skip straight to the fallback.
- A circuit breaker skips a provider for 60 s after it fails 3 calls in a row, so a dead Gemini
  quota does not cost 7 s on every step.
- Every switch is logged and counted in `llm_fallbacks`.
- Output is capped: 512 tokens for an action, 768 for a judge answer (Ollama `num_predict`).
  - Why: gemma3:4b sometimes repeated itself inside the JSON until the context was full. One
    step took 2,192 tokens and 2 min 50 s, so the run timed out and failed. In the same
    measurements, 99% of 663 real answers had at most 237 tokens.
  - A cut-off answer is invalid JSON and goes through repair and fallback.
  - The cap is not passed to Gemini yet: Gemini's thinking models count thinking tokens against
    `maxOutputTokens`.
- A 5xx error keeps the server's error text, so a provider fault can be diagnosed afterwards.
- A looping answer is a bad answer, not an outage. Ollama stops a model that repeats itself
  with `HTTP 500: prediction aborted, token repeat limit reached`; the earlier unexplained
  500s were this.
  - Retrying the same prompt loops again, and twice it failed a run that way.
  - It is now `DegenerateOutputError`: it is not retried, does not count towards the circuit
    breaker, and goes to the repair step with a different prompt (planner) or counts as an
    invalid answer (judge).
- Gemini requests are paced client-side: at most `GEMINI_RPM` per minute, 14 by default.
  - Why: the free tier allows 15 per minute per model. With Gemini the agent takes about
    3.7 s per step, which is faster than the quota. Without pacing, a run hit HTTP 429
    within 77 s, and the circuit breaker then failed the next runs.
  - A 30-step scan stays under 5 minutes (measured: 28 steps in 103 s).
  - `GEMINI_RPM=0` turns the pacing off, for paid keys.

## 13. Configuration

| Setting | Default | Source |
|---|---|---|
| max_steps / max_duration_s | 30 / 300 | RunConfig (FR-7) |
| llm_provider / LLM_FALLBACK_PROVIDERS | gemini / ollama | RunConfig / env |
| OLLAMA_MODEL / GEMINI_MODEL | gemma3:4b / (vision-capable free-tier model) | env |
| detectors | all five | RunConfig |
| visual_judge / logic_judge | off / on | RunConfig (ADR 0012) |
| slow_page_threshold_ms / navigation_timeout_ms / action_timeout_ms | 3000 / 15000 / 10000 | env |
| visual_confidence_threshold | 0.6 | env |
| history_window / max_elements | 8 / 150 | env |
| deny_list_regex | see §11 | env |
| PROMPT_VERSION | 1 | code; stored in each run's config |
| credentials | none | the project's saved login, decrypted by the worker for the run (ADR 0017) |

## 14. Evaluation

`bughunter evaluate` (`harness.py`, FR-33, US-29) runs each configuration N times against the
demo shop with its bugs on and, optionally, against the clean shop. It keeps every run's full
report and scores it against `demo-site/planted_bugs.json` (`evaluation.py`).

| Configuration | Chooses actions | Judges |
| --- | --- | --- |
| ai | the LLM | logic judge |
| ai-visual | the LLM | logic and visual judges |
| ai-no-judges | the LLM | none |
| random | `RandomProvider`: a random usable element, a random catalogue value (submitted half the time), 5% back, 5% scroll; seeded per run | none |

The random baseline goes through the same loop, guardrails and detectors as the agent and
never touches payment fields. The difference between `ai` and `random` therefore measures
what the model's choices add.

A report matches a planted bug when its category is listed, one of its paths matches
`path_regex` and, when keywords are given, one appears in its title or description. A report
that matches nothing is a false positive; every report on the clean shop is one.

Runs that fail are handled by when they fail:

- **Before the first step** (no browser, no LLM): the run is retried twice. If it still fails,
  it is counted as failed and left out of the scores, since it measures the environment.
- **Part-way:** the run is scored on what it found until then, which can only lower its
  numbers. It is also counted as failed.

`--rescore DIR` re-applies the current rules to a finished evaluation.

Outputs:

- `results.json` (all numbers);
- `summary.md`;
- `summary.html`, with inline SVG charts, a table view under each chart, and no scripts.

The outputs are rewritten after every run.
