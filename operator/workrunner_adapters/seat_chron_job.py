"""Carry one medical chronology waiting on a firm's seat through the work runner, in the firm's workspace.

Called by seat_job ``run_job`` for a job of the chronology lane's own queue (a
chronology whose lane the seat's old route no longer runs waits there,
``lane_unproven``). One SITTING is one run of this driver, inside the claim's
wall clock; a chronology of thousands of pages takes several.

At every sitting:

1. The envelope is read once and kept in the job's home (``envelope.json``):
   the matter, each client (a joint matter's clients are one runner job each,
   in a runner state of their own, run one after the other), the request's
   message id, an update's block.
2. The seat's limits are read again (seat_chron ``chron_facts``): the per-job
   cap is each client's runner job's cost cap (divided among the clients), the
   month's budget left is the runner's allowance (one chronology runs at a
   time on a workspace, so it is exact), the cycle's pages left with the overage
   pages SMD approved for this job are the kind's ``pages_left``. Reaching the cap or the month's budget ends the
   sitting held (``cost_limit:<setting>``), mailed to team@, never a question
   to the firm.
3. Before the matter is pulled, the disk floor: free space on the volume at
   least twice the matter's bytes plus 4 GB, else ``no_space`` and nothing is
   taken. Then the seat row is taken (MEDCHRON_JOB_RUNNING, ``workrunner``).
4. The inputs are laid out once on the volume (``<home>/inputs``): the matter's
   files, the records manifest with page texts and images (chron_records.py),
   the library and rules, and for an update the covered set.
5. The runner drives each client's job. At every new batch boundary the seat's
   progress line is written. PAUSE_BEFORE_S before the claim's wall a drain is
   asked, the running step stops at its next batch boundary, and the sitting
   ends ``continue:<marker>``, as does a usage limit met after progress. The
   pickup runs the next sitting at its next tick; three sittings at one marker
   hold it. A sitting in which nothing moved because every account was at its
   usage limit ends ``waiting_usage:<marker>`` instead: never a stall, offered
   again after the limit's wait. Every progress note, and the note any held
   or continued ending leaves, carries the job's recorded cost so far
   (``--cents``), so the month budget sees a running job.
6. No question the kind asks is sent to the firm (its answer cannot be read by
   code yet): each ends the sitting held for SMD, the seat row still taken and
   its last progress line kept (the code is in the ending), with the same ending every
   sitting until its cause is gone: ``waiting_allowance:<pages>_pages,<left>_left,
   <approved>_approved`` (the row held on the allowance once), or
   ``needs_smd:<code>``. chron_waits.py says what clears each.
7. Every client finished: the files filed, read back, are recorded once as the
   job's delivery (seat_chron ``chron_deliver``, dry run then confirm), with
   the covered set (only files every page of which is in a settled batch), the
   pages read of each, and the run's own cost.
"""

from __future__ import annotations

import json
import math
import re
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from workrunner.core import drain, intake, spend, store, work
from workrunner.core.registry import Registry
from workrunner.core.runner import Runner
from workrunner.core.runtime import Runtime
from workrunner.ports.model import ModelReply
from workrunner.ports.worker import NOTIONAL, Worker
from workrunner.standins.clock import SystemClock
from workrunner.standins.kit import standin_ports
from workrunner.standins.level import FixedLevel
from workrunner_adapters import chron_delivery, chron_records, seat_job, sitting_end
from workrunner_adapters.chron_waits import (
    GATE_STEPS,
    allowance_gate,
    job_pages,
    ALLOWANCE_QUESTION,
    hold_allowance,
    refresh_if_new_files,
    resume_waiting,
)
from workrunner_adapters.chron_doorway import ChronDoorway
from workrunner_adapters.chron_layout import disk_short, lay_out, s_folders
from workrunner_adapters.chron_inputs import ask_words, unit_inputs
from workrunner_adapters.seat_calls import SeatCall
from workrunner_adapters.seat_home import write_whole

