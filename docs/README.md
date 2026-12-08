# Bug Hunter documentation

| Area | Document | Phase |
|---|---|---|
| Requirements | [Software Requirements Specification (SRS)](requirements/SRS.md) | 1 |
| Requirements | [User stories and acceptance criteria](requirements/user-stories.md) | 1 |
| Planning | [Product backlog and sprint plan](planning/backlog.md) | 1 |
| Planning | [Risk register](planning/risk-register.md) | 1 |
| Architecture | [Architecture (C4, sequence, deployment, cross-cutting)](architecture/architecture.md) | 2 |
| Architecture | [Data model (ERD and data dictionary)](architecture/data-model.md) | 2 |
| Architecture | [Agent design (lifecycle, observation, actions, detectors, guardrails)](architecture/agent-design.md) | 2 |
| Architecture | [REST API contract (OpenAPI 3.1)](architecture/openapi.yaml) | 2 |
| Architecture | [JSON Schemas for actions, findings, observations, run events](architecture/schemas/) | 2 |
| Demo site | [Demo shop and planted bugs](../demo-site/README.md) · [ground truth](../demo-site/planted_bugs.json) | 3 |
| Guides | [User guide: the dashboard from first visit to report](guides/user-guide.md) | 10 |
| Guides | [Developer guide: how the parts fit, commands, common changes](guides/developer-guide.md) | 10 |
| Guides | [API guide: rules, a curl walk-through, endpoints](guides/api.md) | 10 |
| Evaluation | [Evaluation results: AI vs random baseline](evaluation/results.md) · raw data [2026-12-06](evaluation/2026-12-06-gemini/), [2026-12-07](evaluation/2026-12-07-gemini/) | 4, 8 |
| Evaluation | [NFR-2: API latency and live events during a run](evaluation/nfr-2-latency.md) | 5 |
| Evaluation | [NFR-3: memory use with a run in progress](evaluation/nfr-3-memory.md) | 7 |
| Testing | [Test plan: levels, criteria, inventory, NFR traceability](testing/test-plan.md) | 7 |
| Testing | [Dashboard end-to-end, accessibility and keyboard tests; usability test protocol](testing/dashboard-e2e.md) | 6 |
| Security | [Security review: scans, OWASP Top 10:2025 checklist, open items](security/review.md) | 5 |
| Presentation | [Slides with speaker notes](presentation/bug-hunter-presentation.pptx) · [30 teacher questions with answers](presentation/teacher-questions.md) · [Demo script with plan B and backup screenshots](presentation/demo-script.md) · [Q&A brief](presentation/qa-brief.md) | 10 |
| Decisions | [Architecture decision records](adr/README.md) | ongoing |

**Traceability:** SRS requirement (FR or NFR) → user story → backlog item → sprint. The chain is
checked automatically by `scripts/check_docs.py` (run `make docs`, also in CI). The checks
cover broken references, uncovered requirements, over-capacity sprints, wrong risk scores and
dead links.

**Design checks:** `scripts/check_design.py` validates the OpenAPI document (including its
external schema references), traces every operation to SRS requirements, checks every JSON
Schema against its valid and invalid examples, and checks that the ERD and the data dictionary
match. `scripts/render-diagrams.mjs` renders every Mermaid diagram with the real renderer, so
a broken diagram fails the build.
