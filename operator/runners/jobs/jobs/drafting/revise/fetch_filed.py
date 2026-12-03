"""A filed document downloaded by id as the Word file the revision edits, or a
coded stop at ``revise-base`` before anything is paid.

WHY (2026-12-01). A revision of filed responses crashed at ``revise-base``
with ``PackageNotFoundError``: the firm had saved the responses again minutes
before, and the bytes on disk were not a Word package. ``python-docx`` says
"package not found" both for a missing file and for one that is not a .docx
zip, so the job ended ``unexpected`` and a person drafted the change by hand.
Now, by what the bytes are:

* a Word package (a zip): taken as it is;
* nothing, or the storage service's error document in place of the file (a
  version saved moments ago can lag behind its download link): a FRESH link is
  minted and the file read again, up to ``TRIES`` times;
* a word processor's other format (the old binary .doc, RTF):
  ``revise_base_unproven`` naming the format, SMD's (``endings``), the firm
  told nothing. Never converted (review, 2026-12-02): a converted file filed
  back would put .docx bytes in place of the firm's .doc or RTF as a new
  version, and every paragraph a conversion moves is an edit nobody asked for;
* anything else: ``revise_base_unproven`` naming the file, never a crash.

And BEFORE the download (2026-12-03): a unit registered under a name whose
extension is not .docx (both 12-01 bases were registered as .pdf, saved here
as filed.docx and opened as Word) stops with the same named reason, so a PDF
is never saved under a .docx name (``registered_word``).
"""

from __future__ import annotations

import hashlib
import time
import zipfile
from pathlib import Path
from typing import Any

from ...matter import pull as matter_pull
from ..outcome import DraftingFailed

TRIES = 3
PAUSE_SECONDS = 5.0
ZIP = b"PK\x03\x04"
#: What another save of a word processor starts with, and what it is called.
OTHER_FORMATS = (
    (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", "a Word 97-2003 file"),
    (b"{\\rtf", "an RTF file"),
    (b"%PDF-", "a PDF"),
)


#: What a registered extension other than .docx is called in the stop.
_EXTENSIONS = {".pdf": "a PDF", ".doc": "a Word 97-2003 file", ".rtf": "an RTF file"}


def _refused(name: str, what: str) -> DraftingFailed:
    return DraftingFailed(
        f"revise_base_unproven: {name} was last saved as {what}, not a .docx; a new version is never filed "
        "over it in another format; nothing was edited or filed"
    )


def registered_word(file_name: str | None, name: str) -> None:
    """Before any download: a file registered on the matter under an extension
    other than .docx is ``revise_base_unproven``, named as ``word_only`` names
    it. A name with no extension is left to the bytes (``word_only``)."""
    ext = Path(str(file_name or "")).suffix.lower()
    if ext and ext != ".docx":
        raise _refused(name, _EXTENSIONS.get(ext, f"a {ext} file"))


def matter_sha(dest: Path) -> str:
    """The sha256 of the bytes as they sit on the matter."""
    return hashlib.sha256(dest.read_bytes()).hexdigest()


def _kind(head: bytes) -> str | None:
    """What a non-zip save is, when it is a word processor's; None otherwise."""
    for magic, what in OTHER_FORMATS:
        if head.startswith(magic):
            return what
    return None


def _lag(path: Path) -> bool:
    """Nothing, or the storage service's error document, in place of the file."""
    return not path.is_file() or path.stat().st_size == 0 or matter_pull.storage_error_body(path)


def fetch(
    seat: Any, matter_id: str, file_id: str, dest: Path, name: str, *, tries: int = TRIES, pause: float = PAUSE_SECONDS
) -> None:
    """The file by id at ``dest``, its bytes as stored (a lagging read taken
    again). Raises ``DraftingFailed`` (``stage_unfinished``). What the bytes
    are is ``word_only``'s, asked by each caller once the download is done."""
    for attempt in range(tries):
        url = matter_pull.mint_one(seat, matter_id, file_id).get("url")
        if not url:
            raise DraftingFailed(f"stage_unfinished: revise-base: no download could be minted for {name}")
        matter_pull.fetch_one(seat, url, dest, None)
        if not _lag(dest):
            break
        if attempt + 1 < tries:
            time.sleep(pause)
    else:
        raise DraftingFailed(f"stage_unfinished: revise-base: {name} could not be downloaded as a file")


def _word_package(dest: Path) -> bool:
    """A zip whose content types name a Word document's main part: a spreadsheet or another
    archive is a zip too, and python-docx fails on it (12-01, ``set_units.read_base``)."""
    try:
        with zipfile.ZipFile(dest) as z:
            types = z.read("[Content_Types].xml")
    except (zipfile.BadZipFile, KeyError, OSError):
        return False
    return b"wordprocessingml.document.main+xml" in types  # what python-docx opens; a .docm it refuses


def word_only(dest: Path, name: str) -> None:
    """The downloaded file is a .docx python-docx opens, or ``revise_base_unproven``."""
    head = dest.read_bytes()[:16]
    if head.startswith(ZIP) and _word_package(dest):
        return
    what = _kind(head)
    if what is not None:
        raise _refused(name, what)
    raise DraftingFailed(
        f"revise_base_unproven: {name} is not a Word file the revision can open; nothing was edited or filed"
    )


__all__ = ["PAUSE_SECONDS", "TRIES", "fetch", "matter_sha", "registered_word", "word_only"]
