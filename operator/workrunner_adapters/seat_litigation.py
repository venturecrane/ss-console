"""The calls a litigation job's sitting makes to the firm's seat (mixed into seat_calls ``RealSeat``).

- ``litigation_envelope``: the waiting job's envelope, root (``<LITIGATION_QUEUE>/<job>.json``, written by the
  broker's ``litigation_job_submit`` for a request or the weekday schedule; once taken, its job dir's copy);
- ``litigation_take``, ``_progress``, ``_release``, ``_end``: ``python -m jobs.litigation.workspace_job <verb>
  <job> ... --by workrunner`` (runners/jobs/jobs/workspace_take.py, bound for the litigation lane);
- ``litigation_inputs``: the same command's ``inputs``, root, read only: the job file the seat's own route
  would have written, the firm's litigation settings, whether the cycle's list allowance stops the list, and
  with ``with_state`` the lane's state;
- ``litigation_textcache``: the lane's store of paid text, once per workspace, streamed to a file here, so
  the first lists do not pay again to read what the firm already paid for;
- ``litigation_allowance``: that stop recorded as the seat's route records it (held, SMD paged);
- ``litigation_deliver``: the run's verdict handed to the lane's own report on the seat: the ending, SMD paged
  on a hold or a failure, the DELIVER wake that replies to the firm.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import time
from typing import Any

from workrunner_adapters.seat_errors import run_call, seat_command
from workrunner_adapters.seat_lane import slot_for
from workrunner_adapters.seat_take import DONE, TAKE_VERBS, Lane, TakeOps, answer_of, dry_unknown, take_argv

#: The longest stage note a litigation row carries (jobs/litigation/workspace_job.py ``MARKER_MAX``).
MARKER_MOST = 40
LITIGATION = Lane(
    module="jobs.litigation.workspace_job",
    verbs=(*TAKE_VERBS, "inputs", "allowance", "deliver", "textcache", "state"),
    marker=re.compile(rf"\A[a-z][a-z0-9_]{{0,{MARKER_MOST - 1}}}\Z"),
    queue="LITIGATION_QUEUE",
    job_dir="{JOBS_RUN}/litigation-jobs/{job}/envelope.json",
)
#: The litigation ops that only read the seat: asked again on a dropped connection (seat_calls ``READS``).
LITIGATION_READS = frozenset({"litigation_envelope", "litigation_inputs", "litigation_textcache", "litigation_state"})
#: The prefix of every litigation seat op (``litigation_take``, ``litigation_inputs``, ...).
LITIGATION_OPS = "litigation_"
#: The reads a dry sitting makes of a job it never takes (``--dry``: any job, read only, the workspace's own).
LITIGATION_DRY_READS = frozenset({"litigation_inputs", "litigation_textcache", "litigation_state"})
#: The longest the store of paid text may take to come over (once per workspace).
TEXTCACHE_TIMEOUT_S = 3600


def litigation_argv(layout: dict[str, str], verb: str, job: str, *args: str) -> list[str]:
    """The litigation lane's command lines (seat_take ``take_argv``), as a dry sitting logs them."""
    return take_argv(layout, LITIGATION, verb, job, *args)


