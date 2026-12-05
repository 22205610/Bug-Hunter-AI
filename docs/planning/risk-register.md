# Risk Register

**Scoring:** Probability (P) and Impact (I) on a 1–5 scale; **Score = P × I**.
**Level:** 1–5 Low · 6–11 Medium · 12–25 High. High risks are reviewed at every sprint
planning; the others at sprint review. Owner is the developer unless stated otherwise.

| ID | Risk | Category | P | I | Score | Level | Mitigation (reduce P or I) | Contingency (if it happens) | Trigger / early warning |
|---|---|---|---|---|---|---|---|---|---|
| R-1 | Gemini free-tier rate limits (HTTP 429) or quota cuts slow down or break runs | Technical / external | 5 | 4 | 20 | High | Retry with exponential backoff and jitter (FR-17); local Ollama fallback (ADR 0002); keep prompts small (compact element list, resized screenshots); cache repeated visual judgements | Run evaluations with `LLM_PROVIDER=ollama`; stagger runs; reduce steps | 429 rate > 10% of calls in logs |
| R-2 | Single developer: illness, exams or other courses stop progress (bus factor = 1) | Schedule / people | 3 | 5 | 15 | High | Must-only scope per sprint with buffer; everything in git and CI; ADRs and docs written as we go; small vertical slices that are always demo-able | Drop Should and Could items in backlog order; keep the Phase 8 evaluation even if UI polish suffers | Sprint velocity < 70% of plan |
| R-3 | Agent quality too low: recall < 50% or many false positives | Technical / AI | 3 | 5 | 15 | High | Build the demo site early (S1) and measure from S2; deterministic detectors for most categories (console, network, performance) so the LLM is only needed for exploration and visual and logic checks; confidence threshold | Report honest results with analysis; tune prompts; add heuristic exploration (crawl all links and forms) as a baseline the AI improves on | Recall measured in S3 < 40% |
| R-4 | Scope creep: features beyond the SRS consume time | Schedule | 4 | 3 | 12 | High | Fixed SRS baseline; MoSCoW; new ideas go to the backlog as Could; change requires an explicit trade-off | Remove the lowest-priority items from the current sprint | Unplanned work > 20% of a sprint |
| R-5 | Live demo fails in class (network, rate limit, laptop) | Presentation | 3 | 4 | 12 | High | Demo against the local demo site with local Ollama (no internet needed); rehearse with the presenters at every sprint review; pinned versions in Docker | Pre-recorded demo video (US-31); screenshots in the slides | Any failure during rehearsal |
| R-6 | LLM returns invalid JSON or hallucinated element IDs | Technical / AI | 4 | 3 | 12 | High | Strict schema validation with repair re-prompt (FR-13); `format: json` mode; element IDs checked against the observation | Safe fallback action; count invalid outputs as a quality metric in Phase 8 | Invalid-output rate > 15% |
| R-7 | Flaky browser automation (timing, detached elements, animations) | Technical | 4 | 3 | 12 | High | Playwright auto-waiting; per-action timeouts; retry once for detached elements; stable element IDs | Mark the step failed and continue (never crash the run, NFR-5) | Step failure rate > 10% on the demo site |
| R-8 | Breaking changes in fast-moving dependencies (we already hit Next.js 16 and TypeScript 7 incompatibilities) | Technical | 4 | 2 | 8 | Medium | Pinned versions and lockfiles; Dependabot ignores runtime and major bumps (Python, Node, TypeScript, Playwright); CI on every update PR | Close the update PR; upgrade deliberately in a dedicated task | Dependabot PR fails CI |
| R-9 | Limited hardware: 8 GB RAM and a small disk on the dev laptop | Technical / environment | 3 | 3 | 9 | Medium | Small vision model (`gemma3:4b`); stop the Docker stack when idle; 1 concurrent run locally; prune Docker images | Use Gemini only (no local model) during heavy development; run the evaluation in CI | Swap usage high; < 10 GB free disk |
| R-10 | Slow internet delays image and model downloads and CI feedback | Environment | 4 | 2 | 8 | Medium | Download large artefacts once and cache them (Docker layers, pip/npm caches, pre-commit cache); let CI handle heavy builds | Work offline on docs and tests; schedule downloads overnight | Pulls > 30 min (already seen in Phase 0) |
| R-11 | Misuse: someone scans a site they have no permission to test | Ethical / legal | 2 | 5 | 10 | Medium | Consent checkbox and record (FR-6); domain lock (FR-16); local-only deployment; responsible-use notice in the README and UI | Document the incident; disable the account | Runs against well-known third-party domains |
| R-12 | Stored target credentials or user data leak | Security | 2 | 5 | 10 | Medium | Fernet encryption at rest, key from the environment (NFR-8); httpOnly cookies, CSRF and CORS (ADR 0003); gitleaks, bandit and npm audit in CI | Rotate the encryption key; delete affected credentials; disclose to affected users | Any secret-scan or audit finding |
| R-13 | Evaluation bias: the same person builds the demo site and the agent, so the agent may be tuned to known bugs | Quality / validity | 3 | 3 | 9 | Medium | Write `planted_bugs.json` before tuning the agent and freeze it; include bugs the agent was not tuned on; add at least one external public test site (with permission) | Report this as a threat to validity in the evaluation report | Agent prompts mention specific planted bugs |
| R-14 | Agent causes side effects on targets (spam form submissions, data changes) | Safety | 2 | 4 | 8 | Medium | Payment and deny-list guardrails (FR-16); step and time limits; recommend staging environments | Stop the run (cancel, FR-9); document affected data | Unexpected POST volume in run logs |
| R-15 | Presenters cannot answer technical questions in class | Presentation | 3 | 3 | 9 | Medium | Sprint-review demos for the presenters; Q&A brief and demo script (US-31); architecture slide in plain language | The developer answers deep technical questions | Presenters unsure during rehearsal |
| R-16 | Free-tier LLM terms change or a model is deprecated mid-project | External | 2 | 3 | 6 | Medium | Provider interface (FR-18); model names in configuration, not code | Switch model or provider by configuration | Deprecation notice from the provider |

## Risk heat map

| P \ I | 1 | 2 | 3 | 4 | 5 |
|---|---|---|---|---|---|
| **5** | | | | R-1 | |
| **4** | | R-8, R-10 | R-4, R-6, R-7 | | |
| **3** | | | R-9, R-13, R-15 | R-5 | R-2, R-3 |
| **2** | | | R-16 | R-14 | R-11, R-12 |
| **1** | | | | | |

## Review log
| Date | Change |
|---|---|
| 2026-12-05 | Initial register (Phase 1). R-8 and R-10 already materialised in Phase 0 and were mitigated. |
