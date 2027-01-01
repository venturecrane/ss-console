"""Carry one medical chronology waiting on a firm's seat through the workspace, in the firm's workspace.

Called by seat_task ``run_task`` for a task of the chronology kind's own queue (a
chronology whose kind of work the seat's old route no longer runs waits there,
``lane_unproven``). One SITTING is one run of this driver, inside the claim's
wall clock; a chronology of thousands of pages takes several.

At every sitting:

1. The envelope is read once and kept in the task's home (``envelope.json``):
   the matter, each client (a joint matter's clients are one runner task each,
   in a runner state of their own, run one after the other), the request's
   message id, an update's block.
2. The seat's limits are read again (seat_chron ``chron_facts``): the per-task
   cap is each client's runner task's cost cap (divided among the clients), the
   month's budget left is the runner's allowance (one chronology runs at a
   time on a workspace, so it is exact), the cycle's pages left with the overage
   pages SMD approved for this task are the kind's ``pages_left``. Reaching the cap or the month's budget ends the
   sitting held (``cost_limit:<setting>``), mailed to team@, never a question
   to the firm.
3. Before the matter is pulled, the disk floor: free space on the volume at
   least twice the matter's bytes plus 4 GB, else ``no_space`` and nothing is
   taken. Then the seat row is taken (MEDCHRON_TASK_RUNNING, ``workrunner``).
4. The inputs are laid out once on the volume (``<home>/inputs``): the matter's
   files, the records manifest with page texts and images (chron_records.py),
   the library and rules, and for an update the covered set.
5. The runner drives each client's task. At every new batch boundary the seat's
   progress line is written. PAUSE_BEFORE_S before the claim's wall a drain is
   asked, the running step stops at its next batch boundary, and the sitting
   ends ``continue:<marker>``, as does a usage limit met after progress. The
   pickup runs the next sitting at its next tick; three sittings at one marker
   hold it. A sitting in which nothing moved because every account was at its
   usage limit ends ``waiting_usage:<marker>`` instead: never a stall, offered
   again after the limit's wait. Every progress note, and the note any held
   or continued ending leaves, carries the task's recorded cost so far
   (``--cents``), so the month budget sees a running task.
6. No question the kind asks is sent to the firm (its answer cannot be read by
   code yet): each ends the sitting held for SMD, the seat row still taken and
   its last progress line kept (the code is in the ending), with the same ending every
   sitting until its cause is gone: ``waiting_allowance:<pages>_pages,<left>_left,
   <approved>_approved`` (the row held on the allowance once), or
   ``needs_smd:<code>``. chron_waits.py says what clears each.
7. Every client finished: the files filed, read back, are recorded once as the
   task's delivery (seat_chron ``chron_deliver``, dry run then confirm), with
   the covered set (only files every page of which is in a settled batch), the
   pages read of each, and the run's own cost.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from document_deliverables.runs.core import drain, intake, kept, spend, store, work
from document_deliverables.runs.core.runner import Runner
from document_deliverables.runs.core.runtime import Runtime
from document_deliverables.runs.ports.model import ModelReply
from document_deliverables.runs.ports.worker import Worker
from document_deliverables.runs.standins.clock import SystemClock
from document_deliverables.runs.standins.kit import standin_ports
from document_deliverables.runs.standins.level import FixedLevel
from document_deliverables.support import (
    chron_delivery,
    chron_records,
    chron_waits,
    direct_model,
    task_measures,
    seat_task,
)
from document_deliverables.support import chron_page_store, sitting
from document_deliverables.support.chron_waits import (
    GATE_STEPS,
    allowance_gate,
    task_pages,
    ALLOWANCE_QUESTION,
    hold_allowance,
    approve_standing,
    overage_proceeds,
    refresh_if_new_files,
    resume_waiting,
)
from document_deliverables.support.chron_doorway import ChronDoorway
from document_deliverables.support.chron_layout import disk_short, lay_out, s_folders
from document_deliverables.support.chron_inputs import ask_words, unit_inputs
from document_deliverables.support.seat_calls import SeatCall
from document_deliverables.support.seat_home import write_whole
from document_deliverables.support.sitting import as_marker
from document_deliverables.support.sitting import end_code as end_code
from document_deliverables.support.sitting_end import read_ending

#: The paid route (the real chronology task a firm's request starts):
#: it runs a model on the key it is given and does not call paid_guard.refuse_on_client_key
#: (paid_guard.py, tests/test_paid_guard.py).
PAID_ROUTE = True

KIND = "medical_chronology"
#: The library ledger's kind for a chronology's base and examples, and the rules' reach.
LIBRARY_KIND = "medical_chronology"
ENVELOPE = "envelope.json"


def is_chronology(home: Path) -> bool:
    """Whether this task's home is a chronology's: its envelope was kept on a first sitting."""
    return (home / ENVELOPE).is_file()


#: The steps after the batches are read: a pause in one of them adds its own progress to the marker.
BEFORE_WRITING = (None, "library", "inventory", "sort", "pages", "read")


def progress_of(st: store.Store, task_id: int) -> tuple[int, int, int] | None:
    """(batches read, batches planned, pages in the batches read) from the kind's own plan (its ``pages``
    result's ``batches``) and the read runs settled as answers (``read:<n>``); None before the plan."""
    row = st.conn.execute(
        "SELECT result_json FROM step_results WHERE job_id = ? AND step = 'pages' ORDER BY generation DESC LIMIT 1",
        (task_id,),
    ).fetchone()
    batches = (json.loads(row[0]) or {}).get("batches") if row else None
    if not isinstance(batches, list) or not batches:
        return None
    settled = {
        str(key)
        for key, reply in st.conn.execute(
            "SELECT call_key, reply_json FROM calls WHERE job_id = ? AND call_key LIKE 'read:%' "
            "AND reply_json IS NOT NULL",
            (task_id,),
        )
        if work.keeps(ModelReply.from_wire(json.loads(reply)))
    }
    done = [n for n in range(len(batches)) if f"read:{n}" in settled]
    pages = sum(len(batches[n].get("pages") or []) for n in done if isinstance(batches[n], dict))
    return len(done), len(batches), pages


