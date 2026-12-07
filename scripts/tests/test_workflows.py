"""Every GitHub Action is pinned to a full commit SHA (a moved or hijacked tag cannot change
what CI runs; docs/security/review.md, A03). Dependabot updates the pins."""

import re
from pathlib import Path

import pytest

WORKFLOWS = sorted((Path(__file__).resolve().parents[2] / ".github" / "workflows").glob("*.y*ml"))
USES = re.compile(r"^\s*-?\s*uses:\s*(\S+)(.*)$")
PINNED = re.compile(r"^[\w.-]+/[\w./-]+@[0-9a-f]{40}$")


def uses(path: Path) -> list[tuple[int, str, str]]:
    found = []
    for number, line in enumerate(path.read_text().splitlines(), start=1):
        match = USES.match(line)
        if match:
            found.append((number, match.group(1), match.group(2)))
    return found


def test_there_are_workflows_to_check() -> None:
    assert WORKFLOWS
    assert any(uses(path) for path in WORKFLOWS)


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: p.name)
def test_every_action_is_pinned_to_a_commit_with_its_version(path: Path) -> None:
    for number, action, rest in uses(path):
        if action.startswith("./"):
            continue  # a local action is part of this repository
        assert PINNED.match(action), f"{path.name}:{number}: {action} is not pinned to a SHA"
        assert re.search(r"#\s*v\d", rest), f"{path.name}:{number}: add the version as a comment"


def test_the_pattern_rejects_tags_and_short_shas() -> None:
    assert PINNED.match("actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1")
    assert not PINNED.match("actions/checkout@v7")
    assert not PINNED.match("actions/checkout@3d3c42e")
    assert not PINNED.match("actions/checkout@main")
