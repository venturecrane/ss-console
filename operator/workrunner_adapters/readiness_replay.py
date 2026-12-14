"""One past request replayed through today's code at $0: the readiness sweep's replay (readiness_sweep.py).

A SEAT JOB (``replay``) goes through the dry sitting on the stub worker (dry_sitting.py ``run``,
stub_worker.py), the same entry the seat-driven sitting uses (seat_job ``run_job`` through ``DrySeat``): every
seat read goes to the seat, every write is logged and answered as done, nothing is filed or sent, and every
paid path is shut. With a workspace home (``saved``) the stub's answers are that home's saved ones only
(``Answers(strict=True)``): a call today's code makes that the old run never made raises ``Unreplayable``, the
step fails and the sweep counts it ``replay_no_saved_answer``, never an empty reply that might pass. With none
(a job only the seat keeps) nothing is saved: every call gets the stub's empty reply, and each step's own
checks judge it. The replay's home is a fresh copy of the saved one holding only what a first sitting reads
from its home (the laid-out ``inputs/`` a held job keeps, and a lane's kept envelope): never the old runner
state, the delivered marks or an earlier ask. The sitting's wall is the replay's own (``timeout_s``), and the
firm's thread is not read.

A RUNNER-ONLY JOB (``replay_runner``: a rehearsal or a hand-driven run, no seat job behind it) goes through the
runner itself: the same kind, its recorded inputs, its kind's folder entry over what its home laid out
(readiness_entries.py: a document kind's matter files, a chronology's laid-out records, a demand's lay-out, a
records request's listing), filing into the replay's scratch, and the stub held to that runner state's saved
answers. A home lacking what its kind's first step needs ends ``missing_input:<what>``; a kind with no entry
(the planner) ``no_runner_entry:<kind>``; never guessed.

A SAVED RUN THAT WAS NOT OVER (waiting on help, running, queued) holds answers only up to its
cursor: either kind of replay is judged by whether today's code reaches that step again (``saved_cursor``),
with the old job's state beside it (``old_state``).
"""

from __future__ import annotations

import contextlib
import os
import shutil
import time
import traceback
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from workrunner_adapters.stub_worker import Answers, StubModel, StubWorker, stub_paths


@contextlib.contextmanager
def replay_wall(timeout_s: float) -> Iterator[None]:
    """The sitting's wall set to ``timeout_s`` from now, and the firm's thread not read; both restored after."""
    from workrunner_adapters import firm_answer, seat_job

    started, env = seat_job.STARTED, os.environ.get(firm_answer.ENV)
    seat_job.STARTED = time.monotonic() + timeout_s - seat_job.WALL_S + seat_job.DELIVER_MARGIN_S
    os.environ[firm_answer.ENV] = "0"
    try:
        yield
    finally:
        seat_job.STARTED = started
        if env is None:
            os.environ.pop(firm_answer.ENV, None)
        else:
            os.environ[firm_answer.ENV] = env


def fresh_home(saved: Path, home: Path) -> None:
    """What a first sitting reads from its home, copied: the laid-out inputs and a lane's kept envelope."""
    home.mkdir(parents=True, exist_ok=True)
    if (saved / "inputs").is_dir():
        shutil.copytree(saved / "inputs", home / "inputs", symlinks=True)
    for path in saved.glob("*envelope*.json"):
        shutil.copy2(path, home / path.name)


def first_frame(exc: BaseException) -> str:
    """Where the exception was raised: file name, line and function of its innermost frame. Never its message."""
    frames = traceback.extract_tb(exc.__traceback__)
    if not frames:
        return "unknown"
    f = frames[-1]
    return f"{Path(f.filename).name}:{f.lineno} {f.name}"


class RebuiltEnvelope:
    """The seat for a replayed document job whose queue file and job-dir copy are both gone (the seat wipes
    them): its envelope rebuilt in the broker's flat queue shape (workspace_broker/drafting_ledger.py
    ``queue_record``) from the job's request record on the seat (seat_kept ``drafting_record``, read only) and
    the request's words the job's saved runner state holds. A revision's ``revise`` block (the broker's own
    resolution of the delivered documents) is not in the record: such a job ends ``envelope_no_revise_block``,
    never a revision run as a fresh draft. Every other op goes to the seat as it is."""

    def __init__(self, inner: Any, job_id: str, query: dict[str, str], ask: str, revise: bool) -> None:
        self.inner, self.job_id, self.query, self.ask, self.revise = inner, job_id, query, ask, revise
        self.rebuilt = ""

    def __getattr__(self, name: str) -> Any:
        return getattr(self.inner, name)

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op != "envelope" or str(args.get("job")) != self.job_id:
            return self.inner(op, args)
        got = self.inner(op, args)
        if got.get("ok") or got.get("error") != "not_queued" or not self.ask:
            return got
        rec = self.inner("drafting_record", self.query)
        if not rec.get("ok"):
            self.rebuilt = "no_record"
            return got
        if self.revise:
            self.rebuilt = "no_revise_block"
            return {"ok": False, "error": "no_revise_block"}
        self.rebuilt = "from_record"
        env = {
            "kind": "drafting",
            "job_id": self.job_id,
            "request_text": self.ask,
            "message_ref": rec.get("request_ref"),
        }
        env |= {k: rec.get(k) for k in ("matter_id", "matter_number", "document_class", "requester")}
        env |= {"file_to_matter_id": rec.get("file_to_matter_id") or None}
        return {"ok": True, "job": env}


