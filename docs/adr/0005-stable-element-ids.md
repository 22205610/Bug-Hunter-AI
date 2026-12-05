# 0005: Stable, content-derived element IDs

**Status:** Accepted, 2026-12-05

## Context
The LLM refers to page elements by ID. Index-based IDs (`#1`, `#2`) change whenever the page
changes, so the history ("I already clicked #7") becomes meaningless, and the model may repeat
or confuse actions. CSS selectors or XPaths are long (wasting tokens) and brittle.

## Decision
Element ID = `e-` + the first 6 hex characters of
`sha1(role | tag | accessible name | input type | href path | form name)`. Duplicates on one page
get `-2`, `-3`, … in document order. The extraction script writes the ID into a `data-bh-id`
attribute so the executor can locate the element exactly.

## Consequences
- The same element keeps its ID across steps and reloads, so the history stays meaningful and
  deduplication can use the IDs.
- IDs are short (8–10 characters), saving tokens.
- Two genuinely different elements with identical role, name and context share a base ID and
  are told apart only by order. Collisions in 24 bits are negligible for ≤ 150 elements per page.
- If a page re-renders between Observe and Act, the `data-bh-id` attribute may be missing. The
  executor then re-runs extraction and matches by ID before failing the step.
