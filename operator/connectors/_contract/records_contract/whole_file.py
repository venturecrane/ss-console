"""One home for a file of ours replaced whole or not at all (2026-12-31): the workspace's records and its row tools write
through here. Standard library only."""

from __future__ import annotations

import os
from pathlib import Path


def whole(path: Path, held: str | bytes) -> None:
    """A file replaced whole or not at all, on the disk itself, name and all, before this returns: a full disk or a kill
    never leaves half of one to be read as all of it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    with tmp.open("wb") as f:
        f.write(held if isinstance(held, bytes) else held.encode("utf-8"))
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    folder = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(folder)
    finally:
        os.close(folder)