def marker_of(st: store.Store, task_id: int) -> str:
    """How far the task has got, for the pickup (``continue:<marker>``): the seat's own progress text
    (workspace.py ``marker``) once the batches are planned, and past the reading the step reached and its
    settled runs, so a long write or cite that pauses is not read as no progress."""
    row = store.task(st.conn, task_id)
    runs = int(
        st.conn.execute(
            "SELECT COUNT(*) FROM calls WHERE job_id = ? AND reply_json IS NOT NULL", (task_id,)
        ).fetchone()[0]
    )
    got = progress_of(st, task_id)
    step = row["cursor_step"]
    if got is None:
        return as_marker(f"{step or 'start'}_{runs}")
    text = f"batches_{got[0]}_of_{got[1]}_pages_{got[2]}"
    if step not in BEFORE_WRITING:
        text += f"_{step}_{runs}"
    return as_marker(text)


class Sitting(sitting.Sitting):
    """One sitting of one chronology task: what the seat said at its start, and each client's runner state."""

    work_kind = "chron"

    def __init__(self, task_id: str, home: Path, seat: SeatCall, env: dict[str, Any], facts: dict[str, Any]) -> None:
        super().__init__(task_id, home, seat, env, facts)
        self.units = list(env["units"])
        self.update = bool(env.get("update"))
        self.matter = str(env["matter"]["number"])
        self.matter_id = str(env["matter"]["id"])
        #: This sitting's allowance check before filing: None until run, "passed", "allowance" or a read's code.
        self.gate: str | None = None
        #: The new files' digest when this sitting laid the matter out again for a waiting task; "" otherwise.
        self.refreshed = ""
        #: The workspace's store of transcribed pages (chron_page_store.py); None without the task runner.
        self.page_store = chron_page_store.open_store()

    def marker(self, st: store.Store, task_id: int) -> str:
        return marker_of(st, task_id)

    def stopped(self, st: store.Store, task_id: int) -> bool:
        """The volume full (a page picture or a cut could not be made), or, before anything is filed, the
        task's pages past what the seat now allows. Nothing is filed after this answers True."""
        if super().stopped(st, task_id):
            return True
        if self.gate is None and store.task(st.conn, task_id)["cursor_step"] in GATE_STEPS:
            self.gate = allowance_gate(self) or "passed"
        return self.gate not in (None, "passed")


# -- the runner -----------------------------------------------------------------------------------


def chronology_id(s: Sitting) -> str:
    """An update's delivered chronology: the id the envelope names, else the newest file on the matter under
    the firm's own chronology name for this client; "" when none is found."""
    named = str((s.env.get("update") or {}).get("chronology_file_id") or "")
    if named:
        return named
    client = str(s.units[0]["client_name"])
    head = str((s.facts.get("names") or {}).get("chronology") or "{CLIENT} - Medical Chronology").split("{MM-DD-YY}")[0]
    want = head.replace("{CLIENT}", client).strip().casefold()
    listed = s.seat("matter_listing", {"matter_id": s.matter_id})
    rows = [f for f in listed.get("files") or [] if str(f.get("name") or "").casefold().startswith(want)]
    rows = [
        f
        for f in rows
        if str(f.get("ext") or "").lstrip(".").lower() == "docx" or str(f.get("name")).lower().endswith(".docx")
    ]
    rows.sort(key=lambda f: str(f.get("updated") or ""))
    return str(rows[-1]["id"]) if rows else ""


