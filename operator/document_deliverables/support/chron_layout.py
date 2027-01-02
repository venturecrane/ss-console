"""A medical chronology's inputs on the workspace volume: the disk floor, the pull, the records laid out.

Laid out once (``inputs/.ready``) under the task's home: the matter's files, the records manifest
(chron_records.py), the firm's library and rules; for an update, every sitting, the covered set. Before the
pull, the volume must hold twice the matter's bytes plus DISK_SPARE. A chronology's own delivery (any file
named like an exhibit and its folder, on every run; an update's chronology folder) is listed in the
manifest's ``own_delivery``.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import TYPE_CHECKING

from records_contract import exhibits as EX
from document_deliverables.support import chron_records, handed
from document_deliverables.support.chron_waits import note_listed
from document_deliverables.seat.calls.seat_calls import SeatCall
from document_deliverables.seat.calls.seat_home import note_not_read, write_whole
from document_deliverables.support.sitting_end import read_ending

if TYPE_CHECKING:
    from document_deliverables.seat.calls.seat_chron_task import Sitting

#: The library ledger's kind for a chronology's base and examples, and the rules' reach.
LIBRARY_KIND = "medical_chronology"
#: Free space before the pull: twice the matter's bytes plus this.
DISK_SPARE = 4 * 1024**3


def _free_bytes(path: Path) -> int:
    return shutil.disk_usage(path).free


def disk_short(seat: SeatCall, home: Path, matter_id: str) -> str | None:
    """None when the volume holds twice the matter plus the spare; else the ending code."""
    listed = seat("matter_listing", {"matter_id": matter_id})
    if not listed.get("ok"):
        return read_ending("listing", listed.get("error"))
    size = sum(int(f.get("size") or 0) for f in listed["files"])
    if _free_bytes(home) < 2 * size + DISK_SPARE:
        return "no_space"
    note_listed(home, listed["files"])
    return None


def lay_out(s: Sitting, tools: chron_records.PdfTools) -> str | None:
    """The sitting's inputs, laid out once (``inputs/.ready``); the covered set every sitting. None, or why not."""
    inputs = s.home / "inputs"
    folders = s_folders(inputs)
    inputs.mkdir(parents=True, exist_ok=True)
    why = None if (inputs / ".ready").exists() else _first_lay_out(s, folders, tools)
    if why is None and s.update:
        # What every delivery covers, read this sitting, with the attachments of a covered email.
        covered = chron_records.expand_covered(folders["records"], list(s.facts.get("covered") or []))
        write_whole(folders["covered"], json.dumps({"covered": covered}))
    return why


def _first_lay_out(s: Sitting, folders: dict[str, Path], tools: chron_records.PdfTools) -> str | None:
    inputs = s.home / "inputs"
    for key in ("matter", "firm_base", "examples"):
        folders[key].mkdir(parents=True, exist_ok=True)
    pulled = s.seat("pull_matter", {"matter_id": s.matter_id, "dest": str(folders["matter"])})
    if pulled.get("error") == "no_space":
        return "no_space"
    if not pulled.get("ok"):
        return read_ending("pull", pulled.get("error"))
    not_pulled = list(pulled.get("not_read") or [])
    note_not_read(folders["matter"], s.home, not_pulled)
    signer = handed.of_matter(s.seat, s.matter_id, str(s.facts.get("request_text") or ""))
    got = handed.lay(
        s.seat,
        LIBRARY_KIND,
        folders["firm_base"],
        folders["examples"],
        signer,
        rules=lambda who: s.seat("rules", {"kind": LIBRARY_KIND, "dest": str(folders["rules"]), **who}),
    )
    if not got["ok"]:
        return "inputs_not_pulled"
    try:
        counts = chron_records.lay_out(
            folders["matter"], folders["records"], tools, not_pulled, own=delivered_folder(s)
        )
    except chron_records.NoSpace:
        return "no_space"
    except OSError as exc:
        return "no_space" if chron_records.no_space(exc) else "records_not_laid_out"
    write_whole(s.home / "records.json", json.dumps(counts))
    (inputs / ".ready").write_text("ready\n")
    return None


def delivered_folder(s: Sitting) -> set[str]:
    """The files on the matter that are a chronology's own delivery, never records, on every run: each file
    named like an exhibit (``Exhibit N - ...``, records_contract.exhibits) and every file in a folder holding
    one, and on an update every file in the delivered chronology's folder (the chronology, its notes, worksheet
    and exhibits). Listed in ``own_delivery``, so none is read again as a record or counted as a file not read
    (2026-12-10: seven exhibits SMD filed by hand sat in the delivered folder, and only an update skipped it)."""
    listed = s.seat("matter_listing", {"matter_id": s.matter_id})
    rows = list(listed.get("files") or []) if listed.get("ok") else []
    folders = {str(f.get("folderId") or "") for f in rows if EX.number_of(str(f.get("name") or "")) is not None}
    own = {str(f["id"]) for f in rows if EX.number_of(str(f.get("name") or "")) is not None}
    own |= {str(f["id"]) for f in rows if str(f.get("folderId") or "") in folders - {""}}
    if not s.update:
        return own
    meta = s.seat("read_sha", {"matter_id": s.matter_id, "file_id": s.facts["chronology_id"]})
    folder = str(meta.get("folder_id") or "")
    if not (meta.get("ok") and listed.get("ok") and folder):
        return own | {s.facts["chronology_id"]}
    return own | {str(f["id"]) for f in rows if str(f.get("folderId") or "") == folder} | {s.facts["chronology_id"]}


def s_folders(inputs: Path) -> dict[str, Path]:
    return {
        "matter": inputs / "matter",
        "records": inputs / "records",
        "firm_base": inputs / "base",
        "examples": inputs / "examples",
        "rules": inputs / "rules.txt",
        "covered": inputs / "covered.json",
    }
