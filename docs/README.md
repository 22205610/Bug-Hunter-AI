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
| Evaluation | [Evaluation results: AI vs random baseline](evaluation/results.md) · [raw data](evaluation/2026-12-06-gemini/) | 4 |
| Evaluation | [NFR-2: API latency and live events during a run](evaluation/nfr-2-latency.md) | 5 |
| Testing | [Dashboard end-to-end, accessibility and keyboard tests; usability test protocol](testing/dashboard-e2e.md) | 6 |
| Security | [Security review: scans, OWASP Top 10:2025 checklist, open items](security/review.md) | 5 |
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
