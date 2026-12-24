"""What the Supervisor remembers from one request to the next, on the business's own volume and nowhere else.

Two kinds of entry, each a pointer (request, the file's sha256, the place in it) and one sentence:

    miss      an error that was let through, or a place the business changed after it was delivered
    sibling   a file that goes with other work under way on the same matter; dropped when its request closes

A habit is never kept here: the User Profile is the one home of how a person wants work done, so a habit is handed on
as a :class:`ProposedLine` for that home to take or refuse. An entry is written once however often it is told, under
a lock, and every entry of a matter goes with the matter (:meth:`Memory.purge`).
"""

from __future__ import annotations

import fcntl
import json
import os
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path

from control.supervisor_inputs import changes
from control.supervisor_word import word

MISS, SIBLING = "miss", "sibling"
TYPES = (MISS, SIBLING)
#: The longest an entry's sentence may be, and how many misses one read is shown, newest first.
SAYS_MAX, SHOWN = 240, 100
CHANGED_AFTER = "The business changed this after it was delivered."


@dataclass(frozen=True)
class Entry:
    type: str
    matter: str
    row: str
    sha: str
    place: str
    says: str
    at: float

    @property
    def points_at(self) -> tuple[str, str, str, str, str]:
        return (self.type, self.matter, self.row, self.sha, self.place)


@dataclass(frozen=True)
class ProposedLine:
    """A habit the Supervisor saw, for the User Profile; nothing is done with it here."""

    row: str
    file: str
    place: str
    says: str


def one_sentence(says: str) -> bool:
    return bool(says.strip()) and "\n" not in says.strip() and len(says.strip()) <= SAYS_MAX


class Memory:
    def __init__(self, folder: Path) -> None:
        self.folder = Path(folder)
        self.file = self.folder / "memory.jsonl"

    @contextmanager
    def _locked(self) -> Iterator[None]:
        self.folder.mkdir(parents=True, exist_ok=True)
        with open(self.folder / "memory.lock", "w", encoding="utf-8") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX)
            yield

    def entries(self) -> list[Entry]:
        if not self.file.is_file():
            return []
        return [Entry(**json.loads(line)) for line in self.file.read_text(encoding="utf-8").splitlines()]

    def _write(self, entries: list[Entry]) -> None:
        part = self.file.with_name(self.file.name + ".part")
        with open(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as fh:
            fh.write("".join(json.dumps(asdict(e), ensure_ascii=False) + "\n" for e in entries))
        part.replace(self.file)

    def add(self, entry: Entry) -> bool:
        """False when the same is held already."""
        if entry.type not in TYPES:
            raise ValueError("only a miss or a sibling is remembered")
        if not all((entry.matter, entry.row, entry.sha)) or not one_sentence(entry.says):
            raise ValueError("an entry is a pointer to a file of a request on a matter, and one sentence")
        with self._locked():
            held = self.entries()
            if any(e.points_at == entry.points_at for e in held):
                return False
            self._write([*held, entry])
        return True

    def _drop(self, gone: Callable[[Entry], bool]) -> int:
        with self._locked():
            held = self.entries()
            kept = [e for e in held if not gone(e)]
            if len(kept) < len(held):
                self._write(kept)
        return len(held) - len(kept)

    def purge(self, matter: str) -> int:
        return self._drop(lambda e: e.matter == matter)

    def close(self, row: str) -> int:
        """The request ended: nothing goes with it any more."""
        return self._drop(lambda e: e.type == SIBLING and e.row == row)

    def shown(self, matter: str, row: str) -> str:
        """What a read of this request is given: this matter's siblings, then the newest misses."""
        held = self.entries()
        near = [e for e in held if e.type == SIBLING and e.matter == matter and e.row != row]
        misses = sorted((e for e in held if e.type == MISS), key=lambda e: e.at, reverse=True)[:SHOWN]
        return "".join(
            f"{e.type} | request {e.row} | {e.place or 'the whole file'} | {e.says}\n" for e in [*near, *misses]
        )

    def revised(self, matter: str, row: str, delivered: bytes, now: bytes, sha: str, at: float) -> bool:
        """The business filed its own version of what was delivered (``sha``): a miss at the places it changed. False
        when the words are the same."""
        was, new = word(delivered), word(now)
        if was is None or new is None:
            return delivered != now and self.add(Entry(MISS, matter, row, sha, "", CHANGED_AFTER, at))
        found = changes(dict(was.words()), dict(new.words()))
        places = ", ".join(c.was_at for c in found if c.was_at)  # as they stand in the file pointed at
        return bool(found) and self.add(Entry(MISS, matter, row, sha, places, CHANGED_AFTER, at))


__all__ = ["CHANGED_AFTER", "MISS", "SAYS_MAX", "SIBLING", "Entry", "Memory", "ProposedLine", "one_sentence"]
