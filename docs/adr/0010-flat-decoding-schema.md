# 0010: A flat schema for constrained decoding, the strict schema for validation

**Status:** Accepted, 2026-12-05 (refines [0004](0004-strict-json-action-schema.md))

## Context
ADR 0004 makes every LLM action match a strict JSON schema: a `oneOf` of seven action types,
each with its own required fields. Ollama can force a model's output to follow a JSON schema
(constrained decoding). Given the strict `oneOf` schema, `gemma3:4b` produced broken or
truncated output: the grammar built from seven alternatives is large, and the model has to
commit to an action type before it has reasoned about the page.

## Decision
- The provider is sent a **flat decoding schema**: one object with every action field
  optional except `reasoning` and `type`, with `reasoning` first, so the model explains
  before it chooses (`bughunter_agent.actions.decoding_schema`).
- Every answer is then validated against the **strict schema** and checked semantically
  (the element exists, the URL is on the same origin), exactly as in ADR 0004. An invalid
  answer gets up to two repair prompts, then the planner's safe fallback action.

## Consequences
- With the flat schema the same model answers with valid JSON in about 3.4 s on the
  development laptop, where the strict schema failed.
- Constrained decoding no longer guarantees a valid action, only valid JSON; validation and
  repair carry that responsibility, which they already had for Gemini (JSON mode, no schema).
- The two schemas must stay in step: a test checks that the flat schema has every field of
  the strict one.
