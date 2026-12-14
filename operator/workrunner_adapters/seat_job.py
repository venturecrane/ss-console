"""Carry one drafting job that waits unrun on a client's seat through the work runner, and back.

    python -m workrunner_adapters.seat_job <job_id> --seat-app hermes-<slug> --repo <checkout>
        --home <dir> [--cap-usd N]

Run on the client's ops workspace by bin/ops-workrunner-run, under ops-job. A
job of a kind whose lane proof is absent waits QUEUED on the seat, unrun
(runners/jobs/jobs/lane_proof.py); that wait is the hand-off. This driver:

1. reads the job's envelope from the seat (matter, the request, the requester,
   the document class) and lays out its inputs in ``<home>/<job>/inputs``: the
   matter's files, the firm's accepted base and examples for the class, and its
   recorded rules;
2. runs the REAL runner on the pack's kind for the class, with a Doorway whose
   filing puts each document on the job's own matter and reads it back by
   sha256 (any other matter is refused), the walled agent as the worker, a
   level that lets this kind file a draft for review, and no ``reply_to``, so
   the runner itself sends nothing;
3. when the job finished: ends the seat's queued job (``jobs.stop``) and
   records the filed documents as its delivery with the Operator's own bound
   reply in the requester's thread (``deliver_by_smd --notify``, dry run, then
   confirm), so nobody at SMD steps in;
4. on any other ending: files and sends nothing more, leaves the seat job
   waiting, and returns the ending as a code for the claim
   (bin/ops-finisher-claim end), which the tick mails to team@ and the hourly
   check shows;
5. a job waiting on the firm (the kind asked its declared question) asks it
   itself, once: the kind's words exactly as the runner composes its
   ``need_something`` message (workrunner/core/responses.py), sent as an SMD
   note in the requester's own thread through the seat's dry run and digest
   (seat_calls ``ask``). Asked, it ends ``asked_firm:<code>``; any failure to
   ask sends nothing more and ends ``needs_firm:<code>``, for SMD to ask. A
   later run of a job asked ``example_needed`` reads the firm's library first,
   before the matter: still no base and example, it ends ``asked_firm`` again
   and sends nothing; both there, it answers the open question through the
   runner's own signal (workrunner/core/signals.py ``answer``) and the job goes
   on. The other questions are answered in the thread: where the workspace
   switches it on (workspaces.json ``workrunner.firm_answers``), each later run
   reads the requester's reply from the thread, judges it by the answer the
   kind declares for the question and answers the question through the same
   signal, or ends ``needs_smd:<code>`` (firm_answer.py); a job asks the firm
   once, and a second question is SMD's. Switched off, they wait for SMD.

A REVISION (lane key ``document-drafter.revise_<class>``) is the same kind run
again on the firm's change: the job's envelope carries ``revise`` (the broker's
routing, workspace_broker/drafting_route.py: the delivered documents by file
id, ``units`` for a set class, ``files`` otherwise, and the attorney notes), and
``request_text`` is the firm's instruction. The delivered documents are fetched
by id as the firm has them now, whoever filed them (the old lane, SMD by hand,
or this driver), into the read target ``delivered``; the kind is submitted with
``revise: true``; a document whose payload ``revises`` one of them is filed as a
new version of that file id, in place (seat_calls ``file_version``), so the next
revision in the thread still finds one document per set; any other document is
filed new in the delivered folder.

A job of a lane with its own queue (a medical chronology) is sitting_lanes.py's; ``--dry`` is dry_sitting.py.

A class whose kind plans its request before drafting (a discovery set: packs/law_ca/documents/planned.py)
also lays out the matter's listing and party records and reads scanned pages from the seat's page store
(seat_order.py); a held plan ends ``needs_smd:<code>``, telling the firm nothing, and a delivered one
carries the plan's fixed reply lines in its delivery record.

A second run of the same job continues the same runner state (the job is
submitted under the seat's job id), so nothing is filed or sent twice, and a
job already delivered is left alone. Prints one line of codes only.
"""

from __future__ import annotations

