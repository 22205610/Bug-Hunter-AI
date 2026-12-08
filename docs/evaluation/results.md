# Evaluation results (FR-33, US-29, NFR-19)

**Does the AI find more bugs than random clicking?** Yes. On the demo shop, the agent with
Gemini 3.5 Flash-Lite found **66%** of the 20 planted bugs per run, and **76%** of the holdout
bugs. A random-click baseline using the same detectors found **40%**. All 134 bug reports of
the AI runs were real (**precision 100%**), and neither configuration reported anything on the
clean shop.

**Is NFR-19 met (recall ≥ 70%, precision ≥ 70%)?** Precision yes, recall **not quite**: 66%
(68% over the 9 runs that completed) is up from 48% before Phase 8 (ADR 0020), 2 to 4 points
short. See [What is still missed](#what-is-still-missed).

**Caveat:** 1 of the 10 AI runs stopped after 11 steps on an HTTP 503 from Gemini ("high
demand"). It is scored on the 10 bugs it found before stopping (50%), which pulls the mean
down from 68% to 66%.

## Setup

- **Commit:** `2869540` (prompt version 3). **Ground truth:** `demo-site/planted_bugs.json`
  1.1.0. 20 planted bugs, 5 of them holdout bugs (CON-4, NET-4, PERF-3, VIS-4, VAL-4), not
  seen while building the checks (risk R-13).
- **Runs:** 10 per configuration on the buggy shop (`DEMO_BUGS=all`), 2 on the clean shop
  (`DEMO_BUGS=none`), 30 steps and at most 5 minutes each, seed 1.
- **Configurations:**
  - `ai`: Gemini chooses the actions; deterministic detectors and the logic judge.
  - `random`: random clicks and edge-case values; deterministic detectors only.
- **LLM:** Gemini 3.5 Flash-Lite, free tier, paced to 14 requests per minute, no fallback.
- **Raw data:** [`2026-12-08-gemini/`](2026-12-08-gemini/). Open `summary.html` for the charts.
- **Shops:** both run from the current code. Earlier evaluations used shop processes started
  before the sign-in page existed (ADR 0017). Phase 8's first check run found that out: the
  old shop linked to `/login` but answered 404.

To reproduce, start both shops as in the [README](../../README.md#measure-the-agent-evaluation)
and run from the repository root (the shops listen on 8080 and 8081). First check with
`lsof -iTCP:8080` that no older shop process holds the port:

```bash
.venv/bin/bughunter evaluate --target http://127.0.0.1:8080 --config ai --config random \
    --runs 10 --steps 30 --minutes 5 --seed 1 \
    --clean-target http://127.0.0.1:8081 --clean-runs 2 --provider gemini --fallback none
```

## Results

| Measure | AI, Phase 8 final (`2869540`) | AI, first Phase 8 run (`823355a`) | AI, before (`f9177b2`) | Random | Target |
| --- | ---: | ---: | ---: | ---: | --- |
| Recall, mean per run | **66%** | 63% (5 runs) | 48% | 40% | NFR-19: ≥ 70% ❌ |
| Recall on bugs known while tuning | 63% | 65% | 51% | 40% | |
| Recall on holdout bugs | **76%** | 56% | 42% | 38% | |
| Precision | **100%** (134/134) | 100% | 99% | 100% | NFR-19: ≥ 70% ✅ |
| False positives per run | 0.0 | 0.0 | 0.1 | 0.0 | |
| False alarms per clean-shop run | **0** | not measured | 0 | 0 | |
| Recall standard deviation | 9 pp | 9 pp | 7 pp | 6 pp | NFR-7: ≤ 15 pp ✅ |
| Mean time per run | 174 s | 218 s | 130 s | 44 s | |
| Runs within 5 minutes | **100%** | 100% | 100% | 100% | NFR-1 ✅ |
| LLM calls per run | 31.0 | 31.6 | 29.4 | 0 | |
| Runs stopped by the LLM provider | 1 of 10 | 5 of 10 | 0 | — | |

Recall per AI run: 80%, 70%, 70%, 70%, 55%, 60%, 50% (stopped by Gemini), 70%, 70%, 70%.

Recall per category:

| | Console | Network | Performance | Visual | Validation |
| --- | ---: | ---: | ---: | ---: | ---: |
| AI, Phase 8 final | 50% | **78%** | **97%** | **85%** | 38% |
| AI, before | 42% | 50% | 100% | 62% | 10% |
| Random | 32% | 52% | 73% | 57% | 0% |

## What Phase 8 changed (ADR 0020)

| Finding in the Phase 7 traces | Change | Effect (completed runs) |
| --- | --- | --- |
| Forms filled one field per step, with valid values | `fill` action: a whole form in one step; prompt v2 asks for one valid submission, then one edge case at a time | Forms are sent in 1 step instead of 4 |
| Submit in a `textarea` pressed Enter, which only adds a line | Submit uses the form's button or `requestSubmit()` | CON-4 (holdout) 0% → 60%; VAL-3 found again |
| Some pages and forms never reached | Step prompt lists unvisited pages and forms not yet tested with an edge case | NET-3 0% → 100%; NET-4 0% → 20% |
| Judge called escaped text "reflected XSS" | Judge findings claiming injection are dropped | 0 false positives |
| "Message" was classed as a number field ("age") | Whole-word hints | Valid messages no longer count as edge cases |

## What is still missed

- **Sign-up edge cases:** VAL-1 (invalid e-mail, 0%) and VAL-4 (passwords that differ,
  holdout, 20%). In the traces, the agent tries `not-an-email` on the newsletter or sign-in
  form first, where the browser refuses it, and then sends sign-up only with valid values. A
  next step would be to treat each form's e-mail field separately in the coverage list.
- **Buttons the AI does not try:** CON-2 (wishlist button) 0%, while random clicking hits it in
  30% of runs.
- **Rare paths:** CON-3 (coupon, 20%), NET-3 (product without reviews, 20%) and VAL-3 (long
  contact message, 10%).
- **Multi-step flows now work:** prompt v3 (refusal notes in the history, valid values first
  for one-field forms) took VAL-2, a negative cart quantity, from 0% to 90%.
- **Real sites:** a first measured test on a site the agent was never tuned for gave 1 real
  bug in 8 reports, and three fixes to Bug Hunter; see
  [External site: LinePlan](#external-site-lineplan).

## External site: LinePlan

A first measured test on a site the agent was never tuned for: LinePlan
(https://lineplan-eta.vercel.app), a production-planning app by one of the developers, tested
with the owner's permission on its public demo (`/demo`, sample data, changes not saved).
There is no list of planted bugs, so only precision can be measured: every report was
checked by hand against the page.

| Runs (2026-12-08) | Steps | Reports | Real | Verdict |
| --- | ---: | ---: | ---: | --- |
| Ollama gemma3:4b, 3 runs before the fix below | 3–10 | 0 | — | All 3 stopped: the prompt exceeded Ollama's 4,096-token context |
| Ollama gemma3:4b, 3 runs, 10 min each | 17–20 | 3 | 0 | 2 logic-judge reports (a search box "accepts" long and empty text: normal behaviour); 1 slow home page (3.5 s) that did not reproduce in 5 reloads (0.5–1.4 s) |
| Gemini 3.5 Flash-Lite, 1 run, 5 min | 29 | 5 | 1 | Real: a label cut off on the Quality page ("produced − defective + seco…"). 4 text-overlap reports were text hidden by its box (a truncated label, scrolled-away table columns) |

Precision on this site: **1 of 8 reports (13%)**, against 100% on the demo shop. The external
test did what it was for: it found three faults in Bug Hunter that the demo shop could not
show, all fixed the same day:

| Fault in Bug Hunter | Fix |
| --- | --- |
| Ollama's default context (4,096 tokens) is too small for a page with many elements | The agent asks for 8,192 tokens (`OLLAMA_NUM_CTX`) |
| The overlap check counted text hidden by an `overflow` box | Text boxes are cut to the visible area first (`layout.js`); the 4 false reports are gone, the real cut-off label remains |
| The contrast check misread modern CSS colours (`oklab`, `oklch`) and gave false alarms (first LinePlan run, 2026-12-07) | Colours are converted by drawing them (`caa23dd`) |

Still open: with the small local model, the logic judge calls ordinary search behaviour
"invalid input". Gemini's judge reported nothing of that kind. With Ollama on a real site,
`--no-judges` avoids it; on the demo shop, the judge finds VAL-2 to VAL-5. After the fixes, a
re-check of the reported pages leaves only the real bug; a new set of runs would measure it.

## Earlier measurements

| Date | Commit | LLM | Runs | AI recall | Random recall | AI time/run | Note |
| --- | --- | --- | ---: | ---: | ---: | ---: | --- |
| 2026-12-06 | `ceacbce` | Ollama gemma3:4b (local) | 3 | 45% | 38% | 782 s | Before the validation fix (ADR 0013): 3 false positives |
| 2026-12-06 | `f9177b2` | Gemini 3.5 Flash-Lite | 10 | 48% | 40% | 130 s | Phase 7 baseline ([data](2026-12-06-gemini/)); 1 false positive (judge "XSS") |
| 2026-12-07 | uncommitted | Gemini 3.5 Flash-Lite | 5 | 61% | — | 180 s | Phase 8 check, old shop (1 false positive per run: its `/login` link); 1 run stopped (503) |
| 2026-12-07 | `823355a` | Gemini 3.5 Flash-Lite | 10 (5 completed) | 63% | 40% | 218 s | First Phase 8 run ([data](2026-12-07-gemini/)); quota ran out; 47% over all 10 runs |
| 2026-12-08 | `2869540` | Gemini 3.5 Flash-Lite | 10 (9 completed) | 66% | 40% | 174 s | This report (prompt v3) |

On the development laptop (8 GB RAM), the local model is about 6× slower and does not meet
NFR-1. Longer evaluations with it hit three problems, all fixed:

| Problem | Fix |
| --- | --- |
| Ollama's prompt cache filled memory | The README's Ollama section |
| Runaway answers | Output cap (`5618625`) |
| Gemini's free-tier quota was exceeded | Request pacing (`f9177b2`) |

Pacing does not help once the daily quota is used up: plan at most one full evaluation per
day on the free tier, and do not run a check evaluation on the same day.
