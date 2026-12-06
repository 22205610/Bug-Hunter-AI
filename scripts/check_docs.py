"""Consistency checks for the Phase 1 requirements and planning documents.

Verifies traceability and arithmetic that are easy to break when editing by hand:

* SRS: FR/NFR IDs are unique and numbered without gaps; each NFR uses an ISO/IEC 25010:2023
  characteristic.
* User stories: unique IDs; each story has requirements that exist, a priority, points, and at
  least one Given/When/Then acceptance criterion.
* Coverage: every Must/Should/Could FR is covered by a story; every Must NFR is covered by a
  story or a backlog item.
* Backlog: every story appears exactly once, with matching priority, points and coverage; every
  Must item is scheduled; no sprint exceeds its capacity; the sprint-load table is correct.
* Risks: score = P x I, level matches the score, and the heat map places every risk correctly.
* Links: relative Markdown links in docs/ and README.md point to existing files.

Usage: ``python scripts/check_docs.py`` (exit code 1 on any problem).
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRS = ROOT / "docs/requirements/SRS.md"
STORIES = ROOT / "docs/requirements/user-stories.md"
BACKLOG = ROOT / "docs/planning/backlog.md"
RISKS = ROOT / "docs/planning/risk-register.md"

ISO_25010_2023 = {
    "Functional suitability",
    "Performance efficiency",
    "Compatibility",
    "Interaction capability",
    "Reliability",
    "Security",
    "Maintainability",
    "Flexibility",
    "Safety",
}
PRIORITY_CODES = {"M": "Must", "S": "Should", "C": "Could", "W": "Won't"}
REQ_ID = re.compile(r"\b(?:N?FR)-\d+\b")


def table_rows(text: str, first_cell: str) -> list[list[str]]:
    """Return the cells of Markdown table rows whose first cell matches ``first_cell`` (regex)."""
    rows = []
    for line in text.splitlines():
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if cells and re.fullmatch(first_cell, cells[0]):
            rows.append(cells)
    return rows


def check_sequential(ids: list[str], prefix: str, errors: list[str]) -> None:
    if len(ids) != len(set(ids)):
        dupes = sorted({i for i in ids if ids.count(i) > 1})
        errors.append(f"duplicate {prefix} IDs: {dupes}")
    nums = sorted(int(i.split("-")[1]) for i in set(ids))
    if nums and nums != list(range(1, nums[-1] + 1)):
        missing = sorted(set(range(1, nums[-1] + 1)) - set(nums))
        errors.append(f"{prefix} numbering has gaps: missing {missing}")


# --------------------------------------------------------------------------- SRS


@dataclass
class Srs:
    fr: dict[str, str] = field(default_factory=dict)  # id -> priority (Must/Should/...)
    nfr: dict[str, str] = field(default_factory=dict)


def parse_srs(text: str, errors: list[str]) -> Srs:
    srs = Srs()
    fr_rows = table_rows(text, r"FR-\d+")
    nfr_rows = table_rows(text, r"NFR-\d+")
    check_sequential([r[0] for r in fr_rows], "FR", errors)
    check_sequential([r[0] for r in nfr_rows], "NFR", errors)

    for row in fr_rows:
        if len(row) != 4 or row[3] not in PRIORITY_CODES:
            errors.append(f"SRS {row[0]}: expected 4 columns ending in a priority M/S/C/W")
            continue
        srs.fr[row[0]] = PRIORITY_CODES[row[3]]

    for row in nfr_rows:
        if len(row) != 6 or row[5] not in PRIORITY_CODES:
            errors.append(f"SRS {row[0]}: expected 6 columns ending in a priority M/S/C/W")
            continue
        characteristic = re.sub(r"\s*\(.*\)", "", row[1])
        if characteristic not in ISO_25010_2023:
            errors.append(f"SRS {row[0]}: '{row[1]}' is not an ISO/IEC 25010:2023 characteristic")
        srs.nfr[row[0]] = PRIORITY_CODES[row[5]]
    return srs


# --------------------------------------------------------------------------- stories


@dataclass
class Story:
    id: str
    title: str
    requirements: set[str]
    priority: str
    points: int
    criteria: int


def parse_stories(text: str, errors: list[str]) -> dict[str, Story]:
    stories: dict[str, Story] = {}
    blocks = re.split(r"^### ", text, flags=re.MULTILINE)[1:]
    for block in blocks:
        header = re.match(r"(US-\d+): (.+)", block)
        if not header:
            continue
        sid, title = header.group(1), header.group(2).strip()
        req = re.search(r"\*\*Requirements:\*\* (.+)", block)
        prio = re.search(r"\*\*Priority:\*\* (\w+)", block)
        pts = re.search(r"\*\*Points:\*\* (\d+)", block)
        criteria = [
            line
            for line in block.splitlines()
            if line.lstrip().startswith("- **Given**") and "**when**" in line and "**then**" in line
        ]
        if not (req and prio and pts):
            errors.append(f"{sid}: missing Requirements, Priority or Points line")
            continue
        if not criteria:
            errors.append(f"{sid}: no Given/When/Then acceptance criterion")
        if sid in stories:
            errors.append(f"duplicate story ID {sid}")
        stories[sid] = Story(
            sid,
            title,
            set(REQ_ID.findall(req.group(1))),
            prio.group(1),
            int(pts.group(1)),
            len(criteria),
        )
    check_sequential(list(stories), "US", errors)
    return stories


# --------------------------------------------------------------------------- backlog


@dataclass
class Item:
    id: str
    priority: str
    points: int
    sprint: str
    status: str
    covers: set[str]


def parse_backlog(text: str, errors: list[str]) -> tuple[dict[str, int], dict[str, Item]]:
    capacity = {r[0]: int(r[3]) for r in table_rows(text, r"S[1-9]\d*") if len(r) == 6}
    items: dict[str, Item] = {}
    for r in table_rows(text, r"(US|T)-\d+"):
        if len(r) != 8:
            errors.append(f"backlog {r[0]}: expected 8 columns, got {len(r)}")
            continue
        if r[0] in items:
            errors.append(f"backlog lists {r[0]} more than once")
        items[r[0]] = Item(r[0], r[3], int(r[4]), r[5], r[6], set(REQ_ID.findall(r[7])))

    load = {r[0]: int(r[1]) for r in table_rows(text, r"S[1-9]\d*") if len(r) == 4}
    for sprint, cap in capacity.items():
        planned = sum(i.points for i in items.values() if i.sprint == sprint)
        if planned > cap:
            errors.append(f"{sprint} is over capacity: {planned} > {cap} points")
        if sprint in load and load[sprint] != planned:
            errors.append(f"sprint-load table says {sprint}={load[sprint]}, items sum to {planned}")
    for item in items.values():
        if item.sprint not in capacity and item.sprint not in {"S0", "—"}:
            errors.append(f"backlog {item.id}: unknown sprint '{item.sprint}'")
        if item.priority == "Must" and item.sprint == "—":
            errors.append(f"backlog {item.id}: Must item is not scheduled")
    return capacity, items


# --------------------------------------------------------------------------- cross-checks


def check_traceability(
    srs: Srs, stories: dict[str, Story], items: dict[str, Item], errors: list[str]
) -> None:
    known = set(srs.fr) | set(srs.nfr)
    for s in stories.values():
        for ref in sorted(s.requirements - known):
            errors.append(f"{s.id} references unknown requirement {ref}")
        if not s.requirements:
            errors.append(f"{s.id} references no requirement")
        item = items.get(s.id)
        if item is None:
            errors.append(f"{s.id} is not in the backlog")
            continue
        if item.priority != s.priority:
            errors.append(
                f"{s.id}: priority {s.priority} in stories but {item.priority} in backlog"
            )
        if item.points != s.points:
            errors.append(f"{s.id}: {s.points} points in stories but {item.points} in backlog")
        if item.covers != s.requirements:
            errors.append(f"{s.id}: backlog 'Covers' differs from the story's requirements")
    for iid, item in items.items():
        if iid.startswith("US-") and iid not in stories:
            errors.append(f"backlog item {iid} has no user story")
        for ref in sorted(item.covers - known):
            errors.append(f"backlog {iid} covers unknown requirement {ref}")

    covered_fr = set().union(*(s.requirements for s in stories.values()))
    for fr, prio in srs.fr.items():
        if prio != "Won't" and fr not in covered_fr:
            errors.append(f"{fr} ({prio}) is not covered by any user story")
    covered_all = covered_fr | set().union(*(i.covers for i in items.values()))
    for nfr, prio in srs.nfr.items():
        if prio == "Must" and nfr not in covered_all:
            errors.append(f"{nfr} (Must) is not covered by any story or backlog item")


# --------------------------------------------------------------------------- risks


def risk_level(score: int) -> str:
    return "Low" if score <= 5 else "Medium" if score <= 11 else "High"


def check_risks(text: str, errors: list[str]) -> None:
    rows = table_rows(text, r"R-\d+")
    check_sequential([r[0] for r in rows], "R", errors)
    positions: dict[str, tuple[int, int]] = {}
    for r in rows:
        try:
            p, i, score = int(r[3]), int(r[4]), int(r[5])
        except (IndexError, ValueError):
            errors.append(f"{r[0]}: P, I and Score must be integers")
            continue
        if not (1 <= p <= 5 and 1 <= i <= 5):
            errors.append(f"{r[0]}: P and I must be between 1 and 5")
        if score != p * i:
            errors.append(f"{r[0]}: score {score} != P x I = {p * i}")
        if r[6] != risk_level(p * i):
            errors.append(f"{r[0]}: level '{r[6]}' should be '{risk_level(p * i)}'")
        positions[r[0]] = (p, i)

    heat: dict[str, tuple[int, int]] = {}
    for line in text.splitlines():
        m = re.match(r"\| \*\*(\d)\*\* \|(.*)\|\s*$", line)
        if m:
            for col, cell in enumerate(m.group(2).split("|"), start=1):
                for rid in re.findall(r"R-\d+", cell):
                    heat[rid] = (int(m.group(1)), col)
    for rid, pos in positions.items():
        if heat.get(rid) != pos:
            errors.append(f"heat map places {rid} at {heat.get(rid)}, expected (P, I) = {pos}")


# --------------------------------------------------------------------------- links


def github_anchor(heading: str) -> str:
    """Anchor GitHub generates for a Markdown heading."""
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", heading.strip())  # [text](url) -> text
    text = re.sub(r"[`*_\[\]]", "", text).lower()
    text = re.sub(r"[^\w\- ]", "", text)
    return text.replace(" ", "-")


def heading_anchors(path: Path) -> set[str]:
    anchors: set[str] = set()
    in_fence = False
    for line in path.read_text().splitlines():
        if line.startswith("```"):
            in_fence = not in_fence
        elif not in_fence and (m := re.match(r"#{1,6} (.+)", line)):
            anchors.add(github_anchor(m.group(1)))
    return anchors


def check_links(files: list[Path], errors: list[str]) -> None:
    """Relative links must point to existing files, and #anchors to existing headings."""
    for f in files:
        for target in re.findall(r"\]\(([^)\s]+)\)", f.read_text()):
            if re.match(r"[a-z]+:", target):
                continue
            file_part, _, anchor = target.partition("#")
            path = (f.parent / file_part).resolve() if file_part else f
            if not path.exists():
                errors.append(f"{f.relative_to(ROOT)}: broken link -> {target}")
            elif anchor and path.suffix == ".md" and anchor not in heading_anchors(path):
                errors.append(f"{f.relative_to(ROOT)}: missing anchor -> {target}")


# --------------------------------------------------------------------------- main


def run_checks(srs_text: str, stories_text: str, backlog_text: str, risks_text: str) -> list[str]:
    errors: list[str] = []
    srs = parse_srs(srs_text, errors)
    stories = parse_stories(stories_text, errors)
    _, items = parse_backlog(backlog_text, errors)
    check_traceability(srs, stories, items, errors)
    check_risks(risks_text, errors)
    return errors


def main() -> int:
    errors = run_checks(
        SRS.read_text(), STORIES.read_text(), BACKLOG.read_text(), RISKS.read_text()
    )
    check_links([ROOT / "README.md", *sorted((ROOT / "docs").rglob("*.md"))], errors)
    for e in errors:
        print("ERROR:", e)
    if not errors:
        srs_errors: list[str] = []
        srs = parse_srs(SRS.read_text(), srs_errors)
        stories = parse_stories(STORIES.read_text(), srs_errors)
        print(
            f"docs OK: {len(srs.fr)} FR, {len(srs.nfr)} NFR, {len(stories)} stories, "
            "all traced, scheduled and consistent"
        )
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
