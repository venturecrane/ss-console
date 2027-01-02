"""One way to file finished work into a firm's Smokeball (wave 3).

Before this module the filing was written four times: a new dated folder
(``stages/upload.py``, driven by demand and drafting through a stand-in and by
the chronology update), a standing folder (``litigation/deliver.py``, used by
litigation, deadlines and discovery12), a new version of a filed file
(``drafting/revise/versions.py``) and a library file
(``library_setup/file.py``). Each re-coded the send record, the read-back
retries and the full-filename rule, and two disagreed on what a send that
raises means. Now a fix to how a file is sent, recorded, read back or named
lands here once and reaches every task that files a new file. Revise and the
library write over a filed file by id, under their own compare-and-stop, and
keep it; they share the read-back constants and ``remote_sha``.

What every filing here keeps, each one a lesson paid for on a firm's matter:

* **the full filename** (``full_name``): the vendor gives the name and its
  extension in two fields, and some names already carry their extension
  (ss#2914; 6 of 356 rows on one live matter);
* **an intent row before every send** (``SendRecord``): ``add_file`` is a POST
  then a PUT, so a lost response leaves a file on the matter and no trace; a
  name with an intent or a sent row is never sent again by the runner
  (review 2026-10-06, N12). The vendor's listing lags minutes behind an upload,
  so absence from it is never evidence a file is missing (2026-09-24: a second
  copy of a 13-file package);
* **proven, not claimed**: the folder listed until every name is at its byte
  count, then each file downloaded by id and its sha256 compared with the
  bytes built (``proof/readback.py``, 2026-10-13).

THE ONE RULE FOR A SEND THAT RAISES (wave 3; before it the dated folder held
and the standing folder read back). The intent row stays and THAT ONE NAME is
read back by hash; any exception in that read-back counts as not proven. A
proven name is marked sent and the next file is sent. A name not proven stops
the sending: the task holds (exit 3, a person reads the folder), as before. An
update never retires the delivered chronology in an attempt where a send
raised; its resume does.
"""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from records_contract import file_marks

from .proof import readback
from document_deliverables.seat.wire.workspace_seat import SeatPaused

Log = Callable[[str], None]

#: The new-folder filing's exits (``stages/upload.EXITS`` reads them). Only
#: EXIT_SHORT is a wait the daemon re-runs (``requeue.UPLOAD_SHORT``).
EXIT_REFUSED, EXIT_SHORT, EXIT_SEND_UNKNOWN, EXIT_PRE_FLAG = 1, 2, 3, 4


# ---- the filename rule ----------------------------------------------------------------
def folded_ext(row: dict[str, Any]) -> str:
    """The extension lower-cased with its dot, from ``ext`` or else the name."""
    ext = str(row.get("ext") or "").strip().lower()
    if ext and not ext.startswith("."):
        ext = "." + ext
    if ext:
        return ext
    name = str(row.get("name") or "")
    return ("." + name.rsplit(".", 1)[1].lower()) if "." in name else ""


def full_name(row: dict[str, Any], fold: bool = False) -> str:
    """A vendor row's full filename: its name, then its extension unless the
    name already ends with it (any case). Measured on all 356 rows of a live
    matter on 2026-09-24: every ``ext`` carries its leading dot, and 6 names
    already ended with their own extension (an e-signature vendor's), so an
    unconditional join would read a present file as missing (ss#2914, one axis
    over). ``drafting/revise/versions.py`` keeps its own unconditional join
    (left out of this rule in wave 3; the filing goldens' ``revise`` cells
    record the one name shape where the two differ).

    ``fold``: the name stripped and the extension lower-cased, taken from the
    name when ``ext`` is empty (what the negotiation watch matches on)."""
    name, ext = str(row.get("name") or ""), str(row.get("ext") or "")
    if fold:
        name, ext = name.strip(), folded_ext(row)
    return name if not ext or name.lower().endswith(ext.lower()) else name + ext


# ---- no mark of ours in a filed Word file or workbook (records_contract.file_marks) ---------
def ready_bytes(data: bytes) -> bytes:
    """A Word file as it is filed: every mark of ours code can fix scrubbed
    (``file_marks.scrub``: the properties, a drawing's name, the role styles'
    old names). The same bytes when there is nothing to fix."""
    return file_marks.scrub(data)


def ready_file(path: Path) -> bytes:
    """``path``'s bytes, a Word file or workbook made ready in place first (``ready_bytes``).
    Every manifest row and every new version is hashed from these, so the bytes
    proven on the matter are the scrubbed ones. Idempotent."""
    data = Path(path).read_bytes()
    if not file_marks.is_office(Path(path).name):
        return data
    fixed = ready_bytes(data)
    if fixed != data:
        part = Path(path).with_name(f".{Path(path).name}.ready.tmp")
        part.write_bytes(fixed)
        part.replace(path)
    return fixed


