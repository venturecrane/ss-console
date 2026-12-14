"""One past request replayed through today's code at $0: the readiness sweep's replay (readiness_sweep.py).

A SEAT JOB (``replay``) goes through the dry sitting on the stub worker (dry_sitting.py ``run``,
stub_worker.py), the same entry the seat-driven sitting uses (seat_job ``run_job`` through ``DrySeat``): every
seat read goes to the seat, every write is logged and answered as done, nothing is filed or sent, and every
paid path is shut. With a workspace home (``saved``) the stub's answers are that home's saved ones only
(``Answers(strict=True)``): a call today's code makes that the old run never made raises ``Unreplayable``, the
step fails and the sweep counts it ``replay_no_saved_answer``, never an empty reply that might pass. With none
(a job only the seat keeps) nothing is saved: every call gets the stub's empty reply, and each step's own
checks judge it. The replay's home is fresh, holding only a lane's kept envelope: the sitting lays its inputs
out again by the lane's own code through the replay's seat, so the firm's library is the seat's now, never the
saved home's (``fresh_home``); never the old runner state, the delivered marks or an earlier ask. The sitting's wall is the replay's own (``timeout_s``), and the
firm's thread is not read.

A RUNNER-ONLY JOB (``replay_runner``: a rehearsal or a hand-driven run, no seat job behind it) goes through the
runner itself: the same kind, its recorded inputs, its kind's folder entry over what its home laid out
(readiness_entries.py: a document kind's matter files, a chronology's laid-out records, a demand's lay-out, a
records request's listing), filing into the replay's scratch, and the stub held to that runner state's saved
answers. A home lacking what its kind's first step needs ends ``missing_input:<what>``; a kind with no entry
(the planner) ``no_runner_entry:<kind>``; never guessed.

A JOB WHOSE ENVELOPE THE SEAT NO LONGER KEEPS (a delivered one: the seat wipes its queue file and job dir) is
replayed through its envelope rebuilt from its ledger row (readiness_rebuild.py); a home whose folders were
cleaned (seat_home ``keep_as_delivered``) is laid out again through its seat job (``relay``). Every replay reads
the firm's library as the seat holds it now (readiness_entries ``todays_library``), never a home's saved copy. Every seat call is timed (readiness_bound ``Timed``).

A SAVED RUN THAT WAS NOT OVER (waiting on help, running, queued) holds answers only up to its
cursor: either kind of replay is judged by whether today's code reaches that step again (``saved_cursor``),
with the old job's state beside it (``old_state``).
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import time
import traceback
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from workrunner_adapters.readiness_bound import Timed
from workrunner_adapters.readiness_rebuild import RebuiltEnvelope, lanes, record_of
from workrunner_adapters.stub_worker import Answers, StubModel, StubWorker, stub_paths


@contextlib.contextmanager
def replay_wall(timeout_s: float) -> Iterator[None]:
    """The sitting's wall set to ``timeout_s`` from now (the document runner's deadline and the chronology's
    pause both), and the firm's thread not read; all restored after."""
    from workrunner_adapters import firm_answer, seat_job, sitting

    started, pause, env = seat_job.STARTED, sitting.PAUSE_BEFORE_S, os.environ.get(firm_answer.ENV)
    seat_job.STARTED = time.monotonic() + timeout_s - seat_job.WALL_S + seat_job.DELIVER_MARGIN_S
    # The chronology's drain is asked PAUSE_BEFORE_S before the wall (sitting ``pause_at``), the document runner's
    # deadline DELIVER_MARGIN_S before it: held to the one margin, both fall at the replay's own limit. Left at
    # 2400 s against a 1800 s margin, a 600 s replay asked its drain at once (``continue:start_0``, 2026-12-13).
    sitting.PAUSE_BEFORE_S = seat_job.DELIVER_MARGIN_S
    os.environ[firm_answer.ENV] = "0"
    try:
        yield
    finally:
        seat_job.STARTED, sitting.PAUSE_BEFORE_S = started, pause
        if env is None:
            os.environ.pop(firm_answer.ENV, None)
        else:
            os.environ[firm_answer.ENV] = env


