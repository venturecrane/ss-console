"""Code's own search: which of many texts are about the same thing as one. Free, and the same every time.

A text scores for each rare word it shares, and twice for each value (an amount, a date, a number, a code). Two
rankings are joined, with and without the values: the page that gives the same thing with ANOTHER value shares only
the words, and it is the one a wrong fact is wrong against.

WHAT WAS READ OF A TEXT IS KEPT, because the flow runs from the top every tick over the same pages: in the process, up
to :data:`HELD_BYTES`, and for a matter's pages in one file under the request's own home, so a process that starts
later, or a matter larger than what is held, reads no page twice. Both go by the text itself and the pack that read it.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import sqlite3
import sys
from collections import Counter, OrderedDict
from collections.abc import Hashable, Iterable, Mapping
from contextlib import closing
from pathlib import Path
from threading import Lock
from typing import Generic, NamedTuple, TypeVar

from control.pack import load

K = TypeVar("K", bound=Hashable)
#: A word on more than this share of the texts says nothing of which one, once there are a few.
COMMON_SHARE, FEW = 0.5, 6
#: What one process holds of texts it read.
HELD_BYTES = 128 * 1024 * 1024
#: Another number for another way of reading a text: what an earlier one kept is then read again.
READ_AS = "1"
_WORD = re.compile(r"[a-z][a-z'’-]{2,}")
#: A value's kinds as a pack names them (control/pack.py ``values``); its names are words here.
_VALUES = frozenset("cdnt")


class Read(NamedTuple):
    words: frozenset[str]
    values: frozenset[tuple[str, str]]

    @property
    def bytes(self) -> int:
        parts = [*self.words, *self.values, *(x for v in self.values for x in v)]
        return sys.getsizeof(self.words) + sys.getsizeof(self.values) + sum(map(sys.getsizeof, parts))


def words(text: str) -> frozenset[str]:
    """The words of three letters or more, a plural or a possessive as its own word."""
    return frozenset(re.sub(r"(?:['’]s|s)$", "", w) for w in _WORD.findall(text.lower()))


class _Held:
    """The texts read last, by key, as many as fit."""

    def __init__(self) -> None:
        self.size, self._by, self._alone = 0, OrderedDict[str, Read](), Lock()

    def get(self, key: str) -> Read | None:
        with self._alone:
            if key in self._by:
                self._by.move_to_end(key)
            return self._by.get(key)

    def put(self, key: str, read: Read) -> None:
        with self._alone:
            if key in self._by:
                return
            self._by[key] = read
            self.size += read.bytes
            while self.size > HELD_BYTES and self._by:
                self.size -= self._by.popitem(last=False)[1].bytes


_held = _Held()


def _key(pack: str, text: str) -> str:
    return hashlib.sha256(f"{READ_AS}\0{pack}\0{text}".encode()).hexdigest()


def _kept(path: Path, keys: Iterable[str]) -> dict[str, Read]:
    """What the file has of these. One that is damaged is begun again: all it holds can be read anew."""
    out: dict[str, Read] = {}
    if not path.is_file():
        return out
    try:
        with closing(sqlite3.connect(path)) as db:
            for key in keys:
                if row := db.execute("SELECT said FROM read WHERE key = ?", (key,)).fetchone():
                    said = json.loads(row[0])
                    out[key] = Read(frozenset(said[0]), frozenset((k, v) for k, v in said[1]))
    except sqlite3.OperationalError:  # not begun, or another process is at it
        return out
    except (sqlite3.DatabaseError, ValueError, TypeError, IndexError):
        path.unlink(missing_ok=True)
        return {}
    return out


def _keep(path: Path, read: Mapping[str, Read]) -> None:
    rows = [(k, json.dumps([sorted(r.words), sorted(r.values)])) for k, r in read.items()]
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS read (key TEXT PRIMARY KEY, said TEXT NOT NULL)")
            db.executemany("INSERT OR IGNORE INTO read VALUES (?, ?)", rows)
    except (sqlite3.Error, OSError):  # nothing is lost but the time of reading them again
        return


def read_all(pack: str, texts: Iterable[str], keep: Path | None = None) -> list[Read]:
    """What each text says, in order, by the pack of this name; ``keep``: the file it is kept in."""
    by, keyed = load(pack), [(_key(pack, t), t) for t in texts]
    got = {k: r for k, _ in keyed if (r := _held.get(k)) is not None}
    if keep is not None and (missing := [k for k, _ in keyed if k not in got]):
        got |= _kept(keep, missing)
    new: dict[str, Read] = {}
    for key, text in keyed:
        if key not in got:
            got[key] = new[key] = Read(words(text), frozenset(v for v in by.values(text) if v[0] in _VALUES))
    if keep is not None and new:
        _keep(keep, new)
    for key, read in got.items():
        _held.put(key, read)
    return [got[k] for k, _ in keyed]


def values(pack: str, text: str) -> frozenset[tuple[str, str]]:
    return read_all(pack, [text])[0].values


class Index(Generic[K]):
    def __init__(self, pack: str, texts: Mapping[K, str], keep: Path | None = None) -> None:
        self._pack = pack
        self._order = {k: i for i, k in enumerate(texts)}
        self._read = dict(zip(texts, read_all(pack, texts.values(), keep), strict=True))
        self._on: Counter[Hashable] = Counter(x for r in self._read.values() for of in r for x in of)

    def _weight(self, x: Hashable) -> float:
        n = len(self._order)
        if n >= FEW and self._on[x] > COMMON_SHARE * n:
            return 0.0
        return math.log(1 + n / self._on[x])

    def _ranked(self, score: Mapping[K, float], most: int) -> list[K]:
        found = [k for k, s in score.items() if s > 0]
        return sorted(found, key=lambda k: (-round(score[k], 6), self._order[k]))[:most]

    def find(self, text: str, most: int) -> list[K]:
        """The nearest texts, best first: at most ``most`` of each ranking."""
        said = read_all(self._pack, [text])[0]
        near = {k: sum(self._weight(w) for w in sorted(said.words & r.words)) for k, r in self._read.items()}
        full = {
            k: s + 2 * sum(self._weight(v) for v in sorted(said.values & self._read[k].values)) for k, s in near.items()
        }
        return list(dict.fromkeys([*self._ranked(full, most), *self._ranked(near, most)]))


__all__ = ["Index", "Read", "read_all", "values", "words"]