import argparse
import os
import re
import json
import shutil
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from workrunner.core import intake, responses, spend, store, work
from workrunner.core.registry import Registry
from workrunner.core.runner import Runner
from workrunner.core.runtime import Runtime
from workrunner.ports.worker import Worker
from workrunner.standins.clock import SystemClock
from workrunner.standins.kit import standin_ports
from workrunner.standins.level import FixedLevel
from workrunner_adapters import drafting_levers, firm_answer, form_sets, job_measures, seat_order, seat_reply
from workrunner_adapters.seat_calls import SeatCall
from workrunner_adapters.sitting_end import deferred_ending, marker
from workrunner_adapters.seat_doorway import SeatDoorway as SeatDoorway
from workrunner_adapters.seat_home import keep_as_delivered, note_not_read, second_rounds, write_whole
from workrunner_adapters.seat_revise import KEPT, lay_out_delivered

PACK_KINDS = Path(__file__).resolve().parents[1] / "packs" / "law_ca" / "kinds"
#: The seat's document class -> the pack's kind that does it. A class whose kind the pack does not
#: hold ends the job ``kind_not_built:<class>``, which the claim holds and the tick mails: never a skip.
KIND_OF = {
    "discovery_response": "discovery_responses",
    "discovery_set": "discovery_set",
    "mediation_brief": "mediation_brief",
    # The pack cannot call a kind "memo": that is one of the runner's own words (test_c_names_nothing.py).
    "memo": "legal_memo",
    "depo_outline": "depo_outline",
    # Asked for by the firm on 2026-12-03; each value it states is checked on its cited page (documents/cited.py).
    "pleadings_chart": "pleadings_chart",
    "osc_response": "osc_response",
}
#: Not a drafting class: the chronology lane's own job (seat_chron_job.py), checked against the pack like the rest.
CHRONOLOGY = "medical_chronology"
#: Not a drafting class either: the demand lane's own job (demand_sitting.py), its kind the pack's of the same name.
DEMAND = "demand_letter"
#: Nor the records lane's (records_sitting.py): a colleague's request for documents from one matter's file.
RECORDS = "matter_documents"
#: Nor the negotiation watch's weekday slot (negotiation_sitting.py), its kind the pack's of the same name.
NEGOTIATION = "negotiation_offers"
#: Nor the litigation lane's (litigation_sitting.py), which runs the jobs runner's own litigation job unchanged
#: and so has no kind in the pack: built when its driver is.
LITIGATION = "litigation_status"
#: Beside a job's inputs: the attorney its files and rules were chosen for (library_choice.Whose).
WHOSE = "whose.json"
DEFAULT_CAP_USD = 30.0
SHA256 = re.compile(r"[0-9a-f]{64}")
#: The claim's wall clock (bin/ops-finisher-claim ``WR_WALL``, the same setting), at which
#: bin/ops-workrunner-run stops this process; the runner stops taking steps this long before it, so the
#: filings it has made are delivered inside the wall.
WALL_S = int(os.environ.get("OPS_WORKRUNNER_WALL_SECONDS") or 25200)
DELIVER_MARGIN_S = 1800
#: When this process started: the runner's deadline counts from here, not from the end of the pulls.
STARTED = time.monotonic()
#: The one question a later run can see answered without the firm's reply: the library holds it.
LIBRARY_QUESTION = "example_needed"
#: The discovery set's question for one of the firm's own served form interrogatory sets, answered the same
#: way: once the library holds one on the current form (documents/forms_step.py, form_sets.py).
FORM_QUESTION = "form_example_needed"


def unbuilt(enabled: list[str]) -> list[str]:
    """The switched-on job kinds (``<class>`` or ``revise_<class>``) with no kind in the pack to run them.

    Read at every job, and by a test over workspaces.json, so switching on a class the pack cannot do
    fails before merge and, if it ever reaches a workspace, holds each of its jobs loudly.
    """
    registry = Registry([PACK_KINDS])
    out = []
    for name in enabled:
        if name == LITIGATION:
            from workrunner_adapters import litigation_sitting

            if litigation_sitting.LANE.driver is not None:
                continue
        bare = name.removeprefix("revise_")
        # A demand, a records request and a negotiation slot have no revision kind: only the bare name is built.
        kind = (
            CHRONOLOGY if bare == CHRONOLOGY else name if name in (DEMAND, RECORDS, NEGOTIATION) else KIND_OF.get(bare)
        )
        if kind is None or registry.get(kind) is None:
            out.append(name)
    return out


