"""Fingerprints, deduplication and reproduction steps (agent-design §9; FR-24, FR-25, FR-26)."""

import hashlib
import re
from collections.abc import Sequence
from urllib.parse import urlparse

from bughunter_agent.models import (
    Action,
    BackAction,
    BugCategory,
    BugRecord,
    ClickAction,
    FillAction,
    Finding,
    NavigateAction,
    ScrollAction,
    SelectAction,
    StepOutcome,
    StepRecord,
    TypeAction,
)
from bughunter_agent.prompts import short

_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.I)
_HASH = re.compile(r"(?<=/)[0-9a-f]{16,}(?=/|$)", re.I)
_NUMBER = re.compile(r"(?<=/)\d+(?=/|$)")
_URL = re.compile(r"https?://\S+")
_DIGITS = re.compile(r"\d+")
STOP_WORDS = frozenset(
    "a an the is are on in of to and or with for at by page".split()  # noqa: SIM905
)
MAX_REPRO_STEPS = 12


def normalise_path(url: str) -> str:
    """URL path with IDs replaced by ``:id``; no query or fragment."""
    path = urlparse(url).path or "/"
    path = _UUID.sub(":id", path)
    path = _HASH.sub(":id", path)
    return _NUMBER.sub(":id", path)


def normalise_message(message: str) -> str:
    """Console text without URLs and numbers, so line/column changes do not split a bug."""
    return _DIGITS.sub("#", _URL.sub("<url>", message)).strip().lower()


def title_signature(title: str) -> str:
    words = re.findall(r"[a-z0-9']+", title.lower())
    return " ".join(w for w in words if w not in STOP_WORDS)


def fingerprint(finding: Finding) -> str:
    path = normalise_path(finding.location or finding.url)
    key = f"{finding.category.value}|{path}|{finding.signature}"
    return hashlib.sha1(key.encode(), usedforsecurity=False).hexdigest()  # an ID


def shown_value(text: str) -> str:
    return text if len(text) <= 60 else f"{text[:40]}… ({len(text)} characters)"


def repro_sentence(
    action: Action | None, label: str | None, field_labels: Sequence[str] | None = None
) -> str | None:
    name = f"'{short(label, 50)}'" if label else "the element"
    match action:
        case ClickAction():
            return f"Click {name}"
        case TypeAction():
            return f"Type '{shown_value(action.text)}' into {name}" + (
                " and submit the form" if action.submit else ""
            )
        case FillAction():
            labels = list(field_labels or [])
            parts = [
                f"'{short(labels[i], 40) if i < len(labels) and labels[i] else 'a field'}'"
                f" with '{shown_value(item.value)}'"
                for i, item in enumerate(action.fields)
            ]
            listed = ", ".join(parts[:-1]) + (" and " if len(parts) > 1 else "") + parts[-1]
            return f"Fill in {listed}" + (", then submit the form" if action.submit else "")
        case SelectAction():
            return f"Select '{action.option}' in {name}"
        case NavigateAction():
            return f"Open {action.url}"
        case BackAction():
            return "Go back"
        case ScrollAction():
            return f"Scroll {action.direction}"
        case _:
            return None


def reproduction_steps(history: Sequence[StepRecord], base_url: str) -> list[str]:
    """Numbered steps from the start page to the bug, from successful actions only."""
    sentences: list[str] = []
    for step in history:
        if step.outcome is not StepOutcome.SUCCESS:
            continue
        if isinstance(step.action, NavigateAction):
            sentences = []  # a navigation is a fresh starting point
        sentence = repro_sentence(step.action, step.target_label, step.field_labels)
        if sentence:
            sentences.append(sentence)
    if not sentences or not sentences[0].startswith("Open "):
        sentences.insert(0, f"Open {base_url}")
    if len(sentences) > MAX_REPRO_STEPS:
        sentences = [sentences[0], "…", *sentences[-(MAX_REPRO_STEPS - 2) :]]
    return [f"{i}. {s}" for i, s in enumerate(sentences, 1)]


def drop_shadowed_network_findings(findings: list[Finding]) -> list[Finding]:
    """A 5xx caused by a submitted edge-case input is reported once, as a validation bug, not
    again as a network bug for the same request in the same step."""
    explained = {
        f.evidence.get("request_url")
        for f in findings
        if f.category is BugCategory.VALIDATION and f.evidence.get("request_url")
    }
    return [
        f
        for f in findings
        if not (f.category is BugCategory.NETWORK and f.evidence.get("request_url") in explained)
    ]


class BugTracker:
    """Turns findings into deduplicated bugs for one run."""

    def __init__(self, base_url: str) -> None:
        self.base_url = base_url
        self.bugs: dict[str, BugRecord] = {}

    def add(
        self,
        findings: Sequence[Finding],
        *,
        step: int,
        history: Sequence[StepRecord],
        screenshot: bytes | None,
    ) -> list[tuple[BugRecord, bool]]:
        """Record findings; return each affected bug with ``True`` if it is new."""
        results: list[tuple[BugRecord, bool]] = []
        for finding in drop_shadowed_network_findings(list(findings)):
            key = fingerprint(finding)
            existing = self.bugs.get(key)
            if existing is not None:
                existing.occurrences += 1
                results.append((existing, False))
                continue
            bug = BugRecord(
                fingerprint=key,
                category=finding.category,
                severity=finding.severity,
                title=finding.title,
                description=finding.description,
                url=finding.url,
                detector=finding.detector,
                confidence=finding.confidence,
                evidence=finding.evidence,
                reproduction_steps=reproduction_steps(history, self.base_url),
                first_step=step,
                screenshot=screenshot,
            )
            self.bugs[key] = bug
            results.append((bug, True))
        return results

    @property
    def titles(self) -> list[str]:
        return [b.title for b in self.bugs.values()]
