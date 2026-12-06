"""Rows and files a finished run leaves behind, written directly (no worker needed)."""

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from bughunter_db import Bug, Screenshot, Step, TestRun
from bughunter_db.enums import BugCategory, RunStatus, Severity, StepOutcome
from bughunter_db.runs import event, store_event

JPEG = b"\xff\xd8\xff\xe0" + b"bughunter-test-image" + b"\xff\xd9"
NOW = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)


@dataclass
class SeededRun:
    id: uuid.UUID
    steps: list[Step] = field(default_factory=list)
    bugs: dict[str, Bug] = field(default_factory=dict)
    screenshots: list[Screenshot] = field(default_factory=list)


def fingerprint(name: str) -> str:
    return (name.encode().hex() + "0" * 40)[:40]


async def seed_run(
    db: AsyncSession,
    project_id: str,
    root: Path,
    *,
    status: RunStatus = RunStatus.COMPLETED,
    bugs: list[tuple[str, Severity, BugCategory]] | None = None,
    steps: int = 3,
) -> SeededRun:
    """A run with ``steps`` steps (each with a screenshot file), the given bugs (name,
    severity, category; the name is also the fingerprint) and its event log."""
    run = TestRun(
        project_id=uuid.UUID(project_id),
        status=status,
        config={
            "max_steps": 30,
            "max_duration_s": 300,
            "llm_provider": "ollama",
            "detectors": ["console", "network", "performance", "visual", "validation"],
        },
        started_at=NOW,
        finished_at=NOW if status not in (RunStatus.QUEUED, RunStatus.RUNNING) else None,
        steps_count=steps,
    )
    db.add(run)
    await db.flush()
    seeded = SeededRun(run.id)
    payloads: list[dict[str, Any]] = [event(run.id, 1, "run.status", {"status": "running"}, NOW)]
    for idx in range(1, steps + 1):
        path = f"{run.id}/{idx:04d}.jpg"
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_bytes(JPEG)
        shot = Screenshot(
            run_id=run.id, path=path, width=1280, height=800, size_bytes=len(JPEG), sha256="0" * 64
        )
        db.add(shot)
        await db.flush()
        step = Step(
            run_id=run.id,
            idx=idx,
            url=f"http://shop.test/page-{idx}",
            action={"type": "navigate", "url": "http://shop.test/", "reasoning": "Open it."},
            outcome=StepOutcome.SUCCESS,
            duration_ms=100 * idx,
            screenshot_id=shot.id,
        )
        db.add(step)
        await db.flush()
        seeded.steps.append(step)
        seeded.screenshots.append(shot)
        payloads.append(
            event(
                run.id,
                len(payloads) + 1,
                "step.completed",
                {
                    "index": idx,
                    "url": step.url,
                    "action": step.action,
                    "outcome": "success",
                    "duration_ms": step.duration_ms,
                    "screenshot_id": str(shot.id),
                },
                NOW,
            )
        )
    for name, severity, category in bugs or []:
        bug = Bug(
            run_id=run.id,
            fingerprint=fingerprint(name),
            category=category,
            severity=severity,
            title=f"Bug {name}",
            description=None if name.startswith("quiet") else f"About {name} <b>bold</b>",
            url="http://shop.test/cart",
            detector=category.value,
            confidence=0.9,
            occurrences=1,
            evidence={"message": f"<script>alert('{name}')</script>"},
            repro_steps=["Open the shop", "Click <Checkout>"],
            first_step_id=seeded.steps[0].id if seeded.steps else None,
            screenshot_id=seeded.screenshots[0].id if seeded.screenshots else None,
        )
        db.add(bug)
        await db.flush()
        seeded.bugs[name] = bug
        payloads.append(
            event(
                run.id,
                len(payloads) + 1,
                "bug.found",
                {
                    "bug_id": str(bug.id),
                    "title": bug.title,
                    "category": category.value,
                    "severity": severity.value,
                    "occurrences": 1,
                },
                NOW,
            )
        )
    run.bugs_count = len(seeded.bugs)
    if status not in (RunStatus.QUEUED, RunStatus.RUNNING):
        payloads.append(
            event(run.id, len(payloads) + 1, "run.status", {"status": status.value}, NOW)
        )
        payloads.append(
            event(
                run.id,
                len(payloads) + 1,
                "run.finished",
                {"status": status.value, "steps": steps, "bugs": len(seeded.bugs)},
                NOW,
            )
        )
    for payload in payloads:
        store_event(db, payload)
    await db.commit()
    return seeded
