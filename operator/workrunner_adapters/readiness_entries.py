"""The folder entry of each kind a runner-only job can be (readiness_replay ``replay_runner``), by one rule.

THE RULE. The doorway reads only what the saved home already laid out, in the shape that kind's own
rehearsal or sitting laid it out, and nothing else: a document kind's matter files (rehearse_job
``FolderDoorway``), a chronology's laid-out records and case files (case_folder ``CaseDoorway``), a demand's
lay-out (demand_rehearsal ``DemandDoorway``), a records request's listing and the files it opened
(records_rehearsal ``RecordsDoorway``). A seat home keeps them under ``inputs/``, a rehearsal beside its state;
the firm's base, examples and rules are the seat's as it holds them now (``todays_library``), never the
home's saved copy, for every kind with a library slot of its own. A home that lacks what its
kind's first step needs ends ``missing_input:<what>``, one code per home: never guessed, never fetched.

A job whose saved run was not over (waiting on help, running, queued) has saved answers only up
to its cursor: its replay is judged by whether today's code reaches that step again (``saved_cursor``), and
counted by the old job's state.
"""

from __future__ import annotations

import json
import shutil
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from workrunner_adapters import handed, seat_job

#: A saved runner job's states whose answers end at its cursor: the run was not over.
OPEN_STATES = ("waiting_help", "running", "queued")


@dataclass
class Entry:
    """What a home must hold for a kind (``marker``, under its laid-out root) and the doorway over it."""

    marker: str
    missing: str
    build: Callable[[Path, dict[str, Any], Path, Path, Any], Any]


def _library(root: Path, scratch: Path) -> dict[str, Path]:
    """The firm's base, examples and rules: as the seat holds them now when the replay read them into ``scratch``
    (``todays_library``), else as the home kept them (a seat's, a rehearsal's or a case's names), for a kind whose
    library its own lay-out reads."""
    today = (scratch / TODAY).is_file()
    out: dict[str, Path] = {}
    for key, names in (("firm_base", BASE_NAMES), ("examples", ("examples", "library/examples",
                                                         "no-examples"))):  # fmt: skip
        found = None if today else next((root / n for n in names if (root / n).is_dir()), None)
        if found is None:
            found = scratch / key
            found.mkdir(parents=True, exist_ok=True)
        out[key] = found
    rules = scratch / "rules.txt" if today else root / "rules.txt"
    if not rules.is_file():
        rules = scratch / "rules.txt"
        rules.write_text("", encoding="utf-8")
    out["rules"] = rules
    return out


def _documents(root: Path, inputs: dict[str, Any], scratch: Path, state: Path, tools: Any) -> Any:
    from workrunner_adapters.rehearse_job import FolderDoorway

    folders = {"matter_files": root / "matter", **_library(root, scratch)}
    if (root / "delivered").is_dir():
        folders["delivered"] = root / "delivered"
    return FolderDoorway(matter=str(inputs["matter"]), folders=folders, filed=scratch / "filed", state_dir=state)


def _chronology(root: Path, inputs: dict[str, Any], scratch: Path, state: Path, tools: Any) -> Any:
    from workrunner_adapters import chron_records
    from workrunner_adapters.case_folder import CaseDoorway, laid_out_before

    records = scratch / "records"
    laid_out_before(root, records)  # the saved manifest, its page folders linked, the index built: read only
    folders = {"records": records, **_library(root, scratch)}
    if (root / "delivered").is_dir():
        folders["delivered"] = root / "delivered"
        folders["covered"] = root / "covered.json"
    return CaseDoorway(matter=str(inputs["matter"]), folders=folders, filed=scratch / "filed", state_dir=state,
                       tools=tools or chron_records.Poppler())  # fmt: skip


def _demand(root: Path, inputs: dict[str, Any], scratch: Path, state: Path, tools: Any) -> Any:
    from workrunner_adapters.demand_rehearsal import LAYOUT, DemandDoorway

    folders = {LAYOUT: root / "layout", **_library(root, scratch)}
    return DemandDoorway(matter=str(inputs["matter"]), folders=folders, filed=scratch / "filed", state_dir=state)


