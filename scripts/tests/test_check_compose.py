"""Tests for scripts/check_compose.py."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import check_compose as cc


def test_real_compose_file_passes() -> None:
    assert cc.main() == 0


def test_unknown_dependency_fails(tmp_path: Path) -> None:
    bad = (cc.ROOT / "docker-compose.yml").read_text().replace("      redis:\n", "      cache:\n")
    target = tmp_path / "docker-compose.yml"
    target.write_text(bad)
    assert cc.main(target) == 1


def test_missing_service_fails(tmp_path: Path) -> None:
    text = (cc.ROOT / "docker-compose.yml").read_text()
    target = tmp_path / "docker-compose.yml"
    target.write_text(text.replace("  frontend:\n    build:", "  web:\n    build:"))
    assert cc.main(target) == 1
