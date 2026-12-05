# 0004: Strict JSON action schema with validation and repair

**Status:** Accepted, 2026-12-05

## Context
The LLM decides the next browser action. Free and small models (Gemini free tier, `gemma3:4b`)
sometimes return Markdown, extra fields, invented element IDs or several actions at once. An
unvalidated answer could crash a run or click the wrong thing.

## Decision
- The action space is a closed set of 7 types defined in
  [action.schema.json](../architecture/schemas/action.schema.json) (JSON Schema 2020-12), with
  `additionalProperties: false` in every variant.
- Every answer goes through: JSON extraction → schema validation → semantic checks (element
  exists, option exists, same-domain URL).
- On failure the agent re-prompts with the error list (max 2 repairs), then uses a deterministic
  safe fallback action. Invalid outputs are counted (`invalid_llm_outputs`) as a quality metric.
- Providers are asked for JSON mode / response schema where supported.

## Consequences
- Runs survive bad LLM output (NFR-5), and the failure rate becomes measurable in Phase 8.
- The schema is the single source of truth; Phase 4 Pydantic models are tested against the same
  valid/invalid examples to prevent drift.
- A small action space limits what the agent can do (no drag-and-drop or hover). This is acceptable
  for the bug classes in scope and can be extended with a new ADR.
