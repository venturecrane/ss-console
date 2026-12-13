"""One saved past request replayed through today's code at $0: the readiness sweep's replay (readiness_sweep.py).

The replay is the dry sitting on the stub worker (dry_sitting.py ``run``, stub_worker.py), the same entry the
seat-driven sitting uses (seat_job ``run_job`` through ``DrySeat``): every seat read goes to the seat, every
write is logged and answered as done, nothing is filed or sent, and every paid path is shut. One thing is
stricter than a stub sitting: the stub's answers are the job's own saved ones only (``Answers(strict=True)``).
A call today's code makes that the old run never made raises ``Unreplayable``: the step fails and the sweep
counts the request ``stopped`` with ``replay_no_saved_answer``, never an empty reply that might pass.

The replay's home is a fresh copy of the saved one holding only what a first sitting reads from its home
(the laid-out ``inputs/`` a held job keeps, and a lane's kept envelope): never the old runner state, the
delivered marks or an earlier ask, so today's code runs the request from its start. The sitting's wall is
the replay's own (``timeout_s``), and the firm's thread is not read.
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

from workrunner_adapters.stub_worker import Answers, StubWorker, stub_paths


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


def replay(
    saved: Path, job_id: str, out: Path, seat: Any, *, timeout_s: float, cap_usd: float, lane_data: Path
) -> dict[str, Any]:
    """One saved request through the dry sitting on its saved answers. Codes and counts only.

    ``lane_data``: the litigation lane's data as the sweep copied it into its own scratch (readiness_sweep
    ``scratch_lane_data``), so a litigation replay never reads or writes the workspace's own (litigation_dry.py)."""
    from workrunner_adapters import dry_sitting

    fresh_home(saved, out / "home" / job_id)
    answers = Answers(saved, strict=True)
    args = dry_sitting.build_parser().parse_args(
        [job_id, "--dry", "--seat-app", "hermes-replay", "--repo", ".", "--out", str(out), "--cap-usd", str(cap_usd),
         "--answers-from", str(saved), "--litigation-data-from", str(lane_data)]
    )  # fmt: skip
    line: dict[str, Any] = {}
    try:
        with stub_paths(answers), replay_wall(timeout_s):
            got = dry_sitting.run(args, seat, lambda: StubWorker(answers))
        line |= {"ending": str(got.get("ending")), "filed": int(got.get("filed") or 0)}
    except Exception as exc:  # noqa: BLE001 - a crash in today's code is the finding: named, never re-raised
        line |= {"crash": {"exception": type(exc).__name__, "first_frame": first_frame(exc)}}
    report = answers.report()
    line["served"] = dict(answers.counts)
    line["no_saved_answer_by_stage"] = report["unanswered_by_stage"]
    return line


__all__ = ["first_frame", "fresh_home", "replay", "replay_wall"]