def marked(rows: list[dict[str, Any]], log: Log) -> list[str]:
    """The Word files and workbooks in ``rows`` (each with ``name`` and ``local_path``) that
    still carry a mark of ours code cannot scrub, each logged as one
    ``internal_mark_in_file:`` line naming where the mark sits. Read before
    anything is made or sent: such a file is a defect in the code that made it."""
    out = []
    for m in rows:
        if not file_marks.is_office(str(m["name"])):
            continue
        left = file_marks.left_after_scrub(Path(m["local_path"]).read_bytes())
        if left:
            log(f"{file_marks.CODE}: {m['name']}: {file_marks.say(left)}; nothing was filed")
            out.append(str(m["name"]))
    return out


def file_row(seat: Any, matter_id: str, folder_id: str, name: str) -> dict[str, Any] | None:
    """The live vendor row of ``name`` in one folder, or None."""
    for f in seat.list_files(matter_id):
        if str(f.get("folderId") or "") == folder_id and not f.get("deleted") and full_name(f) == name:
            return f
    return None


def top_folder(seat: Any, matter_id: str, name: str) -> dict[str, Any] | None:
    for f in seat.folder_tree(matter_id):
        if str(f.get("name") or "").strip() == name and not f.get("parentId"):
            return f
    return None


# ---- the send record ------------------------------------------------------------------
class SendRecord:
    """Every send record shape on disk, written atomically, every key kept.

    * many files (``runs/<unit>/delivery.json``): ``folder``, ``folder_id``,
      ``files`` (rows ``name, sha256, bytes, sent, confirmed`` plus ``pending``
      while a send's outcome is unknown, ``file_id`` and ``proven`` once read
      back by hash), and on an update ``update`` and the ``replaced`` block;
    * one file in a standing folder (``delivery*.json``): the same facts flat,
      ``folder_id, name, sha256, bytes, pending, sent, confirmed, file_id``."""

    def __init__(self, path: Path, doc: dict[str, Any] | None = None) -> None:
        self.path = path
        self.doc: dict[str, Any] = doc if doc is not None else {}

    @classmethod
    def load(cls, path: Path) -> SendRecord:
        return cls(path, json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {})

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(f".{self.path.name}.tmp")
        tmp.write_text(json.dumps(self.doc, indent=1), encoding="utf-8")
        tmp.replace(self.path)

    # many files
    def files(self) -> list[dict[str, Any]]:
        return list(self.doc.get("files") or [])

    def sent_before(self) -> dict[str, dict[str, Any]]:
        return {str(f.get("name")): f for f in self.files() if f.get("sent") or f.get("confirmed")}

    def pending(self) -> set[str]:
        return {str(f.get("name")) for f in self.files() if f.get("pending")}

    def recorded(self) -> dict[str, dict[str, Any]]:
        """Every row this record says was sent or started, by name."""
        return {str(f.get("name")): f for f in self.files() if f.get("sent") or f.get("pending") or f.get("confirmed")}

    def ours(self) -> set[str]:
        """Every name this record says was sent or started."""
        return set(self.recorded())

    def put(self, name: str, sha: str, nbytes: int, *, pending: bool) -> None:
        """One row, written through: an intent before the send, sent after it."""
        files = [f for f in self.files() if str(f.get("name")) != name]
        row: dict[str, Any] = {"name": name, "sha256": sha, "bytes": nbytes, "sent": not pending, "confirmed": False}
        if pending:
            row["pending"] = True
        files.append(row)
        self.doc["files"] = files
        self.save()

    # the update's retirement of the delivered chronology
    def replaced(self, old: dict[str, Any]) -> dict[str, Any]:
        return self.doc.setdefault("replaced", {"file_id": old["id"], "name": old["name"], "deleted": False})


# ---- the pieces -------------------------------------------------------------------------
@dataclass
class Sent:
    """What one pass of sending the files the matter does not hold yet did."""

    sent: int = 0
    skipped: int = 0
    #: Sends that raised and were then proven on the matter by hash.
    raised: int = 0


def prove_one(
    seat: Any,
    matter_id: str,
    folder_id: str,
    name: str,
    sha: str,
    size: int,
    scratch: Path,
    *,
    tries: int,
    pause: float,
) -> dict[str, Any] | None:
    """The vendor row of ``name`` once it is in the folder at ``size`` and its
    downloaded bytes hash to ``sha``; None when it never got there. Raises
    ``ReadbackMismatch`` when the bytes there are not ours."""
    for attempt in range(tries):
        row = file_row(seat, matter_id, folder_id, name)
        if row is not None and int(row.get("size") or 0) == size:
            got = readback.remote_sha(seat, matter_id, str(row["id"]), scratch)
            if got == sha:
                return row
            if got is not None:
                raise readback.ReadbackMismatch(name, "the read-back bytes differ from the bytes built")
        if attempt + 1 < tries:
            time.sleep(pause)
    return None


