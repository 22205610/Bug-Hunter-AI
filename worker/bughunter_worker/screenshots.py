"""Screenshot files on the shared volume, referenced from the ``screenshots`` table.

The path is built here from the run id and step number, never from anything user-supplied
(data-model.md): ``{run_id}/{step:04d}.jpg``.
"""

import hashlib
import struct
import uuid
from dataclasses import dataclass
from pathlib import Path

# JPEG start-of-frame markers that carry the image size (baseline, progressive, ...).
SOF_MARKERS = {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}


def jpeg_size(data: bytes) -> tuple[int, int]:
    """(width, height) from a JPEG header; (0, 0) if it cannot be read."""
    if data[:2] != b"\xff\xd8":
        return 0, 0
    i = 2
    while i + 9 <= len(data):
        if data[i] != 0xFF:
            return 0, 0
        marker = data[i + 1]
        if marker == 0xFF:  # fill byte
            i += 1
            continue
        length = struct.unpack(">H", data[i + 2 : i + 4])[0]
        if marker in SOF_MARKERS:
            height, width = struct.unpack(">HH", data[i + 5 : i + 9])
            return width, height
        i += 2 + length
    return 0, 0


@dataclass(frozen=True)
class StoredScreenshot:
    path: str  # relative to the screenshot volume
    width: int
    height: int
    size_bytes: int
    sha256: str


def save(root: Path, run_id: uuid.UUID, step: int, data: bytes) -> StoredScreenshot:
    relative = f"{run_id}/{step:04d}.jpg"
    target = root / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    width, height = jpeg_size(data)
    return StoredScreenshot(
        path=relative,
        width=width,
        height=height,
        size_bytes=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
    )
