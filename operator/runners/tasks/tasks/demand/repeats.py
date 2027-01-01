"""Pages a matter file holds more than once are read once.

WHY (2026-11-06). A file in suit carries the same records several times: a
provider's chart produced to the firm, produced again in a later request, and
again inside a subpoena response. On one matter 1,221 of 8,193 text pages were
word-for-word repeats of an earlier page and 124 of 1,952 scanned pages were
the same image as another. Every repeat was summarized, and every repeated
scan transcribed, at full price, and the summary then carried the same visit
two or three times.

Two folds, both exact, neither a judgment:

* **Scanned pages** (``transcribe``): two pages whose rendered image is byte
  for byte the same are sent once, and the one reading is written to both.
* **Text pages** (``summarize``): a page whose words are the same as an
  earlier page's, after case, punctuation and spacing are dropped, is replaced
  in the summarizer's input by one line saying where it was first read.

A look-alike is not a repeat: a form with the same layout and different
handwriting differs in its image and in its words, and is read. Short pages
(under ``MIN_CHARS`` of words) are never folded: a cover sheet and a blank
back share nothing worth pointing at.

Every location is kept. The pointer line names the first location in the
text the summary is made from, and ``record`` lists each repeated page with
where it was first read, written beside the task's other records. The extracted
text files are not changed: the quotation check and the review still read
every page where it lies.
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
from pathlib import Path
from typing import Any

#: A page with fewer normalized characters than this is never folded.
MIN_CHARS = 200
_MARK = re.compile(r"(\[p\.(\d+)\]\n?)")
RECORD = "repeated-pages.json"


def norm(text: str) -> str:
    """The page's words: case, punctuation and spacing dropped."""
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def pages(text: str) -> list[tuple[int, str, str]]:
    """``(page number, its marker, its body)`` for a text with ``[p.N]``
    markers; a text with none is one page. Text before the first marker (a
    file header) rides with page 0 and is never folded."""
    parts = _MARK.split(text)
    if len(parts) == 1:
        return [(1, "", text)]
    out = [(0, "", parts[0])] if parts[0] else []
    for i in range(1, len(parts), 3):
        out.append((int(parts[i + 1]), parts[i], parts[i + 2]))
    return out


def pointer(name: str, page: int, whole: bool) -> str:
    """The line the summarizer reads in place of a repeated page."""
    what = "This document repeats" if whole else "This page repeats"
    return f"({what} FILE: {name}, p. {page}, word for word; it is read there.)\n"


class Repeats:
    """The first location of every page read so far, and each later location
    of the same words."""

    def __init__(self) -> None:
        #: words -> (file name, page, which fold call): two files can share a
        #: name, so a location is the call it was read in, never the name.
        self._first: dict[str, tuple[str, int, int]] = {}
        self._files = 0
        self.rows: list[dict[str, Any]] = []
        self.chars = 0

    def fold(self, name: str, text: str) -> str:
        """``text`` with every page already read elsewhere replaced by a
        pointer to its first location. Call once per file, in corpus order."""
        split = pages(text)
        whole = len(split) == 1 and not split[0][1]
        self._files += 1
        out = []
        for number, mark, body in split:
            words = norm(body) if number else ""
            if len(words) < MIN_CHARS:
                out.append(mark + body)
                continue
            key = hashlib.sha256(words.encode("utf-8")).hexdigest()
            first = self._first.setdefault(key, (name, number, self._files))
            if first[1:] == (number, self._files):
                out.append(mark + body)
                continue
            self.rows.append({"file": name, "page": number, "first_file": first[0], "first_page": first[1]})
            self.chars += len(body)
            out.append(mark + pointer(first[0], first[1], whole))
        return "".join(out)

    def record(self) -> dict[str, Any]:
        return {"pages": len(self.rows), "characters": self.chars, "repeats": self.rows}

    def save(self, data: Path, key: str = "text") -> None:
        """Merge this fold's record into the task's ``repeated-pages.json``
        under ``key`` (``text`` or ``scanned``)."""
        save(data, key, self.record())


def save(data: Path, key: str, record: dict[str, Any], add: bool = False) -> None:
    """``add``: keep the rows already recorded under ``key`` (a resumed
    transcription finds only the pages still unread, so its fold is partial)."""
    path = data / RECORD
    doc = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    if add and isinstance(doc.get(key), dict):
        rows = list(doc[key].get("repeats") or [])
        rows += [r for r in record["repeats"] if r not in rows]
        record = {**record, "pages": len(rows), "repeats": rows}
    doc[key] = record
    tmp = data / f".{RECORD}.tmp"
    tmp.write_text(json.dumps(doc, indent=1), encoding="utf-8")
    tmp.replace(path)


class ImageTwins:
    """Scanned pages whose rendered image is byte for byte the same, found as
    the pages are rendered one at a time (``transcribe``): the first page with
    an image is read, every later one is written from its reading. Only a hash
    of each image is kept, never the image."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        #: image hash -> the first page with it, ``(document id, page)``.
        self._first: dict[str, tuple[str, int]] = {}
        self._names: dict[tuple[str, int], str] = {}
        #: first page -> the later pages with its image, not yet written.
        self._waiting: dict[tuple[str, int], list[tuple[dict[str, Any], int]]] = {}
        #: first page -> its reading, once it landed.
        self._read: dict[tuple[str, int], tuple[str, str | None]] = {}
        self._rows: list[dict[str, Any]] = []

    @property
    def count(self) -> int:
        return len(self._rows)

    def see(self, row: dict[str, Any], page: int, b64: str) -> tuple[bool, tuple[str, str | None] | None]:
        """``(True, None)`` for the first page with this image (read it);
        ``(False, reading)`` for a later one whose first page's reading has
        landed (write it now); ``(False, None)`` for a later one written when
        that reading lands (:meth:`landed`)."""
        key = hashlib.sha256(b64.encode("ascii")).hexdigest()
        at = (str(row["id"]), page)
        with self._lock:
            first = self._first.setdefault(key, at)
            if first == at:
                self._names[at] = str(row.get("name"))
                return True, None
            self._rows.append(
                {"file": str(row.get("name")), "page": page, "first_file": self._names[first], "first_page": first[1]}
            )
            if first in self._read:
                return False, self._read[first]
            self._waiting.setdefault(first, []).append((row, page))
            return False, None

    def landed(self, row: dict[str, Any], page: int, text: str, stop: str | None) -> list[tuple[dict[str, Any], int]]:
        """The pages a reading of ``(row, page)`` is written to: that page and
        every later page with its image seen so far."""
        at = (str(row["id"]), page)
        with self._lock:
            self._read[at] = (text, stop)
            return [(row, page), *self._waiting.pop(at, [])]

    def record(self) -> dict[str, Any]:
        return {"pages": len(self._rows), "repeats": list(self._rows)}
