"""Screenshot files: a path built from ids only, and the size read from the JPEG header."""

import hashlib
import struct
import uuid
from pathlib import Path

from bughunter_worker.screenshots import jpeg_size, save


def segment(marker: int, body: bytes) -> bytes:
    return bytes([0xFF, marker]) + struct.pack(">H", len(body) + 2) + body


def jpeg(width: int = 1280, height: int = 720, sof: int = 0xC0) -> bytes:
    app0 = segment(0xE0, b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00")
    frame = segment(sof, b"\x08" + struct.pack(">HH", height, width) + b"\x03" + b"\x00" * 9)
    return b"\xff\xd8" + app0 + b"\xff" + frame + b"\xff\xd9"  # with one fill byte


def test_size_of_baseline_and_progressive_jpegs() -> None:
    assert jpeg_size(jpeg(1280, 720)) == (1280, 720)
    assert jpeg_size(jpeg(640, 480, sof=0xC2)) == (640, 480)


def test_size_of_something_that_is_not_a_jpeg_is_zero() -> None:
    assert jpeg_size(b"\x89PNG\r\n") == (0, 0)
    assert jpeg_size(b"\xff\xd8garbage-without-markers") == (0, 0)
    assert jpeg_size(b"\xff\xd8" + segment(0xE0, b"x" * 4)) == (0, 0)  # no frame header


def test_save_writes_the_file_under_the_run(tmp_path: Path) -> None:
    run_id = uuid.uuid4()
    data = jpeg(800, 600)

    stored = save(tmp_path, run_id, 7, data)

    assert stored.path == f"{run_id}/0007.jpg"
    assert (tmp_path / stored.path).read_bytes() == data
    assert (stored.width, stored.height, stored.size_bytes) == (800, 600, len(data))
    assert stored.sha256 == hashlib.sha256(data).hexdigest()
