# Evaluation results (FR-33, US-29)

**Does the AI find more bugs than random clicking?** Yes. On the demo shop, the agent with
Gemini 3.5 Flash-Lite found **48%** of the 20 planted bugs per run. A random-click baseline
using the same detectors found **40%**. The difference is 9 percentage points over 10 runs
each (permutation test, one-sided p ≈ 0.014). The agent reported no false alarm on the clean
shop and kept every run under the 5-minute limit.

## Setup

- **Commit:** `f9177b2`. **Ground truth:** `demo-site/planted_bugs.json` 1.1.0. 20 planted
  bugs, 5 of them holdout bugs (not seen while building the checks, risk R-13).
- **Runs:** 10 per configuration on the buggy shop (`DEMO_BUGS=all`), 2 on the clean shop
  (`DEMO_BUGS=none`), 30 steps and at most 5 minutes each, seed 1.
- **Configurations:**
  - `ai`: Gemini chooses the actions; deterministic detectors and the logic judge.
  - `random`: random clicks and edge-case values; deterministic detectors only.
- **LLM:** Gemini 3.5 Flash-Lite, free tier, paced to 14 requests per minute, no fallback.
- **Raw data:** [`2026-12-06-gemini/`](2026-12-06-gemini/). Open `summary.html` for the charts.

To reproduce, start both shops as in the [README](../../README.md#measure-the-agent-evaluation)
and run from the repository root (the shops listen on 8080 and 8081):

```bash
.venv/bin/bughunter evaluate --target http://127.0.0.1:8080 --config ai --config random \
    --runs 10 --steps 30 --minutes 5 --seed 1 \
    --clean-target http://127.0.0.1:8081 --clean-runs 2 --provider gemini --fallback none
```

The random baseline repeats exactly for the same seed. LLM runs vary, which the standard
deviation shows.

## Results

| Measure | AI (Gemini) | Random | Target |
| --- | ---: | ---: | --- |
| Recall, mean per run | **48%** | 40% | |
| Recall on bugs known while tuning | 51% | 41% | |
| Recall on holdout bugs | **42%** | 34% | |
| Precision | 99% | 100% | |
| False positives per run | 0.1 | 0.0 | |
| False alarms per clean-shop run | **0** | 0 | |
| Recall standard deviation | 7 pp | 9 pp | NFR-7: ≤ 15 pp ✅ |
| Mean time per run | 130 s | 45 s | |
| Runs within 5 minutes | **100%** | 100% | NFR-1: 30 steps ≤ 5 min ✅ |
| LLM calls per run | 29.4 | 0 | |
| Failed runs | 0 | 0 | |

Recall per run (planted bugs found ÷ 20):

| Run | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| AI | 50% | 45% | 65% | 45% | 45% | 50% | 45% | 50% | 40% | 50% |
| Random | 50% | 35% | 30% | 30% | 35% | 40% | 45% | 45% | 55% | 30% |

Recall per category:

| | Console | Network | Performance | Visual | Validation |
| --- | ---: | ---: | ---: | ---: | ---: |
| AI | 42% | 50% | **100%** | 62% | **10%** |
| Random | 28% | 55% | 77% | 57% | 0% |

## Reading the results

- **Most bugs are found by the deterministic detectors.** The random baseline runs the same
  detectors and reaches 40%, which is why ADR 0008 puts them first. The AI adds about
  9 points by choosing better actions:
  - It opens the slow pages on purpose (performance 100% against 77%).
  - It uses features such as "Add to wishlist" (CON-2: 70% of runs against 10%).
  - It submits forms with invalid input. It found VAL-1, VAL-3, VAL-4 and VAL-5 at least once;
    random clicking found no validation bug.
- **Random clicking still wins in places.** It reaches pages the agent does not choose:
  NET-3 (40% against 0%) and VIS-2 (50% against 30%).
- **Never found:** CON-3 (coupon), CON-4 (chat widget), NET-4 (newsletter) and VAL-2
  (negative cart quantity). Each needs a specific multi-step interaction.
- **The one false positive** was the logic judge reporting reflected XSS on sign-up. The shop
  escapes the name correctly (`&lt;script&gt;` in the HTML): the model saw the literal text on
  the page and assumed the script ran. Checking whether the browser actually ran the script
  would rule this out.
- **Limits of the evidence:**
  - One target site, written by us, with known bugs (risk R-13). The holdout recall (42%)
    is the better guide to unseen sites.
  - Phase 8 tests the agent on an external practice site.

## Earlier measurements

| Date | Commit | LLM | Runs | AI recall | Random recall | AI time/run | Note |
| --- | --- | --- | ---: | ---: | ---: | ---: | --- |
| 2026-12-06 | `ceacbce` | Ollama gemma3:4b (local) | 3 | 45% | 38% | 782 s | Before the validation fix (ADR 0013): 3 false positives |
| 2026-12-06 | `f9177b2` | Gemini 3.5 Flash-Lite | 10 | 48% | 40% | 130 s | This report |

On the development laptop (8 GB RAM), the local model is about 6× slower and does not meet
NFR-1. Longer evaluations with it hit three problems, all fixed:

| Problem | Fix |
| --- | --- |
| Ollama's prompt cache filled memory | The README's Ollama section |
| Runaway answers | Output cap (`5618625`) |
| Gemini's free-tier quota was exceeded | Request pacing (`f9177b2`) |