def folder_name(document_class: str, job_id: str, day: time.struct_time) -> str:
    """The folder a new draft is filed in, named by the drafting lane's own code (jobs/drafting/folder.py),
    so a draft is found where the firm finds the old lane's. The jobs runner is on the path wherever this
    runs: the workspace's PYTHONPATH (bin/ops-workrunner-run) and the tests' conftest."""
    from jobs.drafting import folder  # pyright: ignore[reportMissingImports] - the jobs runner, from this checkout

    return folder.folder_name(folder.TITLES[document_class], folder.date_stamp(day), job_id)


def lay_out(seat: SeatCall, job: dict[str, Any], inputs: Path) -> dict[str, Any]:
    """The run's inputs, once: the matter's files, the accepted base and examples, the recorded rules,
    and for a revision the documents it revises."""
    folders = {"matter_files": inputs / "matter", "firm_base": inputs / "base", "examples": inputs / "examples"}
    folders[form_sets.FOLDER] = inputs / form_sets.FOLDER  # the firm's served court forms (form_sets.py)
    folders["rules"] = inputs / "rules.txt"
    folders[drafting_levers.TARGET] = inputs / drafting_levers.NAME  # the firm's switches, as planned
    seat_reply.lay_out(job, inputs, folders)  # a reply's own job: code's facts about the thread (seat_reply.py)
    delivered = None
    if job.get("revise"):
        folders["delivered"] = inputs / "delivered"
        delivered = lay_out_delivered(seat, job, inputs)
        if "error" in delivered:
            return {"folders": folders, "ok": False, "delivered": None, "error": delivered["error"]}
    if (inputs / ".ready").exists():
        return {"folders": folders, "ok": True, "delivered": delivered}
    for key in ("matter_files", "firm_base", "examples"):
        folders[key].mkdir(parents=True, exist_ok=True)
    # Whose files and rules: the matter's attorney, or one the request names (library_choice.py), decided
    # before anything else is read; an attorney the roster does not list stops the job here, unspent.
    asked = seat("matter_attorney", {"matter_id": job["matter_id"], "request": str(job.get("request_text") or "")})
    if not asked.get("ok"):
        return {"folders": folders, "ok": False, "delivered": delivered, "error": "inputs_not_pulled"}
    whose = dict(asked["whose"])
    if whose.get("hold"):
        return {"folders": folders, "ok": False, "delivered": delivered, "error": str(whose["hold"])}
    (inputs / WHOSE).write_text(json.dumps(whose, sort_keys=True), encoding="utf-8")
    pulled = seat("pull_matter", {"matter_id": job["matter_id"], "dest": str(folders["matter_files"])})
    library = seat(
        "library",
        {
            "kind": job["document_class"],
            "base_dir": str(folders["firm_base"]),
            "examples_dir": str(folders["examples"]),
            "whose": whose,
            "forms_dir": str(folders[form_sets.FOLDER]),
        },
    )
    if pulled.get("error") == "no_space":
        return {"folders": folders, "ok": False, "delivered": delivered, "error": "inputs_no_space"}
    if pulled.get("ok"):
        note_not_read(folders["matter_files"], inputs.parent, list(pulled.get("not_read") or []))
    rules = seat("rules", {"kind": job["document_class"], "dest": str(folders["rules"]), "whose": whose})
    voice = seat("voice", {"kind": job["document_class"], "whose": whose, "dest": str(folders["examples"])})
    # A class whose kind plans its request first: the matter's listing and party records (seat_order.py).
    planned = seat_order.lay_out(seat, job, inputs)
    # The firm's switches (drafting_levers.py), read once here: a job keeps the values it was planned with.
    levers = seat("drafting_levers", {})
    levers = {"ok": True} if levers.get("error") == "no_such_op" else levers  # a seat with no such op: defaults
    if levers.get("ok"):
        drafting_levers.write(inputs, levers)
    ok = all(x.get("ok") for x in (pulled, library, rules, voice, levers)) and planned  # voice: voice_inputs.py
    if ok:
        (inputs / ".ready").write_text("ready\n")
    return {"folders": folders, "ok": ok, "delivered": delivered}