KIND = "medical_chronology"
#: The library ledger's kind for a chronology's base and examples, and the rules' reach.
LIBRARY_KIND = "medical_chronology"
ENVELOPE = "envelope.json"
#: The drain is asked this long before the claim's wall (seat_job WALL_S, counted from this process's start).
PAUSE_BEFORE_S = 2400
COST_QUESTION = "cost_limit"
COST_SETTING = {"cap": "per_job_cap", "allowance": "monthly_budget"}
MARKER_CHARS = re.compile(r"[^a-z0-9_]+")


def as_marker(text: str) -> str:
    """A marker both the seat's stage note (a letter, then a-z 0-9 _, 60 at most) and the pickup's
    ``continue:`` line accept."""
    out = MARKER_CHARS.sub("_", text.lower()).strip("_")
    return (out if out[:1].isalpha() else f"m_{out}")[:60]


def is_chronology(home: Path) -> bool:
    """Whether this job's home is a chronology's: its envelope was kept on a first sitting."""
    return (home / ENVELOPE).is_file()


#: The steps after the batches are read: a pause in one of them adds its own progress to the marker.
BEFORE_WRITING = (None, "library", "inventory", "sort", "pages", "read")


def progress_of(st: store.Store, job_id: int) -> tuple[int, int, int] | None:
    """(batches read, batches planned, pages in the batches read) from the kind's own plan (its ``pages``
    result's ``batches``) and the read runs settled as answers (``read:<n>``); None before the plan."""
    row = st.conn.execute(
        "SELECT result_json FROM step_results WHERE job_id = ? AND step = 'pages' ORDER BY generation DESC LIMIT 1",
        (job_id,),
    ).fetchone()
    batches = (json.loads(row[0]) or {}).get("batches") if row else None
    if not isinstance(batches, list) or not batches:
        return None
    settled = {
        str(key)
        for key, reply in st.conn.execute(
            "SELECT call_key, reply_json FROM calls WHERE job_id = ? AND call_key LIKE 'read:%' "
            "AND reply_json IS NOT NULL",
            (job_id,),
        )
        if work.keeps(ModelReply.from_wire(json.loads(reply)))
    }
    done = [n for n in range(len(batches)) if f"read:{n}" in settled]
    pages = sum(len(batches[n].get("pages") or []) for n in done if isinstance(batches[n], dict))
    return len(done), len(batches), pages


def marker_of(st: store.Store, job_id: int) -> str:
    """How far the job has got, for the pickup (``continue:<marker>``): the seat's own progress text
    (workspace.py ``marker``) once the batches are planned, and past the reading the step reached and its
    settled runs, so a long write or cite that pauses is not read as no progress."""
    row = store.job(st.conn, job_id)
    runs = int(
        st.conn.execute("SELECT COUNT(*) FROM calls WHERE job_id = ? AND reply_json IS NOT NULL", (job_id,)).fetchone()[
            0
        ]
    )
    got = progress_of(st, job_id)
    step = row["cursor_step"]
    if got is None:
        return as_marker(f"{step or 'start'}_{runs}")
    text = f"batches_{got[0]}_of_{got[1]}_pages_{got[2]}"
    if step not in BEFORE_WRITING:
        text += f"_{step}_{runs}"
    return as_marker(text)