def _records(root: Path, inputs: dict[str, Any], scratch: Path, state: Path, tools: Any) -> Any:
    """The listing as it was served; each row's file the copy the old run opened, where it opened one."""
    from workrunner_adapters.records_rehearsal import RecordsDoorway

    opened: dict[str, Path] = {}
    for path in sorted((root / "opened").rglob("*")) if (root / "opened").is_dir() else []:
        if path.is_file():  # opened/<set>/<folder>/<name>, as the doorway laid each opened set
            opened.setdefault(str(Path(*path.relative_to(root / "opened").parts[1:])), path)
    rows = []
    for row in json.loads((root / "listing.json").read_text(encoding="utf-8")):
        rel = str(Path(str(row.get("folder") or "")) / str(row["name"]))
        rows.append({**row, "path": str(opened.get(rel, scratch / "not-opened" / rel))})
    scratch.mkdir(parents=True, exist_ok=True)
    return RecordsDoorway(matter=str(inputs["matter"]), rows=rows, out=scratch)


ENTRIES: dict[str, Entry] = {
    seat_job.CHRONOLOGY: Entry("records/manifest.json", "missing_input:records", _chronology),
    seat_job.DEMAND: Entry("layout", "missing_input:demand_layout", _demand),
    seat_job.RECORDS: Entry("listing.json", "missing_input:listing", _records),
}
DOCUMENTS = Entry("matter", "missing_input:matter_files", _documents)


def entry_of(kind: str) -> Entry | None:
    """The entry of a runner kind: a document kind's, or its own; None for a kind with none (the planner)."""
    if kind in seat_job.KIND_OF.values():
        return DOCUMENTS
    return ENTRIES.get(kind)


def laid_out_root(db: Path, marker: str) -> Path | None:
    """Where the saved home laid its inputs out: a seat's ``inputs/``, or a rehearsal's out beside its state."""
    for root in (db.parent, db.parent.parent, db.parent.parent.parent):
        for where in (root / "inputs", root):
            if (where / marker).exists():
                return where
    return None


def saved_cursor(old: Any, conn: sqlite3.Connection, job: int) -> bool:
    """Whether the replay got back to the step the saved run was at (or past it, or finished)."""
    from workrunner.core import store
    from workrunner.core.registry import Registry

    row = store.job(conn, job)
    if str(row["state"]) == "finished":
        return True
    kind = Registry([seat_job.PACK_KINDS]).get(old.kind)
    order = list(kind.decl.order) if kind is not None else []
    was, now = str(old.cursor_step or ""), str(row["cursor_step"] or "")
    if was not in order or now not in order:
        return was == now and bool(was)
    return order.index(now) >= order.index(was)


def seat_cursor(saved: Path, new_home: Path) -> tuple[str, bool] | None:
    """A seat home's saved run that was not over: (its first open job's state, whether the replay's runner job of
    the same key reached each open job's cursor again). None when every saved job was over."""
    from workrunner_adapters.readiness_finder import rows_of
    from workrunner_adapters.stub_worker import state_dbs

    first, reached = "", True
    for db in state_dbs(saved):
        for old in (r for r in rows_of(db) if r.state in OPEN_STATES):
            first = first or old.state
            new_db = new_home / db.relative_to(saved)
            if not new_db.is_file():
                reached = False
                continue
            conn = sqlite3.connect(f"file:{new_db}?mode=ro", uri=True)
            conn.row_factory = sqlite3.Row
            try:
                got = conn.execute("SELECT id FROM jobs WHERE submit_key = ? ORDER BY id", (old.submit_key,)).fetchone()
                reached = reached and got is not None and saved_cursor(old, conn, int(got[0]))
            finally:
                conn.close()
    return (first, reached) if first else None


#: Marks a replay's scratch whose base, examples and rules are the firm's as the seat holds them now.
TODAY = ".library-today"
#: The ending of a replay whose kind reads the firm's library when the seat's could not be read: an input failure.
LIBRARY_UNREAD = "missing_input:library_today"

#: Where a saved home keeps the firm's base, by the names a seat's, a rehearsal's or a case's home uses.
BASE_NAMES = ("base", "library/base")


def base_dir_of(root: Path | None) -> Path | None:
    """The saved home's base folder, or None when it kept none."""
    return next((root / n for n in BASE_NAMES if (root / n).is_dir()), None) if root is not None else None


