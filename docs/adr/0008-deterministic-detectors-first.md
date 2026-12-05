# 0008: Deterministic detectors first; LLM only where code cannot judge

**Status:** Accepted, 2026-12-05

## Context
LLM calls are slow (about 5 s), rate-limited and can hallucinate. Many bug classes have exact
signals in the browser: console errors, HTTP status codes, timings.

## Decision
- Console, network, broken-link and performance bugs are detected by code from browser events,
  with confidence 1.0.
- The LLM is used for (1) planning the exploration and (2) judging things without an exact
  signal: visual layout (screenshot) and logic/validation outcomes (was invalid input accepted?).
- LLM judgements are only requested on new pages or after edge-case form submissions, need
  confidence ≥ 0.6, and can never be rated *critical*.

## Consequences
- High precision on the deterministic categories and fewer LLM calls (performance budget, NFR-1).
- Phase 8 can report results per category and show where the AI adds value, which makes for a
  stronger evaluation.
- Visual and logic detection depend on model quality; the local small model will likely be weaker
  there. That is measured, not assumed.
