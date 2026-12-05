# Bug Hunter documentation

| Area | Document | Phase |
|---|---|---|
| Requirements | [Software Requirements Specification (SRS)](requirements/SRS.md) | 1 |
| Requirements | [User stories and acceptance criteria](requirements/user-stories.md) | 1 |
| Planning | [Product backlog and sprint plan](planning/backlog.md) | 1 |
| Planning | [Risk register](planning/risk-register.md) | 1 |
| Decisions | [Architecture decision records](adr/README.md) | ongoing |

**Traceability:** SRS requirement (FR or NFR) → user story → backlog item → sprint. The chain is
checked automatically by `scripts/check_docs.py` (run `make docs`, also in CI). The checks
cover broken references, uncovered requirements, over-capacity sprints, wrong risk scores and
dead links.
