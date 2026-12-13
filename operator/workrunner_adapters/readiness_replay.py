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
runner itself from its own saved inputs: the same kind, its recorded inputs, rehearse_job's ``FolderDoorway``
over the folders its run laid out (filing into the replay's scratch, reading back from there), and the stub
held to that runner state's saved answers. A kind whose runner-only run has no folder entry (a chronology's
case folder, a demand's or a records request's own lay-out) is named ``no_runner_entry``, never guessed.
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


def _finish(line: dict[str, Any], answers: Answers) -> dict[str, Any]:
    line["served"] = dict(answers.counts)
    line["no_saved_answer_by_stage"] = dict(answers.missing) if answers.strict else {}
    return line


def replay(
    saved: Path | None, job_id: str, out: Path, seat: Any, *, timeout_s: float, cap_usd: float, lane_data: Path
) -> dict[str, Any]:
    """One seat job through the dry sitting: on its workspace home's saved answers, or (``saved`` None, a job
    only the seat keeps) on nothing saved. Codes and counts only.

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
    answers = Answers(saved, strict=saved is not None)
    args = dry_sitting.build_parser().parse_args(argv)
    line: dict[str, Any] = {}
    try:
        with stub_paths(answers), replay_wall(timeout_s):
            got = dry_sitting.run(args, seat, lambda: StubWorker(answers))
        line |= {"ending": str(got.get("ending")), "filed": int(got.get("filed") or 0)}
    except Exception as exc:  # noqa: BLE001 - a crash in today's code is the finding: named, never re-raised
        line |= {"crash": {"exception": type(exc).__name__, "first_frame": first_frame(exc)}}
    return _finish(line, answers)


def runner_folders(db: Path, scratch: Path) -> dict[str, Path] | None:
    """The folders a runner-only run laid out, as rehearse_job (``<out>/matter``, ``base``, ``examples``) or the
    seat driver (``inputs/...``) lays them, beside its state; None when they are gone."""
    for root in (db.parent, db.parent.parent, db.parent.parent.parent):
        inputs = root / "inputs" if (root / "inputs" / "matter").is_dir() else root
        if not (inputs / "matter").is_dir():
            continue
        folders = {"matter_files": inputs / "matter", "firm_base": inputs / "base", "examples": inputs / "examples"}
        for key in ("firm_base", "examples"):
            if not folders[key].is_dir():
                folders[key] = scratch / key
                folders[key].mkdir(parents=True, exist_ok=True)
        rules = inputs / "rules.txt"
        if not rules.is_file():
            rules = scratch / "rules.txt"
            rules.write_text("", encoding="utf-8")
        folders["rules"] = rules
        if (inputs / "delivered").is_dir():
            folders["delivered"] = inputs / "delivered"
        return folders
    return None


def replay_runner(db: Path, runner_job: int, out: Path, *, timeout_s: float) -> dict[str, Any]:
    """One runner-only job through the runner from its own saved inputs and answers. Codes and counts only."""
    from workrunner.core import intake, store
    from workrunner.core.registry import Registry
    from workrunner.core.runner import Runner
    from workrunner.core.runtime import Runtime
    from workrunner.standins.clock import SystemClock
    from workrunner.standins.kit import standin_ports
    from workrunner_adapters import seat_job
    from workrunner_adapters.readiness_finder import rows_of
    from workrunner_adapters.rehearse_job import FolderDoorway

    row = next((r for r in rows_of(db) if r.id == runner_job), None)
    if row is None or row.kind not in seat_job.KIND_OF.values():
        return {"ending": f"no_runner_entry:{row.kind if row else 'gone'}"}
    out.mkdir(parents=True, exist_ok=True)
    folders = runner_folders(db, out / "folders")
    if folders is None or "matter" not in row.inputs:
        return {"ending": "runner_inputs_gone"}
    answers = Answers(None, strict=True)
    answers.dbs = [db]
    state = out / "state"
    state.mkdir(parents=True, exist_ok=True)
    line: dict[str, Any] = {}
    try:
        with stub_paths(answers):
            ports = standin_ports(state / "standins.db", clock=SystemClock())
            ports.doorway = FolderDoorway(matter=str(row.inputs["matter"]), folders=folders, filed=out / "filed",
                                          state_dir=state)  # fmt: skip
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
    except Exception as exc:  # noqa: BLE001 - a crash in today's code is the finding: named, never re-raised
        line["crash"] = {"exception": type(exc).__name__, "first_frame": first_frame(exc)}
    line["filed"] = sum(1 for p in (out / "filed").iterdir() if p.suffix != ".json") if (out / "filed").is_dir() else 0
    return _finish(line, answers)


__all__ = ["first_frame", "fresh_home", "replay", "replay_runner", "replay_wall"]