def _drive(runner: Runner, st: store.Store, job_id: int, deadline: float) -> None:
    while time.monotonic() < deadline:
        runner.tick()
        if str(store.job(st.conn, job_id)["state"]) not in ("queued", "running"):
            return
        if work.deferral(st.conn, job_id) is not None:
            return  # a work run with no time left, or every account at its limit: this sitting gains nothing
        if runner.sessions:
            runner.wait_io(1.0)
        elif runner.idle():
            time.sleep(1.0)


def run_runner(home: Path, kind: str, job: dict[str, Any], doorway: SeatDoorway, worker: Worker, cap_usd: float) -> str:
    """The runner on this one job to its ending; returns the ending as a code."""
    state = home / "state"
    state.mkdir(parents=True, exist_ok=True)
    ports = standin_ports(state / "standins.db", clock=SystemClock())
    ports.doorway, ports.worker = doorway, worker
    # Filing a draft on the matter for the firm to review is what this kind does.
    ports.level = FixedLevel("handles")
    st = store.Store(state / "state.db")
    registry = Registry([PACK_KINDS])
    inputs: dict[str, Any] = {"matter": doorway.matter, "ask": str(job["request_text"])}
    inputs |= {**seat_order.submitted(job), **seat_reply.inputs(job)}
    if doorway.delivered is not None:
        inputs["revise"] = True
    job_id = intake.submit(
        st,
        registry,
        kind=kind,
        inputs=inputs,
        routine_id=f"seat:{kind}",
        reply_to=None,  # the runner sends nothing: the seat's own reply goes out on delivery
        now=SystemClock().now(),
        submit_key=str(job["job_id"]),
        cost_cap_micros=int(cap_usd * 1_000_000),
    )
    spend.set_proceed(st, job_measures.lifted(job))  # the seat's limits.mode: proceed, as the queue file carries it
    runner = Runner(Runtime(st, registry, ports, state), slots=1)
    runner.start()
    try:
        first = marker(st.conn, job_id)
        _drive(runner, st, job_id, STARTED + WALL_S - DELIVER_MARGIN_S)
    finally:
        runner.close()
    job_measures.report(doorway.seat, "drafting", str(job["job_id"]), limits={"cap_cents": job_measures.cents(cap_usd)})
    lines = seat_order.coverage(st.conn, job_id)
    if lines:  # the order's fixed reply lines, for the delivery record (finish_delivery)
        write_whole(home / COVERAGE, json.dumps(lines))
    return ending(st.conn, job_id, first)


#: The worker's error code for a run whose output held a credential (worker_cli): the job is held for SMD.
CREDENTIAL_IN_OUTPUT = "credential_in_output"
#: Beside a job's runner state: its order's fixed reply lines, carried in its delivery record (seat_order.py).
COVERAGE = "coverage.json"


def ending(conn: Any, job_id: int, first_marker: str | None = None) -> str:
    row = store.job(conn, job_id)
    state = str(row["state"])
    if state == "finished":
        return "finished"
    deferred = deferred_ending(conn, job_id, marker(conn, job_id), first_marker)
    if deferred is not None:
        return deferred
    wait = conn.execute("SELECT code FROM waits WHERE job_id = ? AND state = 'open'", (job_id,)).fetchone()
    helped = conn.execute(
        "SELECT stop_code, tried FROM help_requests WHERE job_id = ? AND state = 'open'", (job_id,)
    ).fetchone()
    if wait is not None:
        return f"needs_firm:{wait[0]}"
    if helped is not None and CREDENTIAL_IN_OUTPUT in str(helped[1] or ""):
        # A run's output held a credential: nothing of it came back. Named, so the held claim's mail says so.
        return f"help_{CREDENTIAL_IN_OUTPUT}"
    if helped is not None:
        # A held plan waits on SMD and tells the firm nothing (seat_order.py); any other help holds as before.
        return seat_order.ending(str(helped[0])) or f"help_{helped[0]}"
    return f"{state}_{row['reason_code'] or 'none'}"


