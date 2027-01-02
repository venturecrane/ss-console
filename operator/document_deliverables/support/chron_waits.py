"""What a medical chronology task waits on, and when it goes on: never a question to the firm.

The firm's answer cannot be read by code yet, so no question the kind asks is sent to the firm. Each ends the
sitting held for SMD through the pickup's one email, the code in that ending only (the seat keeps its last
progress line), and with the same ending every sitting until its cause is gone (``resume_waiting``):

- ``over_page_allowance``: the seat row is held on the allowance with its page counts, once for those
  figures (``hold_allowance``), and the sitting ends ``waiting_allowance:<pages>_pages,<left>_left,
  <approved>_approved``. An approval SMD records, or a new cycle, re-runs the task with the new figures.
  On a seat whose customer.yaml sets ``limits.mode: proceed`` it never waits: the setting's
  approval of exactly the pages past the allowance is recorded on the seat (``approve_standing``), billed
  as SMD's would be, and the task goes on in the same sitting. The dollar limits still hold.
- ``example_needed``: ``needs_smd:example_needed`` until the firm's library holds a base and an example.
- ``named_file_not_read``, ``no_new_records``: ``needs_smd:<code>`` until a file the records do not account
  for is on the matter; the matter is then laid out again and the task re-run on it.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
from typing import TYPE_CHECKING, Any

from document_deliverables.runs.core import signals, store
from document_deliverables.runs.standins.clock import SystemClock
from document_deliverables.support import chron_records, firm_answer, handed
from document_deliverables.seat.calls.seat_calls import SeatCall
from document_deliverables.seat.calls.seat_home import write_whole
from document_deliverables.support.sitting_end import read_ending

if TYPE_CHECKING:
    from document_deliverables.seat.calls.seat_chron_task import Sitting

#: The library ledger's kind for a chronology's base and examples.
LIBRARY_KIND = "medical_chronology"
#: Beside a task's inputs: the attorney its files and rules were chosen for (library_choice.Whose).
WHOSE = "whose.json"
ALLOWANCE_QUESTION = "over_page_allowance"
LIBRARY_QUESTION = "example_needed"
#: The questions a new file on the matter can answer (the kind's inventory step asks them).
FILE_QUESTIONS = frozenset({"named_file_not_read", "no_new_records"})


def planned_pages(home: Path, covered: list[str], update: bool) -> int:
    """The pages the task would read: every readable file's, or for an update those no delivery covers."""
    records = home / "inputs" / "records"
    manifest = json.loads((records / chron_records.MANIFEST).read_text(encoding="utf-8"))
    skip = set(chron_records.expand_covered(records, covered)) if update else set()
    return sum(int(f["page_count"]) for f in manifest["files"] if f.get("file_id") not in skip)