class Sitting:
    """One sitting of one chronology job: what the seat said at its start, and its runner states."""

    def __init__(self, job_id: str, home: Path, seat: SeatCall, env: dict[str, Any], facts: dict[str, Any]) -> None:
        self.job_id, self.home, self.seat, self.env, self.facts = job_id, home, seat, env, facts
        self.units: list[dict[str, Any]] = list(env["units"])
        self.update = bool(env.get("update"))
        self.matter = str(env["matter"]["number"])
        self.matter_id = str(env["matter"]["id"])
        self.registry = Registry([seat_job.PACK_KINDS])
        self.last_marker = ""
        self.first_marker = ""
        #: This sitting's allowance check before filing: None until run, "passed", "allowance" or a read's code.
        self.gate: str | None = None
        #: The current client's doorway (its ``no_space`` flag ends the sitting).
        self.doorway: Any = None
        #: The new files' digest when this sitting laid the matter out again for a waiting job; "" otherwise.
        self.refreshed = ""

    def state_dir(self, unit: str) -> Path:
        path = self.home / "state" / unit
        path.mkdir(parents=True, exist_ok=True)
        return path

    def submit_key(self, unit: str) -> str:
        return f"{self.job_id}:{unit}"

    def store_of(self, unit: str) -> store.Store:
        return store.Store(self.state_dir(unit) / "state.db")

    def cents(self) -> int:
        """The job's recorded cost so far, in cents, every client's runner job together: metered spend only, so
        0 for runs on SMD's subscription (what those would have cost stays on the runner's own record)."""
        return math.ceil(sum(self.spent(str(u["unit"])) for u in self.units) / 10_000)

    def spent(self, unit: str) -> int:
        st = self.store_of(unit)
        try:
            return sum(spend.spend_of(st.conn, int(r[0])) for r in st.conn.execute("SELECT id FROM jobs"))
        finally:
            st.conn.close()

    def ran_metered(self) -> bool:
        """Whether any client's runner job settled a work run on a metered key: one that kept no notional
        figure (``workrunner.ports.worker.NOTIONAL``), the mark of a run on the subscription."""
        for u in self.units:
            st = self.store_of(str(u["unit"]))
            try:
                for (reply,) in st.conn.execute("SELECT reply_json FROM calls WHERE settled IS NOT NULL"):
                    usage = (json.loads(reply or "{}") or {}).get("usage") or {}
                    if usage.get(work.WORK_RUN) and NOTIONAL not in usage:
                        return True
            finally:
                st.conn.close()
        return False

    def worked(self) -> bool:
        """Whether any client's runner job has a settled paid call: work done, metered or on the subscription."""
        for u in self.units:
            st = self.store_of(str(u["unit"]))
            try:
                if st.conn.execute("SELECT 1 FROM calls WHERE settled IS NOT NULL LIMIT 1").fetchone():
                    return True
            finally:
                st.conn.close()
        return False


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
    s: Sitting, unit: dict[str, Any], worker: Worker, tools: chron_records.PdfTools, ask: str
) -> tuple[Runner, store.Store, int]:
    """Each client's runner, its store and its runner job (submitted once, under the seat job and the client)."""
    name = str(unit["unit"])
    state = s.state_dir(name)
    ports = standin_ports(state / "standins.db", clock=SystemClock())
    folders = s_folders(s.home / "inputs")
    ports.doorway = ChronDoorway(
        seat=s.seat, matter=s.matter, matter_id=s.matter_id, folders=folders, home=s.home, unit=name,
        state_dir=state, folder=folder_for(s, unit), chronology_id=s.facts.get("chronology_id", ""), tools=tools,
    )  # fmt: skip
    ports.worker = worker
    ports.level = FixedLevel("handles")
    st = store.Store(state / "state.db")
    others = sum(s.spent(str(u["unit"])) for u in s.units if u["unit"] != name)
    month_left = (
        int(s.facts["limits"]["monthly_budget_usd"] * 1_000_000) - int(s.facts["limits"]["month_cents_used"]) * 10_000
    )
    spend.set_allowance(st, max(month_left - others, 0))
    drain.clear(st)  # a sitting that paused for its wall left the flag; this one runs
    cap = int(float(s.facts["limits"]["cap_usd"]) * 1_000_000) // max(len(s.units), 1)
    job_id = intake.submit(
        st, s.registry, kind=KIND, inputs=unit_inputs(s, unit, ask), routine_id=f"seat:{KIND}",
        reply_to=None, now=SystemClock().now(), submit_key=s.submit_key(name), cost_cap_micros=cap,
    )  # fmt: skip
    resume_waiting(s, st, job_id, unit, unit_inputs(s, unit, ask))
    s.doorway = ports.doorway
    return Runner(Runtime(st, s.registry, ports, state), slots=1), st, job_id


