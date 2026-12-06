"""Screenshot files on the volume shared with the worker (data-model.md, NFR-20).

Paths come from the ``screenshots`` table, which the worker fills from ids only; they are still
resolved and checked to stay inside the volume, so a bad row can never reach another file.
"""

import logging
import shutil
import uuid
from pathlib import Path

log = logging.getLogger(__name__)


class ScreenshotStore:
    def __init__(self, root: Path) -> None:
        self.root = root.resolve()

    def file(self, relative: str) -> Path | None:
        """The file for a stored path, or None if it is missing or outside the volume."""
        target = (self.root / relative).resolve()
        if not target.is_relative_to(self.root) or not target.is_file():
            return None
        return target

    def delete_run(self, run_id: uuid.UUID) -> None:
        """Remove a run's folder (all its screenshots). Missing is fine."""
        folder = (self.root / str(run_id)).resolve()
        if folder.parent != self.root:  # pragma: no cover - a UUID cannot escape
            raise ValueError("not a run folder")
        try:
            shutil.rmtree(folder)
        except FileNotFoundError:
            pass
        except OSError as exc:
            log.error("could not delete screenshots of run %s: %s", run_id, exc)
