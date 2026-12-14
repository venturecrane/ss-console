"""The calls the negotiation watch's sitting makes to the firm's seat (mixed into seat_calls ``RealSeat``).

- ``negotiation_envelope``: the slot's queued envelope, root (``<NEGOTIATION_QUEUE>/<job>.json``, written by
  the broker's ``negotiation_job_submit``; once taken, the copy the job dir keeps).
- ``negotiation_take``, ``_progress``, ``_release``, ``_end``: ``python -m jobs.negotiation.workspace_job
  <verb> <job> ... --by workrunner`` (runners/jobs/jobs/workspace_take.py, bound for this lane): the slot
  taken (the row RUNNING with a ``workrunner`` reason), its stage note with the cost so far, given back to
  wait, or ended failed with a code (a declared stop: the next slot runs).
- ``negotiation_plan``: ``python -m jobs.negotiation.plan_by_workspace <job> --by workrunner``, root, read
  only: one JSON line, the slot's new documents (at most 20, oldest first, each with its text as the seat
  extracts it), each matter's Negotiation Details tab as it stands, who the firm is, and the files the seat
  could not read. Valid for a waiting or a taken job. In place of the job, ``--held --ids-only`` gives the
  seat's held documents' ids, matters and counters with nothing fetched, and ``--files <id,...>`` plans
  exactly those (a dry sitting's hold-and-check pages the held set by them, negotiation_check.py). ``--held``
  alone (every held document fetched and read in one call) is never asked from here: it ran past the
  seat call's timeout (2026-12-13).
- ``negotiation_enter``: ``python -m jobs.negotiation.enter_by_workspace <job> <record> --by workrunner``,
  dry run then ``--confirm <digest>``, root (runners/jobs/jobs/workspace_write.py): every outcome the
  deciding code planned entered on its tab and the firm emailed once per notice, from the confirmed plan;
  exit 5 when a tab changed since the plan (nothing written: the next slot reads again).
"""

from __future__ import annotations

import json
import re
import subprocess
from typing import Any

from workrunner_adapters.seat_errors import SeatUnreachable
from workrunner_adapters.seat_take import (
    DONE,
    TAKE_VERBS,
    Lane,
    TakeOps,
    answer_of,
    dry_unknown,
    refusal_code,
    take_argv,
    written_answer,
)

#: plan_by_workspace's exit when a read of the seat failed for now (runners/jobs/jobs/workspace_plan.py).
RETRY = 3
#: The ledger's stage column keeps 40 characters (workspace_broker/negotiation_ledger.py).
MARKER_MOST = 40
NEGOTIATION = Lane(
    module="jobs.negotiation.workspace_job",
    verbs=TAKE_VERBS,
    marker=re.compile(rf"\A[a-z][a-z0-9_]{{0,{MARKER_MOST - 1}}}\Z"),
    queue="NEGOTIATION_QUEUE",
    job_dir="{JOBS_RUN}/negotiation-jobs/{job}/envelope.json",
)
#: What the seat writer says on a refusal when the record is already the job's.
ALREADY = ("already entered", "already recorded")
#: The negotiation ops that only read the seat: asked again on a dropped connection (seat_calls ``READS``).
NEGOTIATION_READS = frozenset({"negotiation_envelope", "negotiation_plan"})


def negotiation_argv(layout: dict[str, str], verb: str, job: str, *args: str) -> list[str]:
    """The negotiation lane's take lines (seat_take ``take_argv``)."""
    return take_argv(layout, NEGOTIATION, verb, job, *args)


def plan_argv(
    layout: dict[str, str], job: str, files: list[str] | None = None, held: bool = False, dry: bool = False
) -> list[str]:
    """A job's plan; or, for a dry sitting's hold-and-check (no job row read), the held set's ids, matters
    and counters (``held``: ``--held --ids-only``, nothing fetched) or the plan of exactly the documents
    ``files`` names. ``dry``: a job's plan read whatever its state (read only: a past request replayed)."""
    which = ["--held", "--ids-only"] if held else ["--files", ",".join(files)] if files is not None else [job]
    dry_flag = ["--dry"] if dry and files is None and not held else []
    return [layout["JOBS_PYTHON"], "-m", "jobs.negotiation.plan_by_workspace", *which, "--by", "workrunner", *dry_flag]


