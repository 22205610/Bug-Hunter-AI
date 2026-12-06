"""The screenshot volume as the API sees it (paths stay inside it; deletion never raises)."""

import logging
import shutil
import uuid
from pathlib import Path

import pytest

from bughunter_api.screenshots import ScreenshotStore


def test_files_resolve_only_inside_the_volume(tmp_path: Path) -> None:
    store = ScreenshotStore(tmp_path / "shots")
    (tmp_path / "shots" / "run").mkdir(parents=True)
    (tmp_path / "shots" / "run" / "0001.jpg").write_bytes(b"x")
    (tmp_path / "outside.txt").write_text("secret")

    assert store.file("run/0001.jpg") == (tmp_path / "shots" / "run" / "0001.jpg").resolve()
    assert store.file("../outside.txt") is None
    assert store.file(str(tmp_path / "outside.txt")) is None  # an absolute path
    assert store.file("run") is None  # a folder, not a file
    assert store.file("run/0002.jpg") is None


def test_deleting_a_missing_run_folder_is_fine(tmp_path: Path) -> None:
    ScreenshotStore(tmp_path).delete_run(uuid.uuid4())


def test_a_folder_that_cannot_be_deleted_is_logged_not_raised(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    run_id = uuid.uuid4()

    def refuse(path: Path) -> None:
        raise PermissionError("read-only volume")

    monkeypatch.setattr(shutil, "rmtree", refuse)
    with caplog.at_level(logging.ERROR):
        ScreenshotStore(tmp_path).delete_run(run_id)

    assert f"could not delete screenshots of run {run_id}" in caplog.text