def example_arrived(seat: SeatCall, task: dict[str, Any], inputs: Path) -> bool:
    """The firm's library read again, alone: True, with the run's inputs refreshed, once it holds an
    accepted base and a finished example (the kind reads them again when the answered step runs)."""
    fresh = inputs.parent / "recheck"
    shutil.rmtree(fresh, ignore_errors=True)
    (fresh / "base").mkdir(parents=True)
    (fresh / "examples").mkdir()
    try:  # the attorney the task was laid out for, so the refreshed files are the same attorney's
        whose = json.loads((inputs / WHOSE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        whose = None
    # The voice laid again beside the new examples, read only once they have come: the old examples folder,
    # voice and all, is replaced below.
    laid = handed.lay(seat, task["document_class"], fresh / "base", fresh / "examples", handed.chosen(whose),
                      arrived=lambda got: bool(got.get("base") and got.get("examples")))  # fmt: skip
    if not laid["ok"]:
        shutil.rmtree(fresh, ignore_errors=True)
        return False
    for name in ("base", "examples"):
        shutil.rmtree(inputs / name, ignore_errors=True)
        if (inputs / ".ready").exists():
            shutil.move(str(fresh / name), str(inputs / name))
    shutil.rmtree(fresh, ignore_errors=True)
    return True


def answer_wait(
    home: Path,
    task_id: str,
    runner_task: int,
    wait_id: int,
    state_dir: Path | None = None,
    code: str = LIBRARY_QUESTION,
) -> None:
    """The open library question answered through the runner's own signal; applied at its next tick."""
    opened = (runner_task, wait_id, code, 0.0)
    firm_answer.signal(home, task_id, opened, "added to the library", source="library", state_dir=state_dir)


def open_question(st: store.Store, task_id: int) -> str | None:
    row = st.conn.execute(
        "SELECT code FROM waits WHERE job_id = ? AND state = 'open' AND wait_kind = 'client_answer'", (task_id,)
    ).fetchone()
    return None if row is None else str(row[0])


def resume_waiting(s: Sitting, st: store.Store, task_id: int, unit: dict[str, Any], fresh: dict[str, Any]) -> None:
    """A task waiting on a question goes on only once its cause is gone, by the runner's own signals; else it
    stays waiting and the sitting ends as the last did. The firm is never asked (its answer cannot be read
    by code yet): SMD clears the cause.

    - ``over_page_allowance``: re-run with the pages left and approved as the seat reads them now, when they
      moved (an approval recorded, or a new cycle). Nothing has been read; only unpaid steps run again.
    - ``example_needed``: the library read again; a base and an example there now answer it.
    - ``named_file_not_read``, ``no_new_records``: new files on the matter were laid out at this sitting's
      start (``refresh_if_new_files``); the task is re-run on them.
    """
    code = open_question(st, task_id)
    if code is None:
        return
    now, name = SystemClock().now(), str(unit["unit"])
    if code == ALLOWANCE_QUESTION:
        held = json.loads(store.task(st.conn, task_id)["inputs_json"])
        keys = ("pages_left", "allowance_approved_pages")
        if all(fresh.get(k) == held.get(k) for k in keys):
            return
        moved = {k: fresh[k] for k in keys if k in fresh}
        key = f"seat:{s.task_id}:{name}:limits:{fresh['pages_left']}:{fresh.get('allowance_approved_pages', 0)}"
        signals.receive(st, task_id=task_id, idem_key=key, payload={"type": "rerun", "inputs": moved}, now=now)
    elif code == LIBRARY_QUESTION:
        task = {"task_id": s.task_id, "document_class": LIBRARY_KIND}
        if example_arrived(s.seat, task, s.home / "inputs"):
            wait = st.conn.execute("SELECT id FROM waits WHERE job_id = ? AND state = 'open'", (task_id,)).fetchone()
            answer_wait(s.home, s.task_id, task_id, int(wait[0]), s.state_dir(name))
    elif code in FILE_QUESTIONS and s.refreshed:
        key = f"seat:{s.task_id}:{name}:files:{s.refreshed}"
        signals.receive(st, task_id=task_id, idem_key=key, payload={"type": "rerun", "inputs": {}}, now=now)


LISTED = "listed.json"


def note_listed(home: Path, files: list[dict[str, Any]]) -> None:
    """The matter's file ids as listed just before its pull: what a later sitting compares the matter with."""
    write_whole(home / LISTED, json.dumps(sorted(str(f["id"]) for f in files)))


def known_ids(home: Path) -> set[str]:
    path = home / LISTED
    return set(json.loads(path.read_text())) if path.exists() else set()


def refresh_if_new_files(s: Sitting) -> None:
    """A task waiting because a named file could not be read, or an update found nothing new: when the matter
    lists a file it did not list when it was last pulled, the inputs are laid out again (``s.refreshed`` names
    the new files), else nothing is pulled: a file that cannot be pulled is never pulled again every sitting."""
    if not FILE_QUESTIONS & waiting_codes(s) or not (s.home / "inputs" / ".ready").exists():
        return
    listed = s.seat("matter_listing", {"matter_id": s.matter_id})
    new = sorted({str(f["id"]) for f in listed.get("files") or []} - known_ids(s.home))
    if not listed.get("ok") or not new:
        return
    note_listed(s.home, listed["files"])
    inputs = s.home / "inputs"
    for gone in (inputs / ".ready", inputs / "matter", inputs / "records"):
        shutil.rmtree(gone, ignore_errors=True) if gone.is_dir() else gone.unlink(missing_ok=True)
    s.refreshed = hashlib.sha256(",".join(new).encode()).hexdigest()[:16]


def waiting_codes(s: Sitting) -> set[str]:
    codes = set()
    for unit in s.units:
        db = s.home / "state" / str(unit["unit"]) / "state.db"
        if db.exists():
            st = store.Store(db)
            try:
                found = st.conn.execute("SELECT code FROM waits WHERE state = 'open'").fetchall()
            finally:
                st.conn.close()
            codes |= {str(r[0]) for r in found}
    return codes


def saved_counts(s: Sitting) -> dict[str, Any]:
    """What the kind's ``pages`` step saved when it asked: the task's record-and-bill pages (its own count)."""
    for unit in s.units:
        st = s.store_of(str(unit["unit"]))
        try:
            row = st.conn.execute("SELECT value_json FROM checkpoints WHERE step = 'pages'").fetchone()
        finally:
            st.conn.close()
        if row is not None:
            got = json.loads(row[0]) or {}
            if isinstance(got, dict) and isinstance(got.get("pages"), int):
                return got
    return {}


#: The seat's limits setting as the chronology's facts carry it (workspace_broker/task_measures.py).
OVERAGE_PROCEED = "proceed"


def overage_proceeds(s: Sitting) -> bool:
    """Whether the seat's chronology carries ``limits.mode: proceed``."""
    return str(s.facts["limits"].get("overage") or "") == OVERAGE_PROCEED


def _pages(s: Sitting, pages: int | None) -> int:
    """The pages the task reads: the gate's count when given, else what the kind saved, else the plan's."""
    saved = saved_counts(s).get("pages") if pages is None else pages
    return saved if isinstance(saved, int) else planned_pages(s.home, list(s.facts.get("covered") or []), s.update)


def read_pages(s: Sitting) -> int:
    """The pages the task reads, as the allowance counts them (what a crossing record carries)."""
    return _pages(s, None)


def approve_standing(s: Sitting, pages: int | None = None) -> bool:
    """The setting's approval of the task's pages past the allowance, recorded on the seat as SMD's approval is
    (the approval file and its billing row), and the approved pages read back; True when the task may go on.
    The seat writes once: an approval on file that covers the need is already so."""
    pages = _pages(s, pages)
    left = int(s.facts["limits"]["pages_left"])
    need = pages - max(left, 0)
    if need <= 0:
        return True
    got = s.seat("chron_approve_standing", {"task": s.task_id, "need": need, "pages": pages, "left": max(left, 0)})
    if not got.get("ok"):
        return False
    read = s.seat("chron_approved", {"task": s.task_id})
    if not read.get("ok"):
        return False
    s.facts["approved_pages"] = int(read["approved_pages"])
    return True  # the task is driven again once, and its own check of the pages against the seat decides


def hold_allowance(s: Sitting, pages: int | None = None) -> str:
    """Over the page allowance: the seat row held on it with its page counts, once for these figures; the
    sitting waits for SMD's approval (or the next cycle). Nothing is sent to the firm. ``pages``: the pages
    the task reads, when known (the gate's); else what the kind saved when it asked."""
    limits = s.facts["limits"]
    pages = _pages(s, pages)
    left, approved = int(limits["pages_left"]), int(s.facts.get("approved_pages") or 0)
    over = max(pages - max(left, 0) - approved, 0)
    figures = f"{pages}_pages,{left}_left,{approved}_approved"
    marks = s.home / "allowance-held.json"
    held = json.loads(marks.read_text()) if marks.exists() else []
    if figures not in held and over > 0:
        # The row stays running, its reason the wait with these figures; the ops machine sends the one email.
        ask = {"task": s.task_id, "pages": pages, "left": max(left, 0), "over": over}
        got = s.seat("chron_hold_allowance", ask)
        if got.get("ok"):
            write_whole(marks, json.dumps([*held, figures]))
    return f"waiting_allowance:{figures}"


#: The steps at which the task's pages are read again against the seat before anything is filed: the step
#: before the filing, and the filing itself (a sitting that starts there).
GATE_STEPS = ("exhibits", "file")


def task_pages(s: Sitting) -> int:
    """The pages the task reads and the seat will debit: the DISTINCT pages (file, page) every client's runner
    task has planned (its ``pages`` result's batches), counted once however many clients read them, as the
    delivery record counts them (chron_delivery ``matter_rows``). A plan with no batches listed counts its
    own total."""
    distinct: set[tuple[str, int]] = set()
    unlisted = 0
    for unit in s.units:
        st = s.store_of(str(unit["unit"]))
        try:
            row = st.conn.execute(
                "SELECT result_json FROM step_results WHERE step = 'pages' ORDER BY generation DESC LIMIT 1"
            ).fetchone()
        finally:
            st.conn.close()
        result = (json.loads(row[0]) or {}) if row else {}
        pages = [p for b in result.get("batches") or [] if isinstance(b, dict) for p in b.get("pages") or []]
        if pages:
            distinct |= {(str(p.get("file")), int(p.get("page") or 0)) for p in pages if isinstance(p, dict)}
        elif isinstance(result.get("pages"), int) and not isinstance(result.get("pages"), bool):
            unlisted += int(result["pages"])
    return len(distinct) + unlisted


def allowance_gate(s: Sitting) -> str | None:
    """Before anything is filed: the seat's pages left and approved pages read again (a cycle can turn, or
    the figures move, in a task of hours). None when the task's pages fit max(left, 0) + approved; ``allowance``
    when they do not (``s.facts`` then holds the fresh figures, for the wait); else a read's code."""
    facts = s.seat(
        "chron_facts",
        {"task": s.task_id, "matter_id": s.matter_id, "request_ref": str(s.env.get("request_ref") or ""),
         "cap_usd": s.env.get("cap_usd")},
    )  # fmt: skip
    if not facts.get("ok"):
        return read_ending("facts", facts.get("error"))
    approved = s.seat("chron_approved", {"task": s.task_id})
    if not approved.get("ok"):
        return read_ending("approved", approved.get("error"))
    s.facts["limits"] = facts["limits"]
    s.facts["approved_pages"] = int(approved["approved_pages"])
    room = max(int(facts["limits"]["pages_left"]), 0) + int(approved["approved_pages"])
    return None if task_pages(s) <= room else "allowance"