def library_kind(kind: str) -> str | None:
    """The firm's library slot a runner kind is laid out from: a document kind's class, a chronology's own; None
    for a kind whose library its own lay-out reads (a demand's variant slot) or that has none."""
    from workrunner_adapters.chron_layout import LIBRARY_KIND

    if kind == seat_job.CHRONOLOGY:
        return LIBRARY_KIND
    return next((c for c, k in seat_job.KIND_OF.items() if k == kind), None)


def todays_library(seat: Any, kind: str, dest: Path, whose: dict[str, Any] | None = None) -> str:
    """The firm's library as the seat holds it now, read by the seat's own ``library``, ``rules`` and ``voice`` reads
    (handed.py) into ``dest`` (``firm_base``, ``examples``, ``rules.txt``; ``whose``: the job's attorney, as its sitting chose), as a
    real sitting lays it out: ``today``, or why not (``today_unread``; ``no_library`` for a kind with no slot of its
    own). A home's saved library is never read in its place: it is an input of its own day, like a saved answer."""
    slot = library_kind(kind)
    if slot is None:
        return "no_library"
    if seat is None:
        return "today_unread"
    for key in ("firm_base", "examples"):
        shutil.rmtree(dest / key, ignore_errors=True)
        (dest / key).mkdir(parents=True)
    (dest / TODAY).unlink(missing_ok=True)
    who = {"whose": whose} if whose else {}
    signer = handed.Signer(whose or None, dict(whose or {}), who)  # the voice laid beside, as a real sitting lays it
    try:
        got = handed.lay(
            seat,
            slot,
            dest / "firm_base",
            dest / "examples",
            signer,
            rules=lambda args: seat("rules", {"kind": slot, "dest": str(dest / "rules.txt"), **args}),
        )
    except Exception:  # noqa: BLE001 - an unreadable library is named, never the replay's end
        return "today_unread"
    if not got["ok"]:
        return "today_unread"
    (dest / TODAY).write_text("today\n", encoding="utf-8")
    return "today"


#: The kind's verdict when the firm's base the seat holds NOW was read and fails the kind's own check: every job of
#: the kind would stop there today, live. A real stop, never a skip (review of #4623).
BLOCKED_BASE = "blocked:base_not_short_form"
#: A stop on the base this replay cannot judge: today's base was not read (or its check could not run), or it passes
#: while the saved home's base, which differs, is what stopped. The replay's input, never the job's verdict.
BASE_UNREAD = "base_unread_today"
BASE_DIFFERS = "base_saved_differs"


def base_reading(base: dict[str, Any]) -> str:
    """What a stop on the firm's base says, from its facts (``base_facts``, saved and today): ``BLOCKED_BASE``, one
    of the input codes above, or "" (the job's own stop)."""
    today, saved = str(base.get("today") or ""), str(base.get("saved") or "")
    if not today.startswith("present=") or today.endswith("picks=unknown"):
        return BASE_UNREAD
    if today.endswith("picks=no"):
        return BLOCKED_BASE
    return BASE_DIFFERS if saved.startswith("present=yes") and saved != today else ""


def blocked_of(swept: dict[str, Any]) -> str:
    """A replay's ``blocked:`` stop, the kind's verdict whatever else ran: the route refuses the kind today."""
    return next(
        (str(r["code"]) for r in swept.get("replays") or [] if str(r.get("code") or "").startswith("blocked:")), ""
    )


def base_facts(folder: Path | None) -> str:
    """Whether a base folder is there, how many Word files it holds, and whether the chronology's short-form check
    picks one (short_form ``choose_base``): codes and counts only, never a file's name."""
    from packs.law_ca.chronology import short_form

    if folder is None or not folder.is_dir():
        return "present=no,docx=0,picks=no"
    docx = sum(1 for f in folder.iterdir() if f.suffix.lower() == ".docx")
    try:
        picked = "yes" if short_form.choose_base(folder)[0] is not None else "no"
    except (OSError, ValueError, KeyError):
        picked = "unknown"  # the check could not run: never read as a base that fails it
    return f"present=yes,docx={docx},picks={picked}"


__all__ = ["DOCUMENTS", "ENTRIES", "LIBRARY_UNREAD", "OPEN_STATES", "BASE_DIFFERS", "BASE_UNREAD", "BLOCKED_BASE", "TODAY", "Entry", "base_dir_of", "base_facts", "entry_of", "laid_out_root",
           "base_reading", "blocked_of", "library_kind", "saved_cursor", "seat_cursor", "todays_library"]  # fmt: skip