def fresh_home(saved: Path, home: Path) -> None:
    """What a first sitting reads from its home, copied: a lane's kept envelope, and never its laid-out inputs.

    A lane lays out its inputs once per home (``.ready``), the firm's library among them (seat_job ``lay_out``,
    chron_layout, demand_sitting ``library``). A copy of a saved home's inputs would sit on the library of that
    home's day, never the firm's now (2026-12-14). So the sitting lays its inputs out again by the lane's own
    code, through the replay's seat, as a seat job re-laid from its record is."""
    home.mkdir(parents=True, exist_ok=True)
    for path in saved.glob("*envelope*.json"):
        shutil.copy2(path, home / path.name)


def whose_of(root: Path) -> dict[str, Any] | None:
    """The attorney a document job's sitting chose (seat_job ``WHOSE``), as its home kept it; None when it kept none."""
    from workrunner_adapters.seat_job import WHOSE

    try:
        got = json.loads((root / WHOSE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return got if isinstance(got, dict) else None


def first_frame(exc: BaseException) -> str:
    """Where the exception was raised: file name, line and function of its innermost frame. Never its message."""
    frames = traceback.extract_tb(exc.__traceback__)
    if not frames:
        return "unknown"
    f = frames[-1]
    return f"{Path(f.filename).name}:{f.lineno} {f.name}"


@dataclass
class Asked:
    """A request as the job's saved runner state holds it: its words, whether it revises, its reference, and a
    demand's deliverables. Kept in the replay's memory alone."""

    ask: str = ""
    revise: bool = False
    ref: str = ""
    wants: list[str] = field(default_factory=list)


def _asking_kinds() -> set[str]:
    """The runner kinds whose saved inputs hold the request's words a rebuilt envelope needs."""
    from workrunner_adapters import seat_job

    return {*seat_job.KIND_OF.values(), seat_job.DEMAND, seat_job.RECORDS}


def asked_of(inputs: dict[str, Any]) -> Asked:
    """The request as one runner job's saved inputs hold it."""
    return Asked(str(inputs.get("ask") or ""), bool(inputs.get("revise")), str(inputs.get("request_ref") or ""),
                 [str(w) for w in inputs.get("wants") or []])  # fmt: skip


def saved_request(dbs: list[Path], job_id: str) -> Asked:
    """The request as the job's saved runner state holds it: the runner job the seat driver submitted for THIS
    seat job (its submit key names the job), never another job's. None of them: nothing saved (``Asked()``), and
    the rebuild reads the seat's own copy or refuses."""
    from workrunner_adapters.readiness_finder import rows_of

    rows = [r for db in dbs for r in rows_of(db) if r.kind in _asking_kinds()]
    mine = [r for r in rows if r.submit_key.split(":")[0] == job_id]
    return asked_of(mine[0].inputs) if mine else Asked()


#: The chronology's stop for a firm base not in the short form (packs/law_ca/chronology/short_form.py ``STOP``).
BASE_STOP = "base_not_short_form"


def base_facts_of(root: Path, out: Path, seat: Any, kind: str, library: str) -> dict[str, str]:
    """For a replay stopped on the firm's base: the saved home's base and today's library base, each as whether
    it is there, its Word files, and whether the short-form check picks one. Codes and counts only."""
    from workrunner_adapters.readiness_entries import base_dir_of, base_facts, todays_library

    today = out / "firm_base" if library in ("today", "snapshot") else None
    if today is None and todays_library(seat, kind, out / "today-library") == "today":
        today = out / "today-library" / "firm_base"
    got = {"saved": base_facts(base_dir_of(root)), "today": base_facts(today) if today else "unread"}
    return {**got, "read_from": "snapshot"} if getattr(seat, "mode", "") == "serve" else got


def _finish(line: dict[str, Any], answers: Answers, questions: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    line["served"] = dict(answers.counts)
    line["no_saved_answer_by_stage"] = dict(answers.missing) if answers.strict else {}
    if answers.fallback:  # every step answered by fallback, counted: such a replay is never a quality pass
        from workrunner_adapters.readiness_fallback import counted

        line["fallback_steps"] = counted(dict(answers.fallbacks), questions or [])
        line["fallback_questions"] = [
            {k: v for k, v in q.items() if k not in ("at", "asked_by")} for q in questions or []
        ]
        marks = [[t, step] for t, step in answers.fallback_marks]
        marks += [[float(q["at"]), str(q.get("asked_by") or "")] for q in questions or [] if "at" in q]
        if marks:  # each fallback by when and by the step it fed: a failure is a wall only on a step fed before it
            line["fallback_marks"] = sorted(marks)
    return line


def sit_answering(args: Any, door: Any, answers: Answers, home: Path, job_id: str) -> tuple[dict[str, Any], list]:
    """The dry sitting; with fallbacks, each firm question it stops on answered by its declared shape
    (readiness_fallback.py) and the sitting run again, up to ``MAX_QUESTIONS``."""
    from workrunner_adapters import dry_sitting, seat_job
    from workrunner_adapters import readiness_fallback as fb

    got = dry_sitting.run(args, door, lambda: StubWorker(answers))
    questions: list[dict[str, Any]] = []
    registry = None
    while answers.fallback and len(questions) < fb.MAX_QUESTIONS and fb.asked(str(got.get("ending") or "")):
        from workrunner.core.registry import Registry

        registry = registry or Registry([seat_job.PACK_KINDS])
        q = fb.answer_open(home, job_id, registry)
        if q is None:
            break
        questions.append(q)
        got = dry_sitting.run(args, door, lambda: StubWorker(answers))
    return got, questions


def replay(
    saved: Path | None,
    job_id: str,
    out: Path,
    seat: Any,
    *,
    timeout_s: float,
    cap_usd: float,
    lane_data: Path,
    dbs: list[Path] | None = None,
    lane: str = "drafting",
    asked: Asked | None = None,
    fallback: bool = False,
) -> dict[str, Any]:
    """One seat job through the dry sitting: on its workspace home's saved answers (or ``dbs``, a runner-only
    job's own state, re-laid through this seat job's matter), or (``saved`` None, a job only the seat keeps) on
    nothing saved. A job whose envelope the seat no longer keeps is replayed through the envelope rebuilt from
    its request record (``RebuiltEnvelope``) and laid out again by the sitting's own read-only pulls. Codes and
    counts only.

    ``lane_data``: the litigation lane's data as the sweep copied it into its own scratch (readiness_sweep
    ``scratch_lane_data``), so a litigation replay never reads or writes the workspace's own (litigation_dry.py)."""
    from workrunner_adapters import dry_sitting

    argv = [job_id, "--dry", "--seat-app", "hermes-replay", "--repo", ".", "--out", str(out), "--cap-usd",
            str(cap_usd), "--litigation-data-from", str(lane_data)]  # fmt: skip
    (out / "home" / job_id).mkdir(parents=True, exist_ok=True)
    if saved is not None:
        fresh_home(saved, out / "home" / job_id)
        argv += ["--answers-from", str(saved)]
    else:
        argv += ["--answers-from", str(out / "no-answers")]  # never the workspace's own ~/workrunner/<job>
    answers = Answers(saved, strict=saved is not None or dbs is not None, fallback=fallback)
    if fallback:
        argv += ["--fallback-answers"]  # refused by the dry sitting on any worker but the stub
    if dbs is not None:
        answers.dbs = list(dbs)
    asked = asked if asked is not None else saved_request(answers.dbs, job_id)
    # A snapshot doorway (readiness_snapshot ``Door``) times its own seat reads: never timed twice.
    timed = seat if getattr(seat, "times_itself", False) else Timed(seat, out)
    door = RebuiltEnvelope(timed, job_id, {"job": job_id}, asked.ask, asked.revise, lane=lane,
                           wants=asked.wants, scratch=out)  # fmt: skip
    args = dry_sitting.build_parser().parse_args(argv)
    args.replay = True  # its manifest is marked: finish_from never files a replay for real
    line: dict[str, Any] = {}
    questions: list[dict[str, Any]] = []
    try:
        with stub_paths(answers), replay_wall(timeout_s):
            got, questions = sit_answering(args, door, answers, out / "home" / job_id, job_id)
        line |= {"ending": str(got.get("ending")), "filed": int(got.get("filed") or 0)}
        line["library"] = "snapshot" if getattr(seat, "mode", "") == "serve" else "today"  # laid by the lane's own code
        line |= {"seat_refusals": list(got.get("seat_refusals") or [])}
    except Exception as exc:  # noqa: BLE001 - a crash in today's code is the finding: named, never re-raised
        line |= {"crash": {"exception": type(exc).__name__, "first_frame": first_frame(exc)}}
    # How the envelope was had, kept when the job ran on it or ended on its envelope. A document-queue probe that
    # found no record for a job another lane's queue or kept copy then ran (a negotiation slot) is not its envelope.
    if door.rebuilt in ("from_record", "kept_copy") or (
        door.rebuilt and str(line.get("ending") or "").startswith("envelope_")
    ):
        line["envelope"] = door.rebuilt
    if door.as_of:
        line["as_of"] = dict(door.as_of)  # read as it stands now, having no history (readiness_revise_set AS_OF)
    if BASE_STOP in str(line.get("ending") or ""):
        from workrunner_adapters.readiness_entries import base_dir_of, base_facts

        line["base"] = {"saved": base_facts(base_dir_of(saved / "inputs") if saved is not None else None),
                        "today": base_facts(base_dir_of(out / "home" / job_id / "inputs"))}  # fmt: skip
    if saved is not None:  # a saved run that was not over: judged by reaching its cursor again
        from workrunner_adapters.readiness_entries import seat_cursor

        cursor = seat_cursor(saved, out / "home" / job_id)
        if cursor is not None:
            line["old_state"], line["saved_cursor"] = cursor
    return _finish(line, answers, questions)


def _relay_lane(kind: str) -> str | None:
    """The lane a cleaned home of a runner kind is laid out again through (its seat job's), or None."""
    from workrunner_adapters import seat_job

    if kind in seat_job.KIND_OF.values():
        return "drafting"
    return {seat_job.DEMAND: "demand", seat_job.RECORDS: "records"}.get(kind)


#: A runner state laid out by a rehearsal's folder route, relayed through the seat's: refused (``relay``).
ROUTE_MISMATCH = "relay_route_mismatch"
#: A file id a rehearsal's folder route makes from the file's path (jobs/demand workspace_layout ``_file_row``).
_FOLDER_ID = re.compile(r"\bdoc-[0-9a-f]{12}\b")


def laid_by_folder(db: Path, runner_job: int) -> bool:
    """Whether this runner job's saved state names files by a rehearsal's path-hash ids (``doc-…``): its inputs,
    its checkpoints or its saved replies. The seat's lay-out names the seat's own ids instead."""
    import sqlite3

    sql = (
        "SELECT inputs_json FROM jobs WHERE id = ?1 UNION ALL SELECT value_json FROM checkpoints WHERE job_id = ?1 "
        "UNION ALL SELECT reply_json FROM calls WHERE job_id = ?1 AND reply_json IS NOT NULL"
    )
    try:
        conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        try:
            return any(_FOLDER_ID.search(str(text or "")) for (text,) in conn.execute(sql, (runner_job,)))
        finally:
            conn.close()
    except sqlite3.Error:
        return False


def relay_record(row: Any, seat: Any) -> tuple[str, dict[str, Any]] | None:
    """(the lane, the seat's ledger row) a cleaned runner-only home is laid out again through (``relay``): by its
    request reference, else its matter's number and class. None when its kind has no lane that rebuilds it, or
    the seat holds no row of it. Reads only, and lays nothing out: the quick pass checks with it first."""
    from workrunner_adapters import seat_job

    lane = _relay_lane(row.kind)
    if lane is None or "matter" not in row.inputs:
        return None
    klass = next((c for c, k in seat_job.KIND_OF.items() if k == row.kind), "") if lane == "drafting" else ""
    query = {"request_ref": str(row.inputs.get("request_ref") or ""), "matter_number": str(row.inputs["matter"]),
             "document_class": klass}  # fmt: skip
    try:
        rec = record_of(seat, lanes()[lane], query)
    except Exception:  # noqa: BLE001 - an unreadable record is no record: the home's own gap is named instead
        return None
    return (lane, rec) if rec.get("ok") and rec.get("job_id") else None


def relay(
    db: Path, row: Any, out: Path, seat: Any, timeout_s: float, lane_data: Path, fallback: bool = False
) -> dict[str, Any] | None:
    """A runner-only job whose laid-out folders were cleaned (a delivered home keeps none, seat_home
    ``keep_as_delivered``), laid out again the way a real sitting lays it out: the seat job of its request (its
    lane's ledger row: by its request reference, else its matter's number and class) replayed through the dry
    sitting, its envelope rebuilt from that row and this state's saved request (readiness_rebuild.py), its own
    pulls read-only through the dry seat, on this runner state's saved answers. None when the kind has no lane
    that rebuilds it or the seat holds no row of it."""
    found = relay_record(row, seat)
    if found is None:
        return None
    if laid_by_folder(db, row.id):
        # Its saved answers name the rehearsal's path-hash ids (``doc-…``, a folder laid out as the matter), the
        # seat's lay-out names the seat's own ids: answers from one route never answer the other's to-do list.
        return {"ending": ROUTE_MISMATCH, "relaid": "refused", "old_state": row.state}
    lane, rec = found
    # The request is this runner row's own, never another job's in the same state (review of #4616).
    line = replay(None, str(rec["job_id"]), out, seat, timeout_s=timeout_s, cap_usd=450.0, lane_data=lane_data,
                  dbs=[db], lane=lane, asked=asked_of(row.inputs), fallback=fallback)  # fmt: skip
    return {**line, "relaid": "through_seat_record", "old_state": row.state}


def replay_runner(
    db: Path, runner_job: int, out: Path, *, timeout_s: float, tools: Any = None, seat: Any = None,
    lane_data: Path | None = None, fallback: bool = False,
) -> dict[str, Any]:  # fmt: skip
    """One runner-only job through the runner, its kind's folder entry over what its home laid out
    (readiness_entries.py), on its own saved answers; a document job whose folders were cleaned is laid out
    again through its seat job (``relay``). Codes and counts only."""
    from workrunner.core import intake, store
    from workrunner.core.registry import Registry
    from workrunner.core.runner import Runner
    from workrunner.core.runtime import Runtime
    from workrunner.standins.clock import SystemClock
    from workrunner.standins.kit import standin_ports
    from workrunner_adapters import readiness_entries as entries
    from workrunner_adapters import seat_job
    from workrunner_adapters.readiness_finder import rows_of

    row = next((r for r in rows_of(db) if r.id == runner_job), None)
    entry = entries.entry_of(row.kind) if row is not None else None
    if row is None or entry is None:
        return {"ending": f"no_runner_entry:{row.kind if row else 'gone'}"}
    root = entries.laid_out_root(db, entry.marker)
    relaid_how = ""
    if root is None and seat is not None and "matter" in row.inputs:
        relaid = relay(db, row, out, seat, timeout_s, lane_data or out / "no-lane-data", fallback)
        if relaid is not None:
            return relaid
        if row.kind == seat_job.CHRONOLOGY:  # its records laid out again by its own code (readiness_chron.py)
            from workrunner_adapters.readiness_chron import RELAID, relay_chron

            root, why = relay_chron(row, seat, out, tools)
            relaid_how = RELAID if root is not None else f"not_relaid:{why}"
    if root is None or "matter" not in row.inputs:
        # the home lacks what the kind's first step reads: named, never guessed
        return {"ending": entry.missing, **({"relaid": relaid_how} if relaid_how else {})}
    out.mkdir(parents=True, exist_ok=True)
    library = _library_of(seat, row.kind, out, root)
    if library == "today_unread":
        return {"ending": entries.LIBRARY_UNREAD, **({"relaid": relaid_how} if relaid_how else {})}
    answers = Answers(None, strict=True, fallback=fallback)
    answers.dbs = [db]
    questions: list[dict[str, Any]] = []
    state = out / "state"
    state.mkdir(parents=True, exist_ok=True)
    line: dict[str, Any] = {
        "old_state": row.state,
        "library": library,
        **({"relaid": relaid_how} if relaid_how else {}),
    }
    try:
        with stub_paths(answers):
            ports = standin_ports(state / "standins.db", clock=SystemClock())
            ports.doorway = entry.build(root, row.inputs, out, state, tools)
            if row.kind == seat_job.CHRONOLOGY and answers.made_model_calls():
                ports.doorway.route = {"direct": True, "batch": []}  # type: ignore[attr-defined] - CaseDoorway
            ports.worker, ports.model = StubWorker(answers), StubModel(answers)  # type: ignore[assignment]
            st = store.Store(state / "state.db")
            registry = Registry([seat_job.PACK_KINDS])
            job = intake.submit(st, registry, kind=row.kind, inputs=row.inputs, routine_id="readiness",
                                reply_to=None, now=SystemClock().now(), cost_cap_micros=1)  # fmt: skip
            runner = Runner(Runtime(st, registry, ports, state), slots=1)
            runner.start()
            try:
                questions = drive_answering(runner, st, job, time.monotonic() + timeout_s, registry, fallback)
            finally:
                runner.close()
            line["ending"] = seat_job.ending(st.conn, job)
            unrendered = int(getattr(ports.doorway, "unrenderable", 0) or 0)
            if unrendered:  # pictures it could not make: never left unsaid
                line["pages_unrenderable"] = unrendered
            if BASE_STOP in line["ending"]:
                line["base"] = base_facts_of(root, out, seat, row.kind, library)
            if row.state in entries.OPEN_STATES:  # its answers end at its cursor: judged by reaching it again
                line["saved_cursor"] = entries.saved_cursor(row, st.conn, job)
    except Exception as exc:  # noqa: BLE001 - a crash in today's code is the finding: named, never re-raised
        line["crash"] = {"exception": type(exc).__name__, "first_frame": first_frame(exc)}
    line["filed"] = sum(1 for p in (out / "filed").iterdir() if p.suffix != ".json") if (out / "filed").is_dir() else 0
    return _finish(line, answers, questions)


def _library_of(seat: Any, kind: str, out: Path, root: Path) -> str:
    """The firm's library as the seat holds it now, as a real sitting lays it out, never the home's saved copy:
    a saved base is an input of its own day, like a saved answer (2026-12-14, a rehearsal's replay stopped on
    the base its home kept, ``help_base_not_short_form``). ``today_unread``: the replay's input, never the job's
    stop; ``own_layout``: a kind whose lay-out reads its own slot (a demand's variant), as the home laid it;
    ``snapshot``: the seat's library as the snapshot kept it, built no longer ago than its max age."""
    from workrunner_adapters import readiness_entries as entries

    library = entries.todays_library(seat, kind, out, whose_of(root))
    if library == "no_library":
        return "own_layout"
    if library != "today_unread" and getattr(seat, "mode", "") == "serve":
        return "snapshot"
    return library


def drive_answering(runner: Any, st: Any, job: int, deadline: float, registry: Any, fallback: bool) -> list:
    """A runner-only job driven to its ending; with fallbacks, each firm question it waits on answered by its
    declared shape (readiness_fallback ``answer_in_store``) and driven on, up to ``MAX_QUESTIONS``."""
    from workrunner_adapters import readiness_fallback as fb
    from workrunner_adapters import seat_job

    seat_job._drive(runner, st, job, deadline)
    questions: list[dict[str, Any]] = []
    while fallback and len(questions) < fb.MAX_QUESTIONS:
        q = fb.answer_in_store(st, job, registry)
        if q is None:
            break
        questions.append(q)
        seat_job._drive(runner, st, job, deadline)
    return questions


__all__ = ["Asked", "RebuiltEnvelope", "asked_of", "first_frame", "fresh_home", "relay", "relay_record", "replay",
           "replay_runner", "replay_wall", "saved_request"]  # fmt: skip
