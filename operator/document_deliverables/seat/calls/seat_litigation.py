"""The calls a litigation task's sitting makes to the firm's seat (mixed into seat_calls ``RealSeat``).

- ``litigation_envelope``: the waiting task's envelope, root (``<LITIGATION_QUEUE>/<task>.json``, written by the
  broker's ``litigation_job_submit`` for a request or the weekday schedule; once taken, its task dir's copy);
- ``litigation_take``, ``_progress``, ``_release``, ``_end``: ``python -m tasks.litigation.workspace_task <verb>
  <task> ... --by workrunner`` (runners/tasks/tasks/workspace_take.py, bound for the litigation kind);
- ``litigation_inputs``: the same command's ``inputs``, root, read only: the task file the seat's own route
  would have written, the firm's litigation settings, whether the cycle's list allowance stops the list, and
  with ``with_state`` the kind's state;
- ``litigation_textcache``: the kind's store of paid text, once per workspace, streamed to a file here, so
  the first lists do not pay again to read what the firm already paid for;
- ``litigation_allowance``: that stop recorded as the seat's route records it (held, SMD paged);
- ``litigation_deliver``: the run's verdict handed to the kind's own report on the seat: the ending, SMD paged
  on a hold or a failure, the DELIVER wake that replies to the firm;
- ``litigation_row_state``: the row as the broker's ledger has it, read only (``litigation_job_status``).

    python -m document_deliverables.seat.calls.seat_litigation state <row> --seat-app <app> --repo <checkout> --home <dir>

prints one word (``queued``, ``running``, ``delivered`` or ``failed``) and exits 0; it exits 1, printing nothing, when
the seat gives no answer or has no such row. A row the seat holds for SMD prints ``failed``: nobody starts it again.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from document_deliverables.seat.calls.seat_errors import SENTINEL, SeatUnreachable, run_call, seat_command
from document_deliverables.seat.calls.seat_take import (
    DONE,
    TAKE_VERBS,
    WorkKind,
    TakeOps,
    answer_of,
    cents_args,
    dry_unknown,
    take_argv,
)

#: The longest stage note a litigation row carries (tasks/litigation/workspace_task.py ``MARKER_MAX``).
MARKER_MOST = 40
LITIGATION = WorkKind(
    module="tasks.litigation.workspace_task",
    verbs=(*TAKE_VERBS, "inputs", "allowance", "deliver", "textcache", "state"),
    marker=re.compile(rf"\A[a-z][a-z0-9_]{{0,{MARKER_MOST - 1}}}\Z"),
    queue="LITIGATION_QUEUE",
    task_dir="{TASKS_RUN}/litigation-tasks/{task}/envelope.json",
)
#: The litigation ops that only read the seat: asked again on a dropped connection (seat_calls ``READS``).
LITIGATION_READS = frozenset(
    {"litigation_envelope", "litigation_inputs", "litigation_textcache", "litigation_state", "litigation_row_state"}
)
#: A row's state (workspace_broker/litigation_ledger.py ``STATES``) -> the word ``state`` prints.
ROW_WORDS = {**{s: s for s in ("queued", "running", "delivered", "failed")}, "held": "failed"}
#: The ledger asked by root, in the tasks venv: argv is the row.
ROW_SCRIPT = f"""
import json, os, sys
from tasks.broker_client import BrokerClient
from tasks.seat_env import SOCKET_ENV
from tasks.litigation_work_kind import LitigationBroker
row = LitigationBroker(BrokerClient(os.environ[SOCKET_ENV])).status(sys.argv[1]) or {{}}
print({SENTINEL!r} + json.dumps({{"ok": True, "state": row.get("state")}}))
"""
#: The prefix of every litigation seat op (``litigation_take``, ``litigation_inputs``, ...).
LITIGATION_OPS = "litigation_"
#: The reads a dry sitting makes of a task it never takes (``--dry``: any task, read only, the workspace's own).
LITIGATION_DRY_READS = frozenset({"litigation_inputs", "litigation_textcache", "litigation_state"})
#: The longest the store of paid text may take to come over (once per workspace).
TEXTCACHE_TIMEOUT_S = 3600


def litigation_argv(layout: dict[str, str], verb: str, task: str, *args: str) -> list[str]:
    """The litigation kind's command lines (seat_take ``take_argv``), as a dry sitting logs them."""
    return take_argv(layout, LITIGATION, verb, task, *args)


def inputs_known(got: dict[str, Any]) -> dict[str, Any]:
    """The seat's answer to ``inputs`` as this side holds it: the seat says ``job`` for the task's file."""
    return {("task" if key == "job" else key): value for key, value in got.items()}


