# Evaluation results (FR-33, US-29, NFR-19)

**Does the AI find more bugs than random clicking?** Yes. On the demo shop, the agent with
Gemini 3.5 Flash-Lite found **63%** of the 20 planted bugs per completed run, and **56%** of the
holdout bugs. A random-click baseline using the same detectors found **40%**. All 64 bug
reports of those runs were real (**precision 100%**).

**Is NFR-19 met (recall ≥ 70%, precision ≥ 70%)?** Precision yes, recall **not yet**: 63% is
up from 48% before Phase 8 (ADR 0020), but 7 points short. See [What is still missed](#what-is-still-missed).

**Caveat:** Gemini's free tier ran out during the final evaluation. 5 of the 10 AI runs on the
buggy shop and both AI runs on the clean shop stopped early with HTTP 503 ("high demand") or
429 ("rate limited"). The figures above are from the 5 runs that completed. Over all 10 runs,
the stopped ones included, recall is 47%. A repeat with a working quota is needed to confirm
the result.

## Setup

- **Commit:** `823355a` (prompt version 2). **Ground truth:** `demo-site/planted_bugs.json`
  1.1.0. 20 planted bugs, 5 of them holdout bugs (CON-4, NET-4, PERF-3, VIS-4, VAL-4), not
  seen while building the checks (risk R-13).
- **Runs:** 10 per configuration on the buggy shop (`DEMO_BUGS=all`), 2 on the clean shop
  (`DEMO_BUGS=none`), 30 steps and at most 5 minutes each, seed 1.
- **Configurations:**
  - `ai`: Gemini chooses the actions; deterministic detectors and the logic judge.
  - `random`: random clicks and edge-case values; deterministic detectors only.
- **LLM:** Gemini 3.5 Flash-Lite, free tier, paced to 14 requests per minute, no fallback.
- **Raw data:** [`2026-12-07-gemini/`](2026-12-07-gemini/). Open `summary.html` for the charts.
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

| Measure | AI, Phase 8 (5 completed runs) | AI, before (`f9177b2`) | Random | Target |
| --- | ---: | ---: | ---: | --- |
| Recall, mean per run | **63%** | 48% | 40% | NFR-19: ≥ 70% ❌ |
| Recall on bugs known while tuning | 65% | 51% | 40% | |
| Recall on holdout bugs | **56%** | 42% | 38% | |
| Precision | **100%** | 99% | 100% | NFR-19: ≥ 70% ✅ |
| False positives per run | 0.0 | 0.1 | 0.0 | |
| False alarms per clean-shop run | not measured (quota) | 0 | 0 | |
| Recall standard deviation | 9 pp | 7 pp | 6 pp | NFR-7: ≤ 15 pp ✅ |
| Mean time per run | 218 s | 130 s | 44 s | |
| Runs within 5 minutes | **100%** | 100% | 100% | NFR-1 ✅ |
| LLM calls per run | 31.6 | 29.4 | 0 | |
| Runs stopped by the LLM provider | 5 of 10 | 0 | — | |

Recall per completed AI run: 75%, 55%, 55%, 70%, 60%. A separate 5-run check before the
final evaluation gave 61% (holdout 64%), on the old shop.

Recall per category (completed AI runs):

| | Console | Network | Performance | Visual | Validation |
| --- | ---: | ---: | ---: | ---: | ---: |
| AI, Phase 8 | 45% | **80%** | **100%** | **80%** | 28% |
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

- **Multi-step flows:** CON-3 (coupon) and VAL-2 (negative cart quantity) need an item in the
  cart first; no run did that. This is the largest remaining gap (2 bugs = 10 points).
- **Edge cases after the valid submission:** the agent usually sends sign-up and contact once
  with valid values and does not come back. VAL-3 (long message) and VAL-4 (passwords that
  differ, holdout) were found in 1 completed run each. The "sent only with valid values" list
  was added after the 5-run check; the final evaluation has too few completed runs to show
  its effect.
- **Random still wins in places:** CON-2 (wishlist button, 20% against 30%) and PERF-3 (both
  100% now).
- **Not done:** the test on an external practice site (planned for Phase 8). It is skipped
  for time and is the main open question for unseen sites. The holdout recall (56%) is the
  better guide until then.

## Earlier measurements

| Date | Commit | LLM | Runs | AI recall | Random recall | AI time/run | Note |
| --- | --- | --- | ---: | ---: | ---: | ---: | --- |
| 2026-12-06 | `ceacbce` | Ollama gemma3:4b (local) | 3 | 45% | 38% | 782 s | Before the validation fix (ADR 0013): 3 false positives |
| 2026-12-06 | `f9177b2` | Gemini 3.5 Flash-Lite | 10 | 48% | 40% | 130 s | Phase 7 baseline ([data](2026-12-06-gemini/)); 1 false positive (judge "XSS") |
| 2026-12-07 | uncommitted | Gemini 3.5 Flash-Lite | 5 | 61% | — | 180 s | Phase 8 check, old shop (1 false positive per run: its `/login` link); 1 run stopped (503) |
| 2026-12-07 | `823355a` | Gemini 3.5 Flash-Lite | 10 (5 completed) | 63% | 40% | 218 s | This report; 47% over all 10 runs |

On the development laptop (8 GB RAM), the local model is about 6× slower and does not meet
NFR-1. Longer evaluations with it hit three problems, all fixed:

| Problem | Fix |
| --- | --- |
| Ollama's prompt cache filled memory | The README's Ollama section |
| Runaway answers | Output cap (`5618625`) |
| Gemini's free-tier quota was exceeded | Request pacing (`f9177b2`) |

Pacing does not help once the daily quota is used up: plan at most one full evaluation per
day on the free tier, and do not run a check evaluation on the same day.