def open_wait(
    home: Path, job_id: str, *, state_dir: Path | None = None, submit_key: str | None = None
) -> tuple[int, int, str, float] | None:
    """(runner job, wait, question code, deadline) of the seat job's open question to its client, or None.
    ``state_dir`` and ``submit_key``: a lane sitting's own runner state and job key (demand_ask.py)."""
    db = (state_dir or home / "state") / "state.db"
    if not db.exists():
        return None
    st = store.Store(db)
    try:
        row = st.conn.execute(
            "SELECT j.id, w.id, w.code, w.deadline FROM waits w JOIN jobs j ON j.id = w.job_id WHERE j.submit_key = ? "
            "AND w.state = 'open' AND w.wait_kind = 'client_answer' ORDER BY w.id DESC LIMIT 1",
            (submit_key or job_id,),
        ).fetchone()
    finally:
        st.conn.close()
    return None if row is None else (int(row[0]), int(row[1]), str(row[2]), float(row[3]))


def ask_firm(
    seat: SeatCall,
    home: Path,
    job: dict[str, Any],
    kind: str,
    *,
    state_dir: Path | None = None,
    submit_key: str | None = None,
) -> str:
    """Ask the open question in the requester's thread, once. ``asked_firm:<code>``, else ``needs_firm:<code>``.
    The one copy every lane asks through: a lane sitting passes its own runner state and job key (demand_ask.py)."""
    waiting = open_wait(home, str(job["job_id"]), state_dir=state_dir, submit_key=submit_key)
    if waiting is None:
        return "needs_firm:none"
    _, wait_id, code, _ = waiting
    marks = home / "asked.json"
    asked = json.loads(marks.read_text()) if marks.exists() else {}
    kind_def = Registry([PACK_KINDS]).get(kind)
    spec = kind_def.decl.answers.get(code) if kind_def is not None else None
    if f"{code}:{wait_id}" in asked:
        return firm_answer.waiting(code, spec.shape if spec else None)
    if firm_answer.on() and asked:
        return f"needs_smd:{code}"  # the firm was asked once in this job: a second question is SMD's
    ref = str(job.get("message_ref") or "")
    if kind_def is None or code not in kind_def.decl.questions or not ref:
        return f"needs_firm:{code}"  # not the kind's own question, or no thread to ask it in
    decl = kind_def.decl
    ask = {
        "job": str(job["job_id"]),
        "request_ref": ref,
        "text": responses.NEED_PREFIX + responses.question_text(decl, code),
        "approved_by": f"work runner, fixed question {code} of {decl.kind} v{decl.version}",
    }
    dry = seat("ask", {**ask, "confirm": None})
    if not dry.get("ok") or not dry.get("digest"):
        return f"needs_firm:{code}"
    live = seat("ask", {**ask, "confirm": dry["digest"]})
    if not live.get("ok"):
        # The note may be recorded on the seat though the call's answer was lost (an ssh timeout): the
        # same confirm again answers "already recorded" then, so the firm is never asked twice.
        live = seat("ask", {**ask, "confirm": dry["digest"]})
    if not live.get("ok"):
        return f"needs_firm:{code}"
    asked[f"{code}:{wait_id}"] = {"at": time.time(), "asked": live.get("asked")}
    marks.write_text(json.dumps(asked, indent=1))
    return firm_answer.waiting(code, spec.shape if spec else None)