def enter_argv(layout: dict[str, str], job: str, path: str, confirm: str | None, plan: str | None = None) -> list[str]:
    """The writer's dry run; or its confirm, which names both digests the dry run printed (the record's and
    its plan's: workspace_write.py)."""
    argv = [layout["JOBS_PYTHON"], "-m", "jobs.negotiation.enter_by_workspace", job, path, "--by", "workrunner"]
    return argv + (["--confirm", confirm, "--plan", str(plan)] if confirm else ["--dry-run"])


def entered_answer(done: subprocess.CompletedProcess[bytes]) -> dict[str, Any]:
    """The writer's answer: on a dry run its digests (the record's and its plan's) and the outcomes it
    decided, ``ok`` on a confirm, ``already_delivered`` when the record is already the job's (``already``),
    ``tab_changed`` when a document or a tab moved since the plan (exit 5: nothing written)."""
    return written_answer(done, ALREADY, "tab_changed", extra=("outcomes",))


class NegotiationOps(TakeOps):
    """The negotiation watch's seat ops; mixed into RealSeat, which supplies ``_root``, ``_read_file``,
    ``_placed`` and ``layout``."""

    layout: dict[str, str]

    def op_negotiation_envelope(self, job: str) -> dict[str, Any]:
        return self.lane_envelope(NEGOTIATION, job)

    def op_negotiation_take(self, job: str) -> dict[str, Any]:
        return self.lane_take(NEGOTIATION, job)

    def op_negotiation_progress(self, job: str, marker: str, cents: int | None = None) -> dict[str, Any]:
        return self.lane_progress(NEGOTIATION, job, marker, cents)

    def op_negotiation_release(self, job: str) -> dict[str, Any]:
        return self.lane_release(NEGOTIATION, job)

    def op_negotiation_end(self, job: str, code: str, cents: int | None = None) -> dict[str, Any]:
        return self.lane_end(NEGOTIATION, job, code, cents)

    def op_negotiation_plan(
        self, job: str, files: list[str] | None = None, held: bool = False, dry: bool = False
    ) -> dict[str, Any]:
        """The plan; a refusal as ``refused:<code>`` (seat_take ``refusal_code``), never an exit number; a
        read the seat could not make now (exit 3, ``retry``) asked again like a dropped connection."""
        done = self._root(plan_argv(self.layout, job, files, held, dry))  # type: ignore[attr-defined]
        if dry and (unknown := dry_unknown(done)) is not None:
            return unknown  # a seat on a release before its dry reads: said so, never an unreachable seat
        got = answer_of(done)
        if not got or done.returncode == RETRY or got.get("retry"):
            raise SeatUnreachable("no negotiation plan from the seat now")
        if done.returncode != DONE or "refused" in got:
            return {"ok": False, "error": f"refused:{refusal_code(got)}"}
        return {**got, "ok": bool(got.get("ok", True))}

    def op_negotiation_enter(
        self, job: str, record: dict[str, Any], confirm: str | None, plan: str | None = None
    ) -> dict[str, Any]:
        path = f"/tmp/workrunner-negotiation-record-{job}.json"
        with self._placed(path, json.dumps(record).encode()) as placed:  # type: ignore[attr-defined]
            if not placed:
                return {"ok": False, "error": "record_not_placed"}
            done = self._root(enter_argv(self.layout, job, path, confirm, plan))  # type: ignore[attr-defined]
        return entered_answer(done)


__all__ = [
    "MARKER_MOST",
    "NEGOTIATION",
    "NEGOTIATION_READS",
    "NegotiationOps",
    "enter_argv",
    "entered_answer",
    "negotiation_argv",
    "plan_argv",
]