class LitigationOps(TakeOps):
    """The litigation lane's seat ops; mixed into RealSeat, which supplies ``_root``, ``_read_file``,
    ``_placed`` and ``layout``."""

    layout: dict[str, str]

    def op_litigation_envelope(self, job: str) -> dict[str, Any]:
        return self.lane_envelope(LITIGATION, job)

    def op_litigation_take(self, job: str) -> dict[str, Any]:
        return self.lane_take(LITIGATION, job)

    def op_litigation_progress(self, job: str, marker: str, cents: int | None = None) -> dict[str, Any]:
        return self.lane_progress(LITIGATION, job, marker, cents)

    def op_litigation_release(self, job: str) -> dict[str, Any]:
        return self.lane_release(LITIGATION, job)

    def op_litigation_end(self, job: str, code: str, cents: int | None = None) -> dict[str, Any]:
        return self.lane_end(LITIGATION, job, code, cents)

    def op_litigation_inputs(
        self, job: str, with_state: bool = False, dry: bool = False, envelope: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """The job file the seat's route would write (``dry``: any job; with ``envelope``, the one a replay rebuilt
        for a job the seat no longer keeps, on the command's stdin: nothing is written to the seat's disk)."""
        more = [*(["--with-state"] if with_state else []), *(["--dry"] if dry else [])]
        if dry and envelope is not None:
            more.append("--envelope-stdin")
        argv = take_argv(self.layout, LITIGATION, "inputs", job, *more)
        stdin = json.dumps(envelope).encode() if dry and envelope is not None else b""
        done = self._root(argv, stdin=stdin)  # type: ignore[attr-defined]
        if dry and (unknown := dry_unknown(done)) is not None:
            return unknown  # a seat on a release before this read: said so, never a refusal of the job
        got = answer_of(done)
        if done.returncode != DONE or not got.get("ok"):
            return {"ok": False, "error": f"inputs_{got.get('error') or done.returncode}"}
        return got

    def op_litigation_allowance(self, job: str) -> dict[str, Any]:
        done = self._root(take_argv(self.layout, LITIGATION, "allowance", job))  # type: ignore[attr-defined]
        got = answer_of(done)
        if done.returncode != DONE or not got.get("ok"):
            return {"ok": False, "error": f"allowance_{got.get('error') or done.returncode}"}
        return got

    def op_litigation_state(self, job: str = "seed", dry: bool = False) -> dict[str, Any]:
        """The lane's state, every file and its count (read only; ``seed``: no job, the workspace's seed)."""
        argv = take_argv(self.layout, LITIGATION, "state", job, *(["--dry"] if dry else []))
        done = self._root(argv)  # type: ignore[attr-defined]
        got = answer_of(done)
        if done.returncode != DONE or not got.get("ok"):
            return {"ok": False, "error": f"state_{got.get('error') or done.returncode}"}
        return got

    def op_litigation_textcache(self, job: str, dest: str, dry: bool = False) -> dict[str, Any]:
        """The lane's store of paid text, as one gzipped tar, written to ``dest`` here (read only on the seat).
        Streamed to the file, never held in memory: the store can run to hundreds of megabytes."""
        argv = take_argv(self.layout, LITIGATION, "textcache", job, *(["--dry"] if dry else []))
        # Its own bound: the store can take long to stream.
        command = seat_command(argv, TEXTCACHE_TIMEOUT_S, getattr(self, "mark", None))
        with open(dest, "wb") as out:
            # A refusal by the release drain is read from stderr (stdout is the file) and waited out here.
            done = run_call(
                ["fly", "ssh", "console", "-a", self.app, "--pty=false", "-C", command],  # type: ignore[attr-defined]
                TEXTCACHE_TIMEOUT_S,
                slot=slot_for(self.slug, getattr(self, "mark", None)),  # type: ignore[attr-defined]
                run=subprocess.run,
                sleep=time.sleep,
                clock=time.monotonic,
                stdout=out,
                stderr=subprocess.PIPE,
            )
        if done.returncode != DONE:
            return {"ok": False, "error": f"textcache_{done.returncode}"}
        return {"ok": True, "bytes": os.path.getsize(dest)}

    def op_litigation_deliver(self, job: str, verdict: dict[str, Any]) -> dict[str, Any]:
        path = f"/tmp/workrunner-litigation-verdict-{job}.json"
        with self._placed(path, json.dumps(verdict).encode("utf-8")) as placed:  # type: ignore[attr-defined]
            if not placed:
                return {"ok": False, "error": "verdict_not_placed"}
            done = self._root(take_argv(self.layout, LITIGATION, "deliver", job, path))  # type: ignore[attr-defined]
        got = answer_of(done)
        if done.returncode == 4:  # already recorded: the same ending, not a second one
            return {**got, "ok": True, "already": True}
        if done.returncode != DONE or not got.get("ok"):
            return {"ok": False, "error": f"deliver_{got.get('error') or done.returncode}"}
        return got


__all__ = [
    "LITIGATION",
    "LITIGATION_DRY_READS",
    "LITIGATION_OPS",
    "LITIGATION_READS",
    "MARKER_MOST",
    "LitigationOps",
    "litigation_argv",
]
