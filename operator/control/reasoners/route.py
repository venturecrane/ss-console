"""The control's one Reasoner: an ask that is a folder goes to the reader of folders, any other to the reader of what
an ask carries. A handle names the reader that gave it, so any later process finds the answer."""

from __future__ import annotations

from pathlib import Path

from control.ports import Answered, Ask, Reasoner

FOLDER, CARRIED = "folder", "carried"


class Route:
    def __init__(self, folders: Reasoner, carried: Reasoner) -> None:
        self._readers = {FOLDER: folders, CARRIED: carried}

    def start(self, ask: Ask) -> str:
        name = FOLDER if isinstance(ask.material, Path) else CARRIED
        return f"{name}:{self._readers[name].start(ask)}"

    def result(self, handle: str) -> Answered | None:
        name, _, theirs = handle.partition(":")
        if name not in self._readers:
            raise ValueError("no such handle")
        return self._readers[name].result(theirs)


__all__ = ["Route"]
