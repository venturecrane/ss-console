"""The task child the host matrix runs (``host_matrix_kit.py``).

It IS the runner: ``python host_matrix_child.py <subcommand> <task_dir> ...``
calls the real ``tasks.__main__.main`` with the kind's own subcommand and
arguments, so the real CLI arms the stop checkpoints, catches what it catches,
writes ``verdict.json`` through ``verdict.write`` and exits with the code the
real CLI maps. Only the kind's RUN class is swapped, for one that returns the
verdict the matrix cell names, built by the kind's REAL verdict class
(``<kind>/outcome.py``, the chronology driver's ``Outcome``). Nothing paid runs.

The cell comes in on ``HOST_MATRIX_ENDING`` (added by the matrix after it
recorded the env the kind of work built, so it never appears in a golden).
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path
from typing import Any

ENDING = os.environ.get("HOST_MATRIX_ENDING", "delivered")
PROOF_FILES = [{"name": "x.docx", "file_id": "f1", "size": 10, "sha256": "a" * 64}]
PROOF = {"readback": "confirmed", "files": PROOF_FILES, "review": "passed", "review_cents": 0}


def _usage(task_dir: Path, work_kind: str) -> None:
    """One paid call's receipt, through the real usage ledger the kind's spend reads."""
    from tasks import ledger, spend

    paths = spend.ledgers(task_dir, work_kind)
    path = paths[0] if paths else task_dir / "data" / spend.LEDGER_NAME
    ledger.Ledger(path).record(
        "read", "claude-opus-5", {"input_tokens": 1_000_000, "output_tokens": 0}, effort=None, cache=False, batch=False
    )


def _wait_for_stop(task_dir: Path) -> None:
    """A run still working when the Machine stops: the real checkpoint raises
    in an armed runner; an unarmed one is terminated by the kind's drain."""
    from tasks import stop_request

    # The matrix stops the Machine only once the run is under way (its
    # ``stopping`` reads this mark), so a slow interpreter start under load
    # cannot turn a checkpoint into a terminate. The mark says whether this
    # run armed the checkpoint (``host_matrix_kit.machine_stopping`` sets the
    # drain deadline from it); written whole, so it is never read half-done.
    armed = stop_request._Armed.path is not None  # what the real CLI armed for this subcommand
    tmp = task_dir / ".host-matrix-running.tmp"
    tmp.write_text("armed" if armed else "unarmed")
    tmp.replace(task_dir / ".host-matrix-running")
    end = time.monotonic() + 30
    while time.monotonic() < end:
        stop_request.check("host matrix")
        time.sleep(0.05)
    raise SystemExit(9)


def _smd_stop_now(task_dir: Path) -> None:
    """SMD stops the task while it runs (``tasks stop``'s own writer), then the
    run keeps going until the kind's grace ends it."""
    from tasks import smd_stop

    smd_stop.request(task_dir, by="smd@example.test", why="host matrix stop", at=1_700_000_000.0)
    end = time.monotonic() + 30
    while time.monotonic() < end:
        time.sleep(0.05)
    raise SystemExit(9)


def _before(task_dir: Path, work_kind: str) -> None:
    """The endings that never reach a verdict."""
    if ENDING == "no_verdict_usage":
        _usage(task_dir, work_kind)
        sys.stdout.flush()
        os._exit(1)
    if ENDING == "machine_stop":
        _wait_for_stop(task_dir)
    if ENDING == "stopped_by_smd_running":
        _smd_stop_now(task_dir)
    if ENDING == "broker_down_mid_run":
        # The broker goes away while the task runs: the kind of work cannot record its ending.
        sock = Path(os.environ["HOST_MATRIX_SOCKET"])
        sock.replace(sock.with_name(sock.name + ".down"))


def _state(ending: str) -> str:
    return {"delivered": "delivered", "held": "held", "broker_down_mid_run": "delivered"}.get(ending, "failed")


# -- the verdicts, by each kind's real verdict class ---------------------------------


def _verdict_class(module: str) -> Any:
    """The kind's own verdict class, from a fixed table."""
    if module == "drafting":
        from tasks.drafting.outcome import Verdict
    elif module == "litigation":
        from tasks.litigation.outcome import Verdict
    else:
        raise ValueError(module)
    return Verdict


def _one_object(module: str, **delivered: Any) -> Any:
    Verdict = _verdict_class(module)
    s = _state(ENDING)
    if s == "delivered":
        files = [{"name": "Out.xlsx", "size": 900, "role": "report", "sha256": "b" * 64}]
        return Verdict(
            "delivered", stage="report", cents=500, folder_id="folder-7", files=files, proof=dict(PROOF), **delivered
        )
    if s == "held":
        return Verdict("held", stage="read", cents=500, reason="limit_held: the per-job cap was reached")
    return Verdict("failed", stage="read", cents=500, reason="unexpected: a stage failed")


class _Run:
    """Stands in for one kind's run class; its ``run()`` returns the cell's verdict."""

    work_kind = ""
    make: Any = None

    def __init__(self, task_dir: Any = None, *a: Any, **kw: Any) -> None:
        self.task_dir = Path(task_dir) if task_dir is not None else Path(sys.argv[2])

    def reopen(self, stages: Any) -> None:
        return None

    def _state(self) -> dict[str, Any]:
        return {}

    def _put(self, *a: Any) -> None:
        return None

    def run(self) -> Any:
        _before(self.task_dir, self.work_kind)
        return type(self).make(self.task_dir)


def _patch(sub: str) -> None:
    def run_class(work_kind: str, make: Any) -> type:
        return type(f"Matrix{work_kind.title()}Run", (_Run,), {"work_kind": work_kind, "make": staticmethod(make)})

    if sub == "litigate":
        from tasks.litigation import run

        run.LitigationRun = run_class("litigation", lambda jd: _one_object("litigation", matters_total=9))
    elif sub == "library-setup":
        from tasks.library_setup import task as setup_task

        def run_dir(jd: Path, inputs_dir: Any = None) -> dict[str, Any]:
            _before(Path(jd), "drafting")
            s = _state(ENDING)
            if s == "delivered":
                return {"outcome": "delivered", "setup_outcome": "proposed", "counts": {"found": 2}}
            if s == "held":
                return {"outcome": "held", "hold": "no_candidates", "reason": "no_candidates: nothing to set up from"}
            raise RuntimeError("a stage failed")

        setup_task.run_dir = run_dir


def main() -> int:
    argv = sys.argv[1:]
    _patch(argv[0] if argv else "")
    from tasks.__main__ import main as tasks_main

    return int(tasks_main(argv))


if __name__ == "__main__":
    sys.exit(main())