def drive(s: Sitting, runner: Runner, st: store.Store, job_id: int, pause_at: float) -> None:
    """The runner to the job's ending, a pause asked at ``pause_at`` (once every step has stopped), or a
    usage limit's wait; the seat's progress line written at each new batch boundary."""
    draining = False
    s.first_marker = marker_of(st, job_id)
    while True:
        if stopped(s, st, job_id):
            return
        runner.tick()
        marker = marker_of(st, job_id)
        if marker != s.last_marker:
            s.last_marker = marker  # the seat's stage note, the continue line's text: never blocks
            s.seat("chron_progress", {"job": s.job_id, "marker": marker, "cents": s.cents()})
        row = store.job(st.conn, job_id)
        if str(row["state"]) not in ("queued", "running"):
            return
        if not draining and time.monotonic() >= pause_at:
            drain.request(st, now=SystemClock().now())
            draining = True
        if draining and not runner.sessions and not runner.to_advance:
            return
        if work.deferral(st.conn, job_id) is not None:
            return  # a run with no time left, or every account at its limit: this sitting gains nothing
        if runner.sessions:
            runner.wait_io(1.0)
        elif runner.idle():
            time.sleep(0.2)


def stopped(s: Sitting, st: store.Store, job_id: int) -> bool:
    """Whether the sitting stops before its next tick: the volume full (a page picture or a cut could not be
    made), or, before anything is filed, the job's pages past what the seat now allows. The caller closes the
    runner, which stops a step already started; nothing is filed after this answers True."""
    if s.doorway is not None and s.doorway.no_space:
        return True
    if s.gate is None and store.job(st.conn, job_id)["cursor_step"] in GATE_STEPS:
        s.gate = allowance_gate(s) or "passed"
    return s.gate not in (None, "passed")


def ending(s: Sitting, st: store.Store, job_id: int) -> str:
    row = store.job(st.conn, job_id)
    deferred = sitting_end.deferred_ending(st.conn, job_id, s.last_marker or "start", s.first_marker)
    if deferred is not None:
        return deferred  # no time left: continue; every account at its limit with nothing moved: waiting_usage
    if str(row["state"]) == "queued":
        return f"continue:{s.last_marker or 'start'}"  # paused before the wall
    cost = st.conn.execute(
        "SELECT limit_hit FROM waits WHERE job_id = ? AND state = 'open' AND wait_kind = 'cost_consent'", (job_id,)
    ).fetchone()
    if cost is not None:
        return f"cost_limit:{COST_SETTING.get(str(cost[0]), 'per_job_cap')}"
    return seat_job.ending(st.conn, job_id)


# -- the sitting ----------------------------------------------------------------------------------


def run_chron(
    job_id: str,
    *,
    home: Path,
    seat: SeatCall,
    make_worker: Callable[[], Worker],
    envelope: dict[str, Any] | None = None,
    tools: chron_records.PdfTools | None = None,
    pause_at: float | None = None,
) -> str:
    """One sitting of one chronology job. Returns the ending code (bin/ops-workrunner-run reads it)."""
    home.mkdir(parents=True, exist_ok=True)
    if envelope is not None and not is_chronology(home):
        write_whole(home / ENVELOPE, json.dumps(envelope))
    env = json.loads((home / ENVELOPE).read_text())
    if seat_job.Registry([seat_job.PACK_KINDS]).get(KIND) is None:
        return f"kind_not_built:{KIND}"
    facts = seat(
        "chron_facts",
        {"job": job_id, "matter_id": str(env["matter"]["id"]), "request_ref": str(env.get("request_ref") or ""),
         "cap_usd": env.get("cap_usd")},
    )  # fmt: skip
    if not facts.get("ok"):
        return f"facts_{facts.get('error')}"
    if not facts["limits"].get("authored", True):
        return "allowance_not_authored"
    approved = seat("chron_approved", {"job": job_id})
    if not approved.get("ok"):
        return f"approved_{approved.get('error')}"
    facts["approved_pages"] = int(approved["approved_pages"])
    names = seat("client_names", {"matter_id": str(env["matter"]["id"])})
    if not names.get("ok"):
        return f"client_names_{names.get('error')}"  # whose a page is is decided against them: never guessed
    facts["clients"] = list(names.get("clients") or [])
    s = Sitting(job_id, home, seat, env, facts)
    if not (home / "inputs" / ".ready").exists():
        short = disk_short(seat, home, s.matter_id)
        if short:
            return short  # nothing taken, nothing pulled
    if s.update:
        facts["chronology_id"] = chronology_id(s)
        if not facts["chronology_id"]:
            return "update_no_delivered_chronology"
    refresh_if_new_files(s)
    taken = seat("chron_take", {"job": job_id})
    if not taken.get("ok"):
        return f"take_{taken.get('error')}"
    tools = tools or chron_records.Poppler()
    why = lay_out(s, tools)
    if why:
        return not_laid_out(s, why)
    end = sit(s, make_worker, tools, pause_at)
    if not end.startswith(("delivered", "could_not_")):
        # Held, waiting or continued: the seat row carries the job's cost as it stands (the month budget).
        s.seat("chron_progress", {"job": job_id, "marker": s.last_marker or "start", "cents": s.cents()})
    return end


