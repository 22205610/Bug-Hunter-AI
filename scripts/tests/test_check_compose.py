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


def copy_compose(folder: Path, text: str) -> Path:
    """The compose text in a copy of the repository layout (build paths are relative to it)."""
    folder.mkdir(exist_ok=True)
    for d in ("backend", "worker", "demo-site", "frontend"):
        (folder / d).mkdir()
        (folder / d / "Dockerfile").write_text((cc.ROOT / d / "Dockerfile").read_text())
    out = folder / "docker-compose.yml"
    out.write_text(text)
    return out


def test_dockerfile_key_is_resolved_against_the_context(tmp_path: Path) -> None:
    text = (cc.ROOT / "docker-compose.yml").read_text()
    assert "dockerfile: backend/Dockerfile" in text
    assert cc.main(copy_compose(tmp_path / "good", text)) == 0
    bad = text.replace("dockerfile: backend/Dockerfile", "dockerfile: backend/Missing")
    assert cc.main(copy_compose(tmp_path / "bad", bad)) == 1


def test_healthcheck_found_through_the_dockerfile_key(tmp_path: Path) -> None:
    out = copy_compose(tmp_path, (cc.ROOT / "docker-compose.yml").read_text())
    (tmp_path / "backend" / "Dockerfile").write_text("FROM scratch\n")  # no HEALTHCHECK
    assert cc.main(out) == 1  # the frontend waits for a healthy backend
