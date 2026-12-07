"""A medical chronology's inputs on the workspace volume: the disk floor, the pull, the records laid out.

Laid out once (``inputs/.ready``) under the job's home: the matter's files, the records manifest
(chron_records.py), the firm's library and rules; for an update, every sitting, the covered set. Before the
pull, the volume must hold twice the matter's bytes plus DISK_SPARE. An update's own earlier delivery (the
files in its chronology's folder) is listed in the manifest's ``own_delivery``.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import TYPE_CHECKING

from workrunner_adapters import chron_records
from workrunner_adapters.chron_waits import note_listed
from workrunner_adapters.seat_calls import SeatCall
from workrunner_adapters.seat_home import note_not_read, write_whole

if TYPE_CHECKING:
    from workrunner_adapters.seat_chron_job import Sitting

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
        return f"listing_{listed.get('error')}"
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
        return f"pull_{pulled.get('error')}"
    not_pulled = list(pulled.get("not_read") or [])
    note_not_read(folders["matter"], s.home, not_pulled)
    library = s.seat(
        "library",
        {"kind": LIBRARY_KIND, "base_dir": str(folders["firm_base"]), "examples_dir": str(folders["examples"])},
    )
    rules = s.seat("rules", {"kind": LIBRARY_KIND, "dest": str(folders["rules"])})
    if not (library.get("ok") and rules.get("ok")):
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
    """An update's own earlier delivery is not records: every file in the delivered chronology's folder (the
    chronology, its notes, worksheet and exhibits cut from the records), listed in ``own_delivery``, so its
    exhibits are never read again as new records and none of it is counted as a file not read."""
    if not s.update:
        return set()
    meta = s.seat("read_sha", {"matter_id": s.matter_id, "file_id": s.facts["chronology_id"]})
    listed = s.seat("matter_listing", {"matter_id": s.matter_id})
    folder = str(meta.get("folder_id") or "")
    if not (meta.get("ok") and listed.get("ok") and folder):
        return {s.facts["chronology_id"]}
    rows = [f for f in listed["files"] if str(f.get("folderId") or "") == folder]
    return {str(f["id"]) for f in rows} | {s.facts["chronology_id"]}


def s_folders(inputs: Path) -> dict[str, Path]:
    return {
        "matter": inputs / "matter",
        "records": inputs / "records",
        "firm_base": inputs / "base",
        "examples": inputs / "examples",
        "rules": inputs / "rules.txt",
        "covered": inputs / "covered.json",
    }