def not_laid_out(s: Sitting, why: str) -> str:
    """The inputs could not be laid out (a pull or a full volume). Given back to wait on the seat only when
    no work was done and nothing approved (a take that was never runnable); otherwise the take is kept, so
    an approval and work done are never lost: held ``no_space``, or continued at the next tick. Work done,
    not cents: a run on SMD's subscription costs nothing metered and is work all the same."""
    if not s.worked() and not int(s.facts.get("approved_pages") or 0):
        s.seat("chron_release", {"job": s.job_id})
        return why
    return why if why == "no_space" else f"continue:{as_marker(why)}"


def sit(s: Sitting, make_worker: Callable[[], Worker], tools: chron_records.PdfTools, pause_at: float | None) -> str:
    ask = ask_words(s.env, str(s.facts.get("request_text") or ""))
    pause = pause_at if pause_at is not None else seat_job.STARTED + seat_job.WALL_S - PAUSE_BEFORE_S
    worker = make_worker()
    for unit in s.units:
        s.gate = None  # each client's job is checked against the seat before it files, with every page so far
        runner, st, job_id = runner_for(s, unit, worker, tools, ask)
        runner.start()
        try:
            drive(s, runner, st, job_id, pause)
        finally:
            runner.close()
        end = ending(s, st, job_id)
        st.conn.close()
        if s.doorway is not None and s.doorway.no_space:
            return "no_space"  # held: SMD frees the volume; the next sitting goes on from the same place
        if s.gate == "allowance":
            return hold_allowance(s, job_pages(s))  # nothing filed: the wait, with the figures read just now
        if s.gate not in (None, "passed"):
            return str(s.gate)
        if end != "finished":
            return after(s, unit, end)
    return chron_delivery.deliver(s)


def after(s: Sitting, unit: dict[str, Any], end: str) -> str:
    """A client's job that did not finish this sitting: the ending the pickup reads, and what the seat is told."""
    if end.startswith(("continue:", "waiting_usage:")):
        return end
    if end == "help_usage_limit":
        # The frame's own stop after usage limits in a row: held for SMD like the other waits, one email.
        return "needs_smd:usage_limit"
    if end == f"needs_firm:{ALLOWANCE_QUESTION}":
        return hold_allowance(s)
    if end.startswith("needs_firm:"):
        # Never asked of the firm: held for SMD, one email, the same ending every sitting until the cause is
        # gone. The seat keeps its last progress line; the code is in this ending only.
        return f"needs_smd:{end.split(':', 1)[1]}"
    if end.startswith("could_not_"):
        # A true could-not (allowance declined, no records, a stop): the seat row ends failed with its code.
        s.seat("chron_end", {"job": s.job_id, "code": end_code(end), "cents": s.cents()})
    return end


def end_code(end: str) -> str:
    """The reason code the seat records a could-not under (workspace.py: a letter, then a-z0-9_, 48 at most)."""
    code = re.sub(r"[^a-z0-9_]+", "_", end.removeprefix("could_not_").lower()).strip("_")
    return (code if code[:1].isalpha() else f"code_{code}")[:48] or "could_not"