def folder_for(s: Sitting, unit: dict[str, Any]) -> str:
    template = str((s.facts.get("names") or {}).get("folder") or "MEDICAL CHRONOLOGY - {CLIENT} {MM-DD-YY}")
    return template.replace("{CLIENT}", str(unit["client_name"])).replace("{MM-DD-YY}", time.strftime("%m-%d-%y"))


def runner_for(
    s: Sitting, unit: dict[str, Any], worker: Worker, tools: chron_records.PdfTools, ask: str,
    pause: float | None = None,
) -> tuple[Runner, store.Store, int]:  # fmt: skip
    """Each client's runner, its store and its runner task (submitted once, under the seat task and the client).
    ``pause``: the sitting's pause point; no batch round is waited on past it (direct_model ``deadline``)."""
    name = str(unit["unit"])
    state = s.state_dir(name)
    ports = standin_ports(state / "standins.db", clock=SystemClock())
    folders = s_folders(s.home / "inputs")
    # One direct model call per single-file run where the wrapper can make one; the firm's batch lever as the
    # seat's chronology reads it (seat_chron ``chron_facts``' ``levers``).
    levers = s.facts.get("levers") or {}
    direct, route = direct_model.for_workspace(
        state, list(levers.get("batch_stages") or []), chron_route=str(levers.get("chron_route") or "direct"),
        deadline=pause, on_wait=s.waiting,
    )  # fmt: skip
    if direct is not None:
        ports.model = direct
    ports.doorway = ChronDoorway(
        seat=s.seat, matter=s.matter, matter_id=s.matter_id, folders=folders, home=s.home, unit=name,
        state_dir=state, folder=folder_for(s, unit), chronology_id=s.facts.get("chronology_id", ""), tools=tools,
        route=route, page_store=s.page_store,
    )  # fmt: skip
    ports.worker = worker
    ports.level = FixedLevel("handles")
    st = store.Store(state / "state.db")
    others = sum(s.spent(str(u["unit"])) for u in s.units if u["unit"] != name)
    month_left = (
        int(s.facts["limits"]["monthly_budget_usd"] * 1_000_000) - int(s.facts["limits"]["month_cents_used"]) * 10_000
    )
    spend.set_allowance(st, max(month_left - others, 0))
    spend.set_proceed(st, chron_waits.overage_proceeds(s))  # the seat's limits.mode: proceed (its facts' overage)
    drain.clear(st)  # a sitting that paused for its wall left the flag; this one runs
    cap = int(float(s.facts["limits"]["cap_usd"]) * 1_000_000) // max(len(s.units), 1)
    task_id = intake.submit(
        st, s.registry, kind=KIND, inputs=unit_inputs(s, unit, ask), routine_id=f"seat:{KIND}",
        reply_to=None, now=SystemClock().now(), submit_key=s.submit_key(name), cost_cap_micros=cap,
    )  # fmt: skip
    resume_waiting(s, st, task_id, unit, unit_inputs(s, unit, ask))
    s.doorway = ports.doorway
    return Runner(Runtime(st, s.registry, ports, state), slots=1), st, task_id


# -- the sitting ----------------------------------------------------------------------------------


def run_chron(
    task_id: str,
    *,
    home: Path,
    seat: SeatCall,
    make_worker: Callable[[], Worker],
    envelope: dict[str, Any] | None = None,
    tools: chron_records.PdfTools | None = None,
    pause_at: float | None = None,
) -> str:
    """One sitting of one chronology task. Returns the ending code (bin/ops-coordinator-run reads it)."""
    home.mkdir(parents=True, exist_ok=True)
    if envelope is not None and not is_chronology(home):
        write_whole(home / ENVELOPE, json.dumps(envelope))
    env = json.loads((home / ENVELOPE).read_text())
    if seat_task.Registry([seat_task.PACK_KINDS]).get(KIND) is None:
        return f"kind_not_built:{KIND}"
    facts = seat(
        "chron_facts",
        {"task": task_id, "matter_id": str(env["matter"]["id"]), "request_ref": str(env.get("request_ref") or ""),
         "cap_usd": env.get("cap_usd")},
    )  # fmt: skip
    if not facts.get("ok"):
        return read_ending("facts", facts.get("error"))
    if not facts["limits"].get("authored", True):
        return "allowance_not_authored"
    approved = seat("chron_approved", {"task": task_id})
    if not approved.get("ok"):
        return read_ending("approved", approved.get("error"))
    facts["approved_pages"] = int(approved["approved_pages"])
    names = seat("client_names", {"matter_id": str(env["matter"]["id"])})
    if not names.get("ok"):
        return read_ending("client_names", names.get("error"))  # whose a page is is decided against them: never guessed
    facts["clients"] = list(names.get("clients") or [])
    s = Sitting(task_id, home, seat, env, facts)
    if not (home / "inputs" / ".ready").exists():
        short = disk_short(seat, home, s.matter_id)
        if short:
            return short  # nothing taken, nothing pulled
    if s.update:
        facts["chronology_id"] = chronology_id(s)
        if not facts["chronology_id"]:
            return "update_no_delivered_chronology"
    refresh_if_new_files(s)
    taken = seat("chron_take", {"task": task_id})
    if not taken.get("ok"):
        return f"take_{taken.get('error')}"
    tools = tools or chron_records.Poppler()
    why = lay_out(s, tools)
    if why:
        return sitting.not_laid_out(s, why)
    end = sit(s, make_worker, tools, pause_at)
    report_measures(s)
    if not end.startswith(("delivered", "could_not_")) or end.startswith(sitting.END_NOT_WRITTEN):
        # Held, waiting or continued: the seat row carries the task's cost as it stands (the month budget).
        s.note(s.last_marker or "start")
    return end


