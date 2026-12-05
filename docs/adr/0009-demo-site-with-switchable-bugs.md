# 0009: Demo shop with switchable planted bugs as ground truth

**Status:** Accepted, 2026-12-05

## Context
The agent's quality must be measured, not claimed (FR-33, NFR-19). That needs a target whose
bugs are known exactly. Real sites have unknown bugs, change over time and need internet access
(risk R-5). The same developer builds the target and the agent, so the evaluation could be
biased towards bugs the agent was tuned on (risk R-13).

## Decision
- A small shop ("Pebble & Pine", `demo-site/`) on the same stack as the backend (FastAPI,
  Jinja2), running as a Compose service on port 8080.
- 20 planted bugs, 3 to 5 per category, listed with reproduction steps, expected severity and
  a matching rule in `demo-site/planted_bugs.json`, frozen before any agent tuning.
- **Every bug has a switch** (`DEMO_BUGS=all | none | <IDs>`). The planted code paths are the
  only differences between modes. With `none` the shop is fully correct, so the clean shop
  measures false positives.
- One bug per category is a **holdout**: not used when tuning prompts or detectors, and
  reported separately.
- No hints: the pages, scripts and styles the agent sees never mention bugs or IDs.

## Consequences
- Recall, precision and false-positive rate can be computed automatically, per category and
  per configuration (Phase 8), and demos work offline.
- Each bug is proven by an automated test that runs on four shops (all bugs, none, odd, even),
  so every bug appears exactly when its own switch is on and does not depend on another bug.
- A toy shop is easier than real sites; Phase 8 adds an external public practice site so the
  results are not only from our own target.
