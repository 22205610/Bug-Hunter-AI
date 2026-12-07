"""Observe a page: screenshot + compact element list with stable IDs (FR-11, ADR 0005)."""

import contextlib
import hashlib
from dataclasses import dataclass, field
from functools import cache
from importlib.resources import files
from typing import Any

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Page

from bughunter_agent.models import Constraints, Element, Form, Observation, Viewport

MAX_LAYOUT_ISSUES = 20


@cache
def _script(name: str = "extract.js") -> str:
    return files("bughunter_agent.browser").joinpath(name).read_text(encoding="utf-8")


@dataclass(frozen=True)
class LayoutIssue:
    """A layout defect found by ``layout.js``: broken-image, overlap, clipped, invisible-text."""

    kind: str
    selector: str
    text: str
    detail: dict[str, Any] = field(default_factory=dict)


def element_id(role: str, tag: str, label: str, input_type: str, href_path: str, form: str) -> str:
    """``e-`` + 6 hex chars of sha1(role | tag | name | type | href path | form name)."""
    key = "|".join([role, tag, label.lower(), input_type, href_path, form.lower()])
    return "e-" + hashlib.sha1(key.encode(), usedforsecurity=False).hexdigest()[:6]  # an ID


def assign_ids(base_ids: list[str]) -> list[str]:
    """Number duplicates in document order: ``e-abc123``, ``e-abc123-2``, ``e-abc123-3``..."""
    seen: dict[str, int] = {}
    out: list[str] = []
    for base in base_ids:
        seen[base] = seen.get(base, 0) + 1
        out.append(base if seen[base] == 1 else f"{base}-{seen[base]}")
    return out


@dataclass
class Snapshot:
    observation: Observation
    screenshot: bytes
    layout: list[LayoutIssue] = field(default_factory=list)

    @property
    def page_key(self) -> str:
        """Identifies 'the same page in the same state' for caching judge calls."""
        ids = ",".join(e.id for e in self.observation.elements)
        messages = "|".join(self.observation.messages or [])  # a new banner is a new state
        key = f"{self.observation.url.split('#')[0]}|{self.observation.title}|{ids}|{messages}"
        return hashlib.sha1(key.encode(), usedforsecurity=False).hexdigest()  # a state ID


def build_observation(raw: dict[str, Any], step: int, url: str) -> tuple[Observation, list[str]]:
    forms_raw: list[dict[str, Any]] = raw["forms"]
    form_names = {f["index"]: f["name"] for f in forms_raw}
    base_ids = [
        element_id(
            e["role"],
            e["tag"],
            e["label"],
            e.get("type", ""),
            e.get("href_path", ""),
            form_names.get(e["form_index"], "") if e["form_index"] is not None else "",
        )
        for e in raw["elements"]
    ]
    ids = assign_ids(base_ids)
    elements: list[Element] = []
    fields: dict[int, list[str]] = {}
    for eid, e in zip(ids, raw["elements"], strict=True):
        form_index = e["form_index"]
        if form_index is not None:
            fields.setdefault(form_index, []).append(eid)
        elements.append(
            Element(
                id=eid,
                role=e["role"],
                tag=e["tag"],
                label=e["label"],
                type=e.get("type"),
                href=e.get("href"),
                value=e.get("value"),
                options=e.get("options"),
                required=e.get("required"),
                disabled=e.get("disabled"),
                invalid=e.get("invalid"),
                constraints=Constraints(**e["constraints"]) if "constraints" in e else None,
                form_id=f"form-{form_index + 1}" if form_index is not None else None,
            )
        )
    forms = [
        Form(
            id=f"form-{f['index'] + 1}",
            name=f["name"] or None,
            field_ids=fields.get(f["index"], []),
            is_payment=f["is_payment"],
        )
        for f in forms_raw
    ]
    observation = Observation(
        step=step,
        url=url,
        title=raw["title"],
        viewport=Viewport(**raw["viewport"]),
        elements=elements,
        forms=forms or None,
        messages=raw["messages"] or None,
    )
    return observation, ids


async def observe(
    page: Page, step: int, max_elements: int = 150, timeout_ms: int = 15_000
) -> Snapshot:
    """Wait for the page, extract elements, tag them with ``data-bh-id`` and take a screenshot."""
    await page.wait_for_load_state("load", timeout=timeout_ms)
    raw = await page.evaluate(_script(), max_elements)
    observation, ids = build_observation(raw, step, page.url)
    await page.evaluate("ids => window.__bhAssignIds(ids)", ids)
    screenshot = await page.screenshot(type="jpeg", quality=80, timeout=timeout_ms)
    return Snapshot(observation, screenshot, await layout_issues(page))


async def layout_issues(page: Page) -> list[LayoutIssue]:
    """Run the layout checks; a failure here never breaks observation."""
    with contextlib.suppress(PlaywrightError):
        raw = await page.evaluate(_script("layout.js"), MAX_LAYOUT_ISSUES)
        return [
            LayoutIssue(str(i["kind"]), str(i["selector"]), str(i["text"]), dict(i["detail"]))
            for i in raw
        ]
    return []
