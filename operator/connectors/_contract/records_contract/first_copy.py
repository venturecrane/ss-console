"""Which copy of a client's file a request's work was begun from: the first one its home was given, on record there.

A file fetched again is the client's newer copy, and work made from the older one must not pass as made from it: saved
as the next version, it would undo what the client changed meanwhile. So each fetch says what it brought (:func:`keep`)
and only the first is written down, until the work on that file is to be done again (:func:`start_over`). Both fetches
write it (document_deliverables/support/row_tools.py, document_deliverables/matter_file/files.py), so does whatever lays a newer copy over one the
home was given (:func:`laid_over`), and the save reads it (result_check ``resolve``).
"""

from __future__ import annotations

import glob
import hashlib
import os
import re
from pathlib import Path

#: In a request's home: the sha256 of the first copy of each file, by the file's id; and the copies, ``<id> <name>``.
FIRST, COPIES = "case-files/first", "case-files/files"
#: Every id the request's agents asked a fetch for, one a line, whatever came of it. Only ever added to.
ASKED, FILE_ID = "case-files/asked.txt", re.compile(r"[A-Za-z0-9_-]+")
#: In place of a sha256: the work on the file starts over, and only a copy fetched from now on is its first.
AGAIN = "fetch it again"


def path(home: Path, file_id: str) -> Path:
    return home / FIRST / file_id.replace("/", "_")


def _write(at: Path, text: str) -> None:
    at.parent.mkdir(parents=True, exist_ok=True)
    part = at.with_name(f".{at.name}.{os.getpid()}")
    part.write_text(text, encoding="utf-8")
    part.replace(at)  # whole or not at all: half a sha256 would stop the request


def sha(home: Path, file_id: str) -> str:
    """The first copy's sha256, "" when none is on record. One that cannot be read raises: it is never "none"."""
    try:
        held = path(home, file_id).read_text(encoding="utf-8")
    except FileNotFoundError:
        return ""
    if held != AGAIN and not re.fullmatch(r"[0-9a-f]{64}", held):
        raise ValueError("the record of a first copy is unreadable")
    return "" if held == AGAIN else held


def keep(home: Path, file_id: str, came: str, laid: str = "") -> None:
    """A copy came, ``came`` its sha256: the first, unless one is on record. ``laid``: the sha256 of a copy the home was
    given another way before it, which the work may have been begun from."""
    if not sha(home, file_id):
        _write(path(home, file_id), came if path(home, file_id).exists() else laid or came)


def laid_over(home: Path, file_id: str, was: str) -> None:
    """A newer copy is about to stand in place of one the home was given, ``was`` its sha256, which the work may have
    been begun from. Nothing where a record stands, one to start over included: only a fetch ends that."""
    if not path(home, file_id).exists():
        keep(home, file_id, was)


def marked(home: Path, file_id: str) -> bool:
    """Whether the work on that file is to be done again and no copy has been fetched since."""
    return bool(file_id) and path(home, file_id).exists() and not sha(home, file_id)


def start_over(home: Path, file_id: str) -> None:
    """The work on that file is to be done again from the client's copy as it is now: its copies here go. The record
    first, so one cut short leaves a copy that is no base, never an old record trusted."""
    _write(path(home, file_id), AGAIN)
    for copy in (home / COPIES).glob(f"{glob.escape(file_id)} *"):
        copy.unlink()


def whole(home: Path, file_id: str) -> str:
    """The first copy's sha256 when that very copy is what is here now, else "": none came, its fetch was cut short, a
    newer one took its place or somebody has changed it."""
    held = sha(home, file_id)
    here = [hashlib.sha256(p.read_bytes()).hexdigest() for p in (home / COPIES).glob(f"{glob.escape(file_id)} *")]
    return held if here == [held] else ""


def ask(home: Path, words: list[str]) -> None:
    """These files are about to be asked for: every id in ``words``, on the disk before anything is asked of the seat, so
    no fetch that fails, is refused or is cut short goes unsaid. One that cannot be written raises, and nothing is
    fetched. Words that hold no id are left for the fetch to answer."""
    if ids := [i for word in words for i in FILE_ID.findall(word)]:
        (home / ASKED).parent.mkdir(parents=True, exist_ok=True)
        with (home / ASKED).open("a", encoding="utf-8") as record:
            record.write("\n".join(["", *ids, ""]))  # a line of its own, whatever a write cut short left before it
            record.flush()
            os.fsync(record.fileno())


def asked(home: Path, file_id: str) -> bool:
    """Whether the request ever asked for that file, by the record, or by a copy that came before there was one or by the
    hand route. A record that cannot be read raises: it is never "no"."""
    record = home / ASKED
    return path(home, file_id).exists() or record.exists() and file_id in record.read_text("utf-8").split("\n")