class LitigationOps(TakeOps):
    """The litigation kind's seat ops; mixed into RealSeat, which supplies ``_root``, ``_read_file``,
    ``_placed`` and ``layout``."""

    layout: dict[str, str]

    def op_litigation_envelope(self, task: str) -> dict[str, Any]:
        return self.work_kind_envelope(LITIGATION, task)

    def op_litigation_take(self, task: str, wait: bool = True) -> dict[str, Any]:
        """``wait``: False for a sitting, which waits a pause out itself, with the kind's lock let go."""
        return self.work_kind_take(LITIGATION, task, wait)

    def op_litigation_progress(
        self, task: str, marker: str, cents: int | None = None, counts: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """``counts``: a finished build's, for the seat's own line in the reply to a request."""
        if counts is None:
            return self.work_kind_progress(LITIGATION, task, marker, cents)
        return self.work_kind_call(
            LITIGATION, "progress", task, marker, *cents_args(cents), "--counts", json.dumps(counts)
        )

    def op_litigation_release(self, task: str) -> dict[str, Any]:
        return self.work_kind_release(LITIGATION, task)

    def op_litigation_end(self, task: str, code: str, cents: int | None = None) -> dict[str, Any]:
        return self.work_kind_end(LITIGATION, task, code, cents)

    def op_litigation_inputs(
        self, task: str, with_state: bool = False, dry: bool = False, envelope: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """The task file the seat's route would write (``dry``: any task; with ``envelope``, the one the
        workspace holds for a list inside a request, on the command's stdin: nothing is written to the seat's disk)."""
        more = [*(["--with-state"] if with_state else []), *(["--dry"] if dry else [])]
        if dry and envelope is not None:
            more.append("--envelope-stdin")
        argv = take_argv(self.layout, LITIGATION, "inputs", task, *more)
        stdin = json.dumps(envelope).encode() if dry and envelope is not None else b""
        done = self._root(argv, stdin=stdin)  # type: ignore[attr-defined]
        if dry and (unknown := dry_unknown(done)) is not None:
            return unknown  # a seat on a release before this read: said so, never a refusal of the task
        got = answer_of(done)
        if done.returncode != DONE or not got.get("ok"):
            return {"ok": False, "error": f"inputs_{got.get('error') or done.returncode}"}
        return inputs_known(got)

    def op_litigation_allowance(self, task: str) -> dict[str, Any]:
        done = self._root(take_argv(self.layout, LITIGATION, "allowance", task))  # type: ignore[attr-defined]
        got = answer_of(done)
        if done.returncode != DONE or not got.get("ok"):
            return {"ok": False, "error": f"allowance_{got.get('error') or done.returncode}"}
        return got

    def op_litigation_state(self, task: str = "seed", dry: bool = False) -> dict[str, Any]:
        """The kind's state, every file and its count (read only; ``seed``: no task, the workspace's seed)."""
        argv = take_argv(self.layout, LITIGATION, "state", task, *(["--dry"] if dry else []))
        done = self._root(argv)  # type: ignore[attr-defined]
        got = answer_of(done)
        if done.returncode != DONE or not got.get("ok"):
            return {"ok": False, "error": f"state_{got.get('error') or done.returncode}"}
        return got

    def op_litigation_row_state(self, task: str) -> dict[str, Any]:
        env = ["env", self.broker_env()]  # type: ignore[attr-defined]
        done = self._root([*env, self.layout["TASKS_PYTHON"], "-c", ROW_SCRIPT, task])  # type: ignore[attr-defined]
        got = self._payload(done.stdout)  # type: ignore[attr-defined]
        if not got.get("ok"):
            raise SeatUnreachable("no litigation row from the seat")
        word = ROW_WORDS.get(str(got.get("state")))
        return {"ok": True, "state": word} if word else {"ok": False, "error": "no_such_row"}

    def op_litigation_textcache(self, task: str, dest: str, dry: bool = False) -> dict[str, Any]:
        """The kind's store of paid text, as one gzipped tar, written to ``dest`` here (read only on the seat).
        Streamed to the file, never held in memory: the store can run to hundreds of megabytes."""
        argv = take_argv(self.layout, LITIGATION, "textcache", task, *(["--dry"] if dry else []))
        # Its own bound: the store can take long to stream.
        command = seat_command(argv, TEXTCACHE_TIMEOUT_S, getattr(self, "mark", None))
        with open(dest, "wb") as out:
            # A refusal by the release drain is read from stderr (stdout is the file) and waited out here.
            done = run_call(
                ["fly", "ssh", "console", "-a", self.app, "--pty=false", "-C", command],  # type: ignore[attr-defined]
                TEXTCACHE_TIMEOUT_S,
                run=subprocess.run,
                sleep=time.sleep,
                clock=time.monotonic,
                stdout=out,
                stderr=subprocess.PIPE,
            )
        if done.returncode != DONE:
            return {"ok": False, "error": f"textcache_{done.returncode}"}
        return {"ok": True, "bytes": os.path.getsize(dest)}

    def op_litigation_deliver(self, task: str, verdict: dict[str, Any]) -> dict[str, Any]:
        path = f"/tmp/workrunner-litigation-verdict-{task}.json"
        with self._placed(path, json.dumps(verdict).encode("utf-8")) as placed:  # type: ignore[attr-defined]
            if not placed:
                return {"ok": False, "error": "verdict_not_placed"}
            done = self._root(take_argv(self.layout, LITIGATION, "deliver", task, path))  # type: ignore[attr-defined]
        got = answer_of(done)
        if done.returncode == 4:  # already recorded: the same ending, not a second one
            return {**got, "ok": True, "already": True}
        if done.returncode != DONE or not got.get("ok"):
            return {"ok": False, "error": f"deliver_{got.get('error') or done.returncode}"}
        return got


def main(argv: list[str] | None = None) -> int:
    """``state <row>``: the row's one word (the module's head). Its log goes to stderr."""
    from document_deliverables.seat.calls.seat_calls import RealSeat
    from document_deliverables.coordinator.seat_task import build_parser

    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] != ["state"]:
        print("usage: seat_litigation state <row> --seat-app <app> --repo <checkout> --home <dir>", file=sys.stderr)
        return 2
    args = build_parser().parse_args(argv[1:])
    seat = RealSeat(args.seat_app, Path(args.repo), log=lambda line: print(line, file=sys.stderr))
    got = seat("litigation_row_state", {"task": args.task_id})
    if not got.get("ok"):
        return 1
    print(got["state"])
    return 0


__all__ = [
    "LITIGATION",
    "LITIGATION_DRY_READS",
    "LITIGATION_OPS",
    "LITIGATION_READS",
    "MARKER_MOST",
    "LitigationOps",
    "inputs_known",
    "litigation_argv",
    "main",
]


if __name__ == "__main__":
    raise SystemExit(main())