def saved_request(dbs: list[Path], job_id: str) -> tuple[str, bool, str]:
    """(the request's words, whether it revises, its request reference) as the job's saved runner state holds
    them: the seat-submitted runner job of this seat job, else the first document job."""
    from workrunner_adapters import seat_job
    from workrunner_adapters.readiness_finder import rows_of

    rows = [r for db in dbs for r in rows_of(db) if r.kind in seat_job.KIND_OF.values()]
    mine = [r for r in rows if r.submit_key == job_id] or rows
    if not mine:
        return "", False, ""
    r = mine[0]
    return str(r.inputs.get("ask") or ""), bool(r.inputs.get("revise")), str(r.inputs.get("request_ref") or "")


def _finish(line: dict[str, Any], answers: Answers) -> dict[str, Any]:
    line["served"] = dict(answers.counts)
    line["no_saved_answer_by_stage"] = dict(answers.missing) if answers.strict else {}
    return line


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
    answers = Answers(saved, strict=saved is not None or dbs is not None)
    if dbs is not None:
        answers.dbs = list(dbs)
    ask, revise, _ref = saved_request(answers.dbs, job_id)
    door = RebuiltEnvelope(seat, job_id, {"job": job_id}, ask, revise)
    args = dry_sitting.build_parser().parse_args(argv)
    args.replay = True  # its manifest is marked: finish_from never files a replay for real
    line: dict[str, Any] = {}
    try:
        with stub_paths(answers), replay_wall(timeout_s):
            got = dry_sitting.run(args, door, lambda: StubWorker(answers))
        line |= {"ending": str(got.get("ending")), "filed": int(got.get("filed") or 0)}
        line |= {"seat_refusals": list(got.get("seat_refusals") or [])}
    except Exception as exc:  # noqa: BLE001 - a crash in today's code is the finding: named, never re-raised
        line |= {"crash": {"exception": type(exc).__name__, "first_frame": first_frame(exc)}}
    if door.rebuilt:
        line["envelope"] = door.rebuilt
    if saved is not None:  # a saved run that was not over: judged by reaching its cursor again
        from workrunner_adapters.readiness_entries import seat_cursor

        cursor = seat_cursor(saved, out / "home" / job_id)
        if cursor is not None:
            line["old_state"], line["saved_cursor"] = cursor
    return _finish(line, answers)


def relay(db: Path, row: Any, out: Path, seat: Any, timeout_s: float, lane_data: Path) -> dict[str, Any] | None:
    """A runner-only document job whose laid-out folders were cleaned, laid out again the way a real sitting
    lays it out: the seat job of its request (seat_kept ``drafting_record``: by its request reference, else its
    matter's number and class) replayed through the dry sitting, its own pulls read-only through the dry seat,
    on this runner state's saved answers. None when the seat holds no record of it."""
    from workrunner_adapters import seat_job

    klass = next((c for c, k in seat_job.KIND_OF.items() if k == row.kind), "")
    query = {"request_ref": str(row.inputs.get("request_ref") or ""), "matter_number": str(row.inputs["matter"]),
             "document_class": klass}  # fmt: skip
    try:
        rec = seat("drafting_record", query)
    except Exception:  # noqa: BLE001 - an unreadable record is no record: the home's own gap is named instead
        return None
    if not rec.get("ok") or not rec.get("job_id"):
        return None
    line = replay(None, str(rec["job_id"]), out, seat, timeout_s=timeout_s, cap_usd=450.0, lane_data=lane_data,
                  dbs=[db])  # fmt: skip
    return {**line, "relaid": "through_seat_record", "old_state": row.state}


def replay_runner(
    db: Path, runner_job: int, out: Path, *, timeout_s: float, tools: Any = None, seat: Any = None,
    lane_data: Path | None = None,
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
    if root is None and entry is entries.DOCUMENTS and seat is not None and "matter" in row.inputs:
        relaid = relay(db, row, out, seat, timeout_s, lane_data or out / "no-lane-data")
        if relaid is not None:
            return relaid
    if root is None or "matter" not in row.inputs:
        return {"ending": entry.missing}  # the home lacks what the kind's first step reads: named, never guessed
    out.mkdir(parents=True, exist_ok=True)
    answers = Answers(None, strict=True)
    answers.dbs = [db]
    state = out / "state"
    state.mkdir(parents=True, exist_ok=True)
    line: dict[str, Any] = {"old_state": row.state}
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
                seat_job._drive(runner, st, job, time.monotonic() + timeout_s)
            finally:
                runner.close()
            line["ending"] = seat_job.ending(st.conn, job)
            if row.state in entries.OPEN_STATES:  # its answers end at its cursor: judged by reaching it again
                line["saved_cursor"] = entries.saved_cursor(row, st.conn, job)
    except Exception as exc:  # noqa: BLE001 - a crash in today's code is the finding: named, never re-raised
        line["crash"] = {"exception": type(exc).__name__, "first_frame": first_frame(exc)}
    line["filed"] = sum(1 for p in (out / "filed").iterdir() if p.suffix != ".json") if (out / "filed").is_dir() else 0
    return _finish(line, answers)


__all__ = ["first_frame", "fresh_home", "replay", "replay_runner", "replay_wall"]
