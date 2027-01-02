"""The far end, re-read: every filed file found by name in its folder, at its
byte count, then DOWNLOADED by its file id and its sha256 compared with the
bytes this task built.

One implementation for every kind of work. Before this the kinds of work read back at four
depths: litigation downloaded and hashed (``litigation/deliver.py``), the
chronology, demand and drafting compared name and size only
(``stages/upload.py``), so a file the vendor stored truncated or swapped at the
same length read as delivered. Name and size come first because they are cheap
and the vendor's index lags an upload by minutes (the listing is retried); the
hash comes last because only bytes prove bytes.

The listing is the seat's ``list_files``, which pages past the vendor's 500-row
cap (``seat.ClientSeat.list_files``); a single page would read a present file
as missing on a large matter.

Two different failures, kept apart on purpose:

* a name that never appeared at its size after the retries. The file may still be
  materializing, and it is never resent: the kinds' intent rows forbid that.
* ``ReadbackMismatch``: the file is there and its bytes are not ours. That is
  wrong content on the firm's matter, never a lag; the task fails and SMD is
  alerted with the file named in the ledger row.
"""

from __future__ import annotations

import hashlib
import time
from pathlib import Path
from typing import Any, Callable

from document_deliverables.matter_file.papers import pull as matter_pull

READBACK_TRIES = 8
READBACK_PAUSE_SECONDS = 15.0


class ReadbackMismatch(RuntimeError):
    """A filed file's downloaded bytes differ from the bytes built."""

    def __init__(self, name: str, why: str) -> None:
        super().__init__(f"read-back mismatch: {name}: {why}"[:400])
        self.name = name
        self.why = why


def vendor_name(row: dict[str, Any]) -> str:
    """The full filename: the one rule, ``tasks/filing.full_name`` (the vendor
    splits name and extension; the measured cases are there)."""
    # Imported here: tasks/filing.py imports this module at its top.
    from ..filing import full_name

    return full_name(row)


def remote_sha(seat: Any, matter_id: str, file_id: str, scratch: Path) -> str | None:
    """The sha256 of one file as the vendor serves it, or None when no download
    URL could be minted (a lag, not a verdict: the caller retries)."""
    url = matter_pull.mint_one(seat, matter_id, str(file_id)).get("url")
    if not url:
        return None
    scratch.mkdir(parents=True, exist_ok=True)
    dest = scratch / f".readback-{file_id}"
    try:
        matter_pull.fetch_one(seat, url, dest, None)
        h = hashlib.sha256()
        with dest.open("rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest()
    finally:
        dest.unlink(missing_ok=True)


def remote_sha_settled(
    seat: Any, matter_id: str, file_id: str, scratch: Path, *, sleep: Callable[[float], None] = time.sleep
) -> str | None:
    """``remote_sha`` with the filing's own tries and pause: None only when no
    download URL could be minted on any try."""
    for attempt in range(READBACK_TRIES):
        if attempt:
            sleep(READBACK_PAUSE_SECONDS)
        got = remote_sha(seat, matter_id, file_id, scratch)
        if got is not None:
            return got
    return None


__all__ = [
    "READBACK_PAUSE_SECONDS",
    "READBACK_TRIES",
    "ReadbackMismatch",
    "remote_sha",
    "remote_sha_settled",
    "vendor_name",
]