def example_arrived(seat: SeatCall, job: dict[str, Any], inputs: Path) -> bool:
    """The firm's library read again, alone: True, with the run's inputs refreshed, once it holds an
    accepted base and a finished example (the kind's own rule, packs/law_ca/kinds/discovery_responses/
    plugin.py ``_library``, which reads them again when the answered step runs)."""
    fresh = inputs.parent / "recheck"
    shutil.rmtree(fresh, ignore_errors=True)
    (fresh / "base").mkdir(parents=True)
    (fresh / "examples").mkdir()
    args: dict[str, Any] = {
        "kind": job["document_class"],
        "base_dir": str(fresh / "base"),
        "examples_dir": str(fresh / "examples"),
    }
    try:  # the attorney the job was laid out for (lay_out), so the refreshed files are the same attorney's
        args["whose"] = json.loads((inputs / WHOSE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    got = seat("library", args)
    if not got.get("ok") or not got.get("base") or not got.get("examples"):
        shutil.rmtree(fresh, ignore_errors=True)
        return False
    for name in ("base", "examples"):
        shutil.rmtree(inputs / name, ignore_errors=True)
        if (inputs / ".ready").exists():
            shutil.move(str(fresh / name), str(inputs / name))
    shutil.rmtree(fresh, ignore_errors=True)
    return True


def form_arrived(seat: SeatCall, job: dict[str, Any], inputs: Path) -> bool:
    """The firm's library read again for its served court forms: True, with the run's forms refreshed, once
    one is on the revision the filler fills (form_sets.py ``counts``)."""
    fresh = inputs.parent / "recheck-forms"
    shutil.rmtree(fresh, ignore_errors=True)
    for name in ("base", "examples"):
        (fresh / name).mkdir(parents=True)
    args: dict[str, Any] = {"kind": job["document_class"], "base_dir": str(fresh / "base"),
                            "examples_dir": str(fresh / "examples"), "forms_dir": str(fresh / form_sets.FOLDER)}  # fmt: skip
    try:  # the attorney the job was laid out for: ready means a current copy of that attorney's
        args["whose"] = json.loads((inputs / WHOSE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    got = seat("library", args)
    if not got.get("ok") or got.get("forms_ready") is not True:
        shutil.rmtree(fresh, ignore_errors=True)
        return False
    shutil.rmtree(inputs / form_sets.FOLDER, ignore_errors=True)
    if (inputs / ".ready").exists():
        shutil.move(str(fresh / form_sets.FOLDER), str(inputs / form_sets.FOLDER))
    shutil.rmtree(fresh, ignore_errors=True)
    return True


def answer_wait(
    home: Path, job_id: str, runner_job: int, wait_id: int, state_dir: Path | None = None, code: str = LIBRARY_QUESTION
) -> None:
    """The open library question answered through the runner's own signal; applied at its next tick."""
    opened = (runner_job, wait_id, code, 0.0)
    firm_answer.signal(home, job_id, opened, "added to the library", source="library", state_dir=state_dir)


def picked_up(
    seat: SeatCall,
    home: Path,
    job: dict[str, Any],
    *,
    state_dir: Path | None = None,
    submit_key: str | None = None,
    arrived: Callable[[], bool] | None = None,
    kind: str | None = None,
) -> str | None:
    """A job this driver already asked: its waiting ending while it still waits on the firm, or None to run
    it (not asked, its example arrived, or the firm's reply answered the question). ``arrived``: a lane's own
    library re-read (demand_ask.py reads the variant's slot); the document job's by default. ``kind``: the
    pack's kind, whose declaration says what each question's answer is (firm_answer.py, switched on)."""
    job_id = str(job["job_id"])
    waiting = open_wait(home, job_id, state_dir=state_dir, submit_key=submit_key)
    marks = home / "asked.json"
    if waiting is None or not marks.exists():
        return None
    runner_job, wait_id, code, deadline = waiting
    if f"{code}:{wait_id}" not in json.loads(marks.read_text()) or time.time() >= deadline:
        return None  # not asked yet; or past its deadline, which only the runner's own tick ends
    if code == LIBRARY_QUESTION and (arrived() if arrived is not None else example_arrived(seat, job, home / "inputs")):
        answer_wait(home, job_id, runner_job, wait_id, state_dir=state_dir)
        return None
    if code == FORM_QUESTION and form_arrived(seat, job, home / "inputs"):
        answer_wait(home, job_id, runner_job, wait_id, state_dir=state_dir, code=FORM_QUESTION)
        return None
    if not firm_answer.on():
        return f"asked_firm:{code}"
    found = Registry([PACK_KINDS]).get(kind) if kind else None
    return firm_answer.from_thread(seat, home, job, found.decl if found else None, waiting, state_dir=state_dir)


#: The roles a first delivery's document may be filed under: a Word draft, or a court form code filled.
DOCUMENT_ROLES = ("draft", "form")


def record_problem(files: list[dict[str, Any]], *, revision: bool = False) -> str | None:
    """Why the delivery record could not be recorded, before the seat job is stopped for it: every file
    read back (a file id, its sha256), and a draft among them (deliver_by_smd ``parse_record``). A
    revision that changed only exhibits files no draft: there every filing is a new version of a delivered
    file (``revises``), and the recorder accepts that for a revision alone."""
    if any(not f.get("file_id") or not SHA256.fullmatch(str(f.get("sha256") or "")) for f in files):
        return "deliver_unproven_filing"
    # A filed court form (role ``form``, documents/forms_step.py) is the job's document where nothing else is: a
    # request for form interrogatories alone files the form and its note, and no Word draft.
    if any(f["role"] in DOCUMENT_ROLES for f in files) or (revision and all(f.get("revises") for f in files)):
        return None
    return "deliver_no_draft"


def _with_revises(receipt: dict[str, Any]) -> dict[str, Any]:
    """A receipt with the delivered document it is a new version of, as its payload named it (``echo``)."""
    named = receipt.get("revises") or (receipt.get("echo") or {}).get("revises")
    return {**receipt, "revises": named} if named else receipt


def deliver(
    seat: SeatCall, job_id: str, receipts: dict[str, Any], folder_id: str = "", coverage: list[str] | None = None
) -> str:
    """End the seat's job and record the filed documents as its delivery, with the Operator's one reply.

    ``folder_id``: a revision's delivered folder, recorded as before so its next revision routes the same;
    a fresh draft's is the folder its filings made. ``coverage``: a planned job's fixed reply lines (who the
    sets cover and who not, and why), which the seat checks and says in the reply.
    """
    files = [
        {
            "file_id": r.get("file_id"),  # absent on a filing a kill cut short: refused below, nothing stopped
            "name": r.get("name") or r.get("document"),
            "bytes": r.get("bytes"),
            "sha256": r.get("sha256"),
            "role": r.get("role") or "draft",
            **({"revises": r["revises"]} if r.get("revises") else {}),
        }
        for r in (_with_revises(r) for r in receipts.values())
    ]
    if not files:
        return "nothing_filed"
    unproven = record_problem(files, revision=bool(folder_id))
    if unproven:
        return unproven  # the seat job is left waiting, nothing stopped: a filing may be on the matter
    stopped = seat("stop", {"job": job_id})
    if not stopped.get("ok"):
        return f"stop_{stopped.get('error')}"
    record: dict[str, Any] = {"folder_id": folder_id or next(iter(receipts.values()))["folder_id"], "files": files}
    if coverage:
        record["coverage"] = coverage
    dry = seat("deliver", {"job": job_id, "record": record, "confirm": None})
    if dry.get("error") == "already_delivered":
        return "delivered"
    if not dry.get("ok") or not dry.get("digest"):
        return f"deliver_{dry.get('error') or 'no_digest'}"
    live = seat("deliver", {"job": job_id, "record": record, "confirm": dry["digest"]})
    return "delivered" if live.get("ok") else f"deliver_{live.get('error')}"


def run_job(job_id: str, *, home_root: Path, seat: SeatCall, make_worker: Callable[[], Worker], cap_usd: float) -> str:
    """One seat job, start to finish or to the ending a person must see. Returns the ending code."""
    home = home_root / job_id
    home.mkdir(parents=True, exist_ok=True)
    marker = home / "delivered.json"
    if marker.exists():
        return "already_delivered"
    if (home / "finish-filed.json").exists():
        return "finish_in_progress"  # a finish from a dry run is filing this job: a sitting never files beside it
    from workrunner_adapters.sitting_lanes import run_lane  # a chronology's and a records request's drivers

    lane_end, got = run_lane(job_id, home=home, seat=seat, make_worker=make_worker, cap_usd=cap_usd)
    if lane_end is not None:
        return lane_end
    if not got.get("ok"):
        return f"envelope_{got.get('error')}"
    job = got["job"]
    if job.get("job_id") != job_id:
        return "envelope_mismatch"
    klass = str(job.get("document_class"))
    if unbuilt([klass]):
        return f"kind_not_built:{klass}"  # switched on with no kind in the pack: held and mailed, never skipped
    kind = KIND_OF[klass]
    waiting = picked_up(seat, home, job, kind=kind)
    if waiting is not None:
        return waiting  # still waiting on the firm: the library was read, and nothing else
    laid = lay_out(seat, job, home / "inputs")
    if not laid["ok"]:
        return str(laid.get("error") or "inputs_not_pulled")  # a revision that cannot be laid out names why
    matter = str(job.get("matter_number") or job["matter_id"])
    doorway = SeatDoorway(
        seat=seat,
        matter=matter,
        matter_id=str(job["matter_id"]),
        folders=laid["folders"],
        home=home,
        folder=folder_name(klass, job_id, time.localtime()),
        delivered=laid["delivered"],
    )
    try:
        end = run_runner(home, kind, job, doorway, make_worker(), cap_usd)
    except ValueError:
        return f"kind_refused_inputs:{kind}"  # the kind does not take these inputs (a revision it was not built for)
    # A reply's own job: its change handed back once decided, and one that drafts nothing ends (seat_reply.py).
    if replied := seat_reply.after(seat, home, job, end):
        return replied
    if end.startswith("needs_firm:"):
        return ask_firm(seat, home, job, kind)
    if end != "finished":
        # Row g: a stop the kind declares ``handover = true`` opens a hand-over row (handover_stops.py).
        from workrunner_adapters.handover_stops import open_if_declared

        open_if_declared(seat, PACK_KINDS, kind, job, end)
        return end
    return finish_delivery(seat, home, job_id)


def finish_delivery(seat: SeatCall, home: Path, job_id: str) -> str:
    """The filed documents recorded as the job's delivery, from what this job's home holds: its receipts
    (filed.json) and, for a revision, its delivered folder."""
    receipts = json.loads((home / "filed.json").read_text()) if (home / "filed.json").exists() else {}
    kept = home / "inputs" / KEPT
    folder = str(json.loads(kept.read_text()).get("folder_id") or "") if kept.exists() else ""
    covered = json.loads((home / COVERAGE).read_text()) if (home / COVERAGE).exists() else None
    result = deliver(seat, job_id, receipts, folder, covered)
    if result != "delivered":
        return result
    try:
        keep_as_delivered(home)
        write_whole(home / "delivered.json", json.dumps({"job": job_id, "at": time.time()}))
    except OSError:
        # Delivered on the seat whatever this disk says: the run ends delivered, and says the workspace's
        # own marks were not written (bin/ops-workrunner-run ends the claim done all the same).
        return "delivered:not_marked"
    return result


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="python -m workrunner_adapters.seat_job")
    ap.add_argument("job_id")
    ap.add_argument("--seat-app", required=True)
    ap.add_argument("--repo", required=True, help="this workspace's checkout")
    ap.add_argument("--home", required=True, help="where each job's inputs and runner state are kept")
    ap.add_argument("--cap-usd", type=float, default=DEFAULT_CAP_USD)
    return ap


def main(argv: list[str] | None = None) -> int:
    from workrunner_adapters.seat_calls import RealSeat
    from workrunner_adapters.worker_cli import walled

    argv = argv if argv is not None else sys.argv[1:]
    if "--dry" in argv or "--finish-from" in argv:  # writing nothing to the seat, or filing that (dry_sitting.py)
        from workrunner_adapters import dry_sitting

        return dry_sitting.main(argv)
    args = build_parser().parse_args(argv)
    # One job past its share of the machine's memory ends held workrunner_memory_ceiling, named, never a
    # kernel kill that takes the other jobs on the box with it (memory_ceiling.py, 2026-12-09).
    from workrunner_adapters import memory_ceiling

    memory_ceiling.guard(args.job_id)
    # The firm's answer to a job's question is read from its thread only where this workspace switches it on.
    os.environ[firm_answer.ENV] = "1" if firm_answer.switched_on(Path(args.repo), args.seat_app) else "0"
    scratch = Path(args.home) / args.job_id / "readback"
    seat = RealSeat(args.seat_app, Path(args.repo), log=lambda line: print(line, file=sys.stderr), scratch=scratch)
    # No agent run outlives the wall: each is held to the time left before the runner's own deadline.
    deadline = STARTED + WALL_S - DELIVER_MARGIN_S
    end = run_job(
        args.job_id,
        home_root=Path(args.home),
        seat=seat,
        make_worker=lambda: walled(deadline=deadline),
        cap_usd=args.cap_usd,
    )
    pulled = Path(args.home) / args.job_id / "pull.json"
    not_read = json.loads(pulled.read_text()).get("not_read", 0) if pulled.exists() else 0
    second = second_rounds(Path(args.home) / args.job_id, args.job_id)
    print(f"WORKRUNNER_END {args.job_id} {end} not_read={not_read} second={second}")
    return 0 if end in ("delivered", "delivered:not_marked", "already_delivered") else 1


if __name__ == "__main__":
    raise SystemExit(main())