# ---- composer 3: a standing folder, one file --------------------------------------------------
class FilingHeld(RuntimeError):
    """A person at the firm decides (a name in the folder this run did not send)."""


class FilingFailed(RuntimeError):
    """The filing could not finish, or the bytes on the matter are not ours."""


def _standing_folder(seat: Any, matter_id: str, folder_name: str, rec: SendRecord, log: Log) -> str:
    folder_id = rec.doc.get("folder_id") or (top_folder(seat, matter_id, folder_name) or {}).get("id")
    if folder_id:
        return str(folder_id)
    created = seat.create_folder(matter_id, folder_name)
    folder_id = str(created.get("id") or created.get("folderId") or "")
    folder_id = folder_id or (top_folder(seat, matter_id, folder_name) or {}).get("id")
    if not folder_id:
        raise FilingFailed("stage_unfinished: file: the filing folder could not be created")
    log(f"created folder '{folder_name}'")
    return str(folder_id)


def _send_once(seat: Any, matter_id: str, folder_id: str, name: str, blob: bytes, rec: SendRecord, log: Log) -> None:
    """The one send, behind its intent row; a name with either row never again."""
    if rec.doc.get("pending") or rec.doc.get("sent"):
        return
    if file_row(seat, matter_id, folder_id, name) is not None:
        raise FilingHeld(f"filing_refused: a file named '{name}' is already in the folder and this run did not send it")
    rec.doc["pending"] = True
    rec.save()
    try:
        seat.add_file(matter_id, folder_id, name, blob)
    except SeatPaused:  # the client paused the Operator: refused before anything was sent, so it is sent after resume
        rec.doc["pending"] = False
        rec.save()
        raise
    except Exception as exc:  # noqa: BLE001 - the outcome is unknown; the intent row stays, never resent, the read-back decides
        log(f"the send raised ({type(exc).__name__}); the read-back decides")
    else:
        rec.doc.update(pending=False, sent=True)
        rec.save()


def file_into_standing_folder(
    seat: Any,
    matter_id: str,
    folder_name: str,
    local: Path,
    data: Path,
    log: Log,
    *,
    tries: int = readback.READBACK_TRIES,
    pause: float = readback.READBACK_PAUSE_SECONDS,
    record: str = "delivery.json",
) -> dict[str, Any]:
    """``local`` into the matter's standing folder ``folder_name`` (created
    when absent), read back and equal by hash: ``{folder_id, file_id, name,
    size, sha256}``. ``record`` names this file's own send record, so a task
    that files several keeps one each and a resume never resends either.
    Raises ``FilingHeld`` or ``FilingFailed``."""
    rec = SendRecord.load(data / record)
    raw = local.read_bytes()
    # A send recorded before this release keeps its bytes (never "changed after a send"); else made ready.
    blob = raw if rec.doc.get("sha256") == hashlib.sha256(raw).hexdigest() else ready_file(local)
    sha, name = hashlib.sha256(blob).hexdigest(), local.name
    if marked([{"name": name, "local_path": str(local)}], log):
        raise FilingFailed(f"{file_marks.CODE}: file: {name} carries a mark of ours; nothing was filed")
    if rec.doc.get("sha256") and rec.doc["sha256"] != sha:
        raise FilingFailed("stage_unfinished: file: the built workbook changed after a send was recorded; not resent")
    folder_id = _standing_folder(seat, matter_id, folder_name, rec, log)
    rec.doc.update(folder_id=folder_id, name=name, sha256=sha, bytes=len(blob))
    rec.save()
    _send_once(seat, matter_id, folder_id, name, blob, rec, log)
    try:
        row = prove_one(seat, matter_id, folder_id, name, sha, len(blob), data, tries=tries, pause=pause)
    except readback.ReadbackMismatch:
        raise FilingFailed(
            "readback_mismatch: file: the read-back bytes differ from the workbook built; "
            "the file on the matter is not the one built here"
        ) from None
    if row is None:
        raise FilingFailed(
            "stage_unfinished: file: the read-back is short after its retries; the file may still be materializing"
        )
    rec.doc.update(confirmed=True, file_id=str(row["id"]))
    rec.save()
    return {"folder_id": folder_id, "file_id": str(row["id"]), "name": name, "size": len(blob), "sha256": sha}


__all__ = [
    "EXIT_PRE_FLAG",
    "EXIT_REFUSED",
    "EXIT_SEND_UNKNOWN",
    "EXIT_SHORT",
    "FilingFailed",
    "FilingHeld",
    "SendRecord",
    "Sent",
    "file_into_standing_folder",
    "file_row",
    "folded_ext",
    "full_name",
    "marked",
    "prove_one",
    "ready_bytes",
    "ready_file",
    "top_folder",
]
