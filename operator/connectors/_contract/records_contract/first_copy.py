"""Which copy of a client's file a request's work was begun from: the first one its home was given, on record there.

A file fetched again is the client's newer copy, and work made from the older one must not pass as made from it: saved
as the next version, it would undo what the client changed meanwhile. So each fetch says what it brought (:func:`keep`)
and only the first is written down, until the work on that file is to be done again (:func:`start_over`). Both fetches
write it (document_deliverables/support/row_tools.py, document_deliverables/plumbing/files.py), so does whatever lays a newer copy over one the
home was given (:func:`laid_over`), and the save reads it (result_check ``resolve``).
"""

from __future__ import annotations

import glob
import os
import re
from pathlib import Path

#: In a request's home: the sha256 of the first copy of each file, by the file's id; and the copies, ``<id> <name>``.
FIRST, COPIES = "case-files/first", "case-files/files"
#: And a mark for each file a fetch was asked for and did not bring. Beside the records, never in one: a mark there says
#: that the work starts over, and a copy the home was given another way would no longer be held to be its first.
MISSED = "case-files/missed"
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


def not_brought(home: Path, *file_ids: str) -> None:
    """A fetch was asked for these and brought none of them, so the work may say of each that it could not be read. It
    stays said, whatever a later fetch brings."""
    for file_id in file_ids:
        _write(home / MISSED / file_id.replace("/", "_"), "")


def unsure(home: Path, file_id: str) -> bool:
    """Whether what the work saw of it is not on record: a fetch did not bring it, or its work is to be done again."""
    return (home / MISSED / file_id.replace("/", "_")).exists() or marked(home, file_id)
