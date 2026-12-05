# 0002: Ollama as local fallback LLM provider

**Status:** Accepted, 2026-12-05. The provider class is implemented in Phase 4.

## Context
The primary LLM is Google Gemini's free tier. It has strict rate limits (HTTP 429), and free-tier
data may be used for training. The project must cost $0 and handle 429s gracefully.

## Decision
Add **Ollama** as a fallback provider behind the same LLM provider interface. The default model
is **`gemma3:4b`**: vision-capable, about 3.3 GB, and runs on an 8 GB Apple-silicon laptop.

- Order is configured with `LLM_PROVIDER` (primary) and `LLM_FALLBACK_PROVIDERS` (tried in order
  after retries with exponential backoff are exhausted).
- Ollama runs **natively on the host**, not in Docker: Docker on macOS cannot use the Apple GPU,
  so a containerized model would be far too slow. Containers reach it at
  `http://host.docker.internal:11434`. `extra_hosts: host-gateway` makes this work on Linux too.
- Setting `LLM_PROVIDER=ollama` gives a fully local, private mode in which screenshots never
  leave the machine.

## Consequences
- Runs keep going when Gemini rate-limits; there is a private option for sensitive sites.
- A 4B local model is weaker than Gemini at planning and visual judgement. Phase 8 should
  measure the difference (a natural "two configurations" comparison).
- Each developer installs Ollama and pulls the model once (documented in the README).