def report_measures(s: Sitting) -> dict[str, Any]:
    """The chronology's limits as they stood and the pages it reads, on its seat row (task_measures.py), at
    every sitting's end; its cost reaches the row with each note and its delivery."""
    pages = s.pages_read if s.pages_read is not None else chron_waits.read_pages(s)
    limits = task_measures.chronology_limits(s.facts["limits"])
    return task_measures.report(s.seat, "medchron", s.task_id, limits=limits, measures={"pages": pages})


def sit(s: Sitting, make_worker: Callable[[], Worker], tools: chron_records.PdfTools, pause_at: float | None) -> str:
    ask = ask_words(s.env, str(s.facts.get("request_text") or ""))
    pause = sitting.pause_time(pause_at)
    worker = make_worker()
    for unit in s.units:
        end = drive_unit(s, unit, worker, tools, ask, pause)
        if s.doorway is not None and s.doorway.no_space:
            return "no_space"  # held: SMD frees the volume; the next sitting goes on from the same place
        if s.gate == "allowance":
            return hold_allowance(s, task_pages(s))  # nothing filed: the wait, with the figures read just now
        if s.gate not in (None, "passed"):
            return str(s.gate)
        if end != "finished":
            return after(s, unit, end)
    return chron_delivery.deliver(s)


def drive_unit(
    s: Sitting, unit: dict[str, Any], worker: Worker, tools: chron_records.PdfTools, ask: str, pause: float
) -> str:
    """One client's task driven as far as it goes this sitting; its ending. Past the page allowance on a seat
    whose firm set ``proceed`` (chron_waits ``overage_proceeds``), the setting's approval is recorded once and
    the task driven again at once: it never waits for SMD (2026-12-08, the Captain's standing rule)."""
    for turn in (1, 2):
        s.gate = None  # each client's task is checked against the seat before it files, with every page so far
        runner, st, task_id = runner_for(s, unit, worker, tools, ask, pause)
        runner.start()
        try:
            sitting.drive(s, runner, st, task_id, pause)
        finally:
            runner.close()
        keep_pages(s, st, unit, task_id)
        end = sitting.ending(s, st, task_id)
        st.conn.close()
        over = s.gate == "allowance" or end == f"needs_firm:{ALLOWANCE_QUESTION}"
        if not (turn == 1 and over and overage_proceeds(s)):
            return end
        if not approve_standing(s, task_pages(s) if s.gate == "allowance" else None):
            return end  # the seat refused or could not be read: the wait, as without the setting
    return end


def keep_pages(s: Sitting, st: store.Store, unit: dict[str, Any], task_id: int) -> int:
    """Every page the client's task transcribed so far, into the workspace's page store (chron_page_store.py), so
    no later task pays to transcribe it again. At every sitting's end, whatever it ended in; an economy, never a
    gate: a store that cannot be written is passed by."""
    row = st.conn.execute(
        "SELECT result_json FROM step_results WHERE job_id = ? AND step = 'labels' ORDER BY generation DESC LIMIT 1",
        (task_id,),
    ).fetchone()
    labelled = json.loads(row[0]) if row else None
    state = s.state_dir(str(unit["unit"]))

    def texts_of(result: dict[str, Any]) -> dict[str, str]:
        return dict(json.loads(kept.read_kept(state, task_id, result["texts"])))

    try:
        records = s_folders(s.home / "inputs")["records"]
        return chron_page_store.keep(labelled, texts_of, records, s.matter_id, s.page_store)
    except (OSError, ValueError, KeyError, kept.KeptFileRefused):
        return 0


def after(s: Sitting, unit: dict[str, Any], end: str) -> str:
    """A client's task that did not finish this sitting: the allowance question held on the seat's own
    allowance wait, anything else as every kind's (sitting.py ``after``)."""
    if end == f"needs_firm:{ALLOWANCE_QUESTION}":
        return hold_allowance(s)
    return sitting.after(s, end)
