"""The folder entry of each kind a runner-only job can be (readiness_replay ``replay_runner``), by one rule.

THE RULE. The doorway reads only what the saved home already laid out, in the shape that kind's own
rehearsal or sitting laid it out, and nothing else: a document kind's matter files (rehearse_job
``FolderDoorway``), a chronology's laid-out records and case files (case_folder ``CaseDoorway``), a demand's
lay-out (demand_rehearsal ``DemandDoorway``), a records request's listing and the files it opened
(records_rehearsal ``RecordsDoorway``). A seat home keeps them under ``inputs/``, a rehearsal beside its state;
the firm's base, examples and rules are read where the home kept them, else empty. A home that lacks what its
kind's first step needs ends ``missing_input:<what>``, one code per home: never guessed, never fetched.

A job whose saved run was not over (waiting on help, running, queued) has saved answers only up
to its cursor: its replay is judged by whether today's code reaches that step again (``saved_cursor``), and
counted by the old job's state.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from workrunner_adapters import seat_job

#: A saved runner job's states whose answers end at its cursor: the run was not over.
OPEN_STATES = ("waiting_help", "running", "queued")


@dataclass
class Entry:
    """What a home must hold for a kind (``marker``, under its laid-out root) and the doorway over it."""

    marker: str
    missing: str
    build: Callable[[Path, dict[str, Any], Path, Path, Any], Any]


def _library(root: Path, scratch: Path) -> dict[str, Path]:
    """The firm's base, examples and rules as the home kept them (a seat's, a rehearsal's or a case's names)."""
    out: dict[str, Path] = {}
    for key, names in (("firm_base", ("base", "library/base")), ("examples", ("examples", "library/examples",
                                                                              "no-examples"))):  # fmt: skip
        found = next((root / n for n in names if (root / n).is_dir()), None)
        if found is None:
            found = scratch / key
            found.mkdir(parents=True, exist_ok=True)
        out[key] = found
    rules = root / "rules.txt"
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


__all__ = ["DOCUMENTS", "ENTRIES", "OPEN_STATES", "Entry", "entry_of", "laid_out_root", "saved_cursor", "seat_cursor"]
