"""What was changed in a paper of ours since we delivered it, listed for the Worker when it fetches that paper, so that
the person's own changes are kept (document_deliverables/pages/worker.md, step 12).

Code says that a paper changed and what differs, paragraph by paragraph. It is put beside the last copy we saved of it,
which stands in the home of the request that saved it (bin/ops-sweep keeps that 30 days after delivery). A change of our
own must never read as theirs, so nothing is listed where the paper is, byte for byte, any copy of ours; where what the
seat has as delivered is no copy we hold (SMD corrected it, or the home is gone); where somebody worked on it between our
last save and our look at it; or where that last save was never delivered.

Not told: a change of layout alone, and a change to a file that is no Word file. Neither has words to put side by side.
"""

from __future__ import annotations

import contextlib
import glob
import hashlib
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from records_contract import first_copy
from records_contract.word_compare import compared

#: In a request's home: the lists, which go with the rest of the request at delivery.
FOLDER = "inputs/request/changed-since"
#: Each Word file as it came, ``<id> <name>``: the Worker may have changed the copy it works from.
AS_FETCHED = "case-files/as-fetched"
#: In the home of the request that delivered a paper: the reply's record, which names it, and its bytes as saved.
SENT, FILED = "saves/record-sent.json", "staged/filed"
#: Where a ready-made run leaves what it made (document_deliverables/changes.py), and a request's saves that have no
#: reply yet: its plan, and the mark of each new version sent.
MADE, PLAN, WENT = "*/*/filed", "saves/plan.json", "saves/receipt-file-{}.json"


def path(home: Path, file_id: str) -> Path:
    return home / FOLDER / f"{file_id.replace('/', '_')}.txt"


def note(fetched: bool, home: Path, ids: list[str], row: dict[str, Any], say: Callable[[str], None]) -> bool:
    """After a fetch of ``ids``: what was changed in each we delivered, listed. ``row``: the request as the seat has it
    now, whose ``delivered`` is gone by, never the copy laid with the request, which a correction since is not in.
    ``fetched``, what the fetch came to, is given back as it was: nothing here is a reason to stop the work."""
    for fid in dict.fromkeys(ids):
        with contextlib.suppress(Exception):
            _note(home, fid, row, say)
    return fetched


def _note(home: Path, fid: str, row: dict[str, Any], say: Callable[[str], None]) -> None:
    path(home, fid).unlink(missing_ok=True)  # an earlier fetch's: it is of the copy before this one
    given = [f for f in row.get("delivered") or [] if str(f.get("file_id")) == fid]
    delivered = [str(f.get("sha256")) for f in given]  # the newest is first
    came = next((home / AS_FETCHED).glob(f"{glob.escape(fid)} *"), None)
    if not delivered or came is None or _sha(now := came.read_bytes()) in delivered:
        return
    if _made_here(home, now) or (ours := _last_of_ours(home, fid, delivered)) is None:
        return
    both = compared(ours, now)
    if both.was and both.now and both.lines():
        first_copy._write(path(home, fid), "\n".join(both.listed()) + "\n")
        say(f"CHANGED SINCE WE DELIVERED IT: {fid}. What was changed, paragraph by paragraph: {path(home, fid)}")


def _copies(at: Path) -> list[Path]:
    """Every paper one request saved or had made."""
    return [p for folder in (FILED, MADE) for p in sorted(at.glob(f"{folder}/*")) if p.is_file()]


def _made_here(home: Path, now: bytes) -> bool:
    """Whether the paper is a copy of ours, whichever request made it and whatever its record says or lacks."""
    ours = (p for at in home.parent.iterdir() for p in _copies(at) if p.stat().st_size == len(now))
    return any(p.read_bytes() == now for p in ours)


def _last_of_ours(home: Path, fid: str, delivered: list[str]) -> bytes | None:
    """The last copy we saved of the file, when it was delivered and so was what the seat has on record."""
    saved = [s for at in home.parent.iterdir() if (s := _saved(at, fid))]
    held = {_sha(data): data for _when, at, _sha256, _sent in saved for data in map(Path.read_bytes, _copies(at))}
    if not saved or delivered[0] not in held:
        return None
    _when, _at, sha, sent = max(saved, key=lambda s: s[0])
    return held.get(sha) if sent or sha in delivered else None


def _saved(at: Path, fid: str) -> tuple[float, Path, str, bool] | None:
    """When a request saved the file, as which bytes, and whether its reply said so. A record that is there and cannot be
    read raises, and nothing is listed: it may be of a later copy of ours."""
    sent = (at / SENT).exists()
    record = at / (SENT if sent else PLAN)
    kept = json.loads(record.read_text(encoding="utf-8")) if record.exists() else {}
    for n, f in enumerate(kept.get("files") or []):
        went = record if sent else at / WENT.format(n)
        if f.get("file_id") == fid and went.exists():
            return went.stat().st_mtime, at, str(f.get("sha256")), sent
    return None


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
