"""The calls a records request's sitting makes to the firm's seat (mixed into seat_calls ``RealSeat``).

- ``records_envelope``: the waiting request's envelope, root (``<RECORDS_QUEUE>/<job>.json``, written by the
  broker's ``records_job_submit``; once taken, the copy its job dir keeps);
- ``records_take``, ``_progress``, ``_release``, ``_end``: ``python -m jobs.records.workspace_job <verb> <job>
  ... --by workrunner`` (runners/jobs/jobs/workspace_take.py, bound for the records lane);
- ``records_plan``: ``python -m jobs.records.plan_by_workspace <job> --by workrunner``, root, read only: one
  JSON line, the request's own words, the one matter they name with its number and client (or ``whole``, the
  answer to the whole request), the matter's listing, the firm's internal-paper marks and the job's caps.
  A read of the seat that failed for now (exit 3) is a dropped read: asked again (seat_calls ``READS``);
- ``records_send``: ``python -m jobs.records.send_by_workspace <job> <record> --by workrunner``, dry run then
  ``--confirm <digest> --plan <plan>``, root (runners/jobs/jobs/workspace_write.py): the seat reads the matter
  and every file again, checks the asker, reads the pages from the request's own words, writes every word of
  the reply in code and sends it once, to the asker only; exit 5 when a file changed since the workspace read
  it (nothing written).

The matter's files the kind's runs open, and their sha256 and pages, are fetched by the seat's own pull
(seat_calls ``pull_files``): it reads the seat and writes nothing there.
"""

from __future__ import annotations

import json
import re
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

#: The ledger's stage column keeps 40 characters (jobs/records/workspace_job.py ``MARKER_MAX``).
MARKER_MOST = 40
RECORDS = Lane(
    module="jobs.records.workspace_job",
    verbs=TAKE_VERBS,
    marker=re.compile(rf"\A[a-z][a-z0-9_]{{0,{MARKER_MOST - 1}}}\Z"),
    queue="RECORDS_QUEUE",
    job_dir="{JOBS_RUN}/records-jobs/{job}/envelope.json",
)
#: The plan's exit when a read of the seat failed for now (jobs/workspace_plan.py ``RETRY``).
RETRY = 3
#: What the seat writer says on a refusal when the record is already the job's (workspace_write.py).
ALREADY = ("already sent", "already written")
#: The records ops that only read the seat: asked again on a dropped connection (seat_calls ``READS``).
RECORDS_READS = frozenset({"records_envelope", "records_plan"})


def records_argv(layout: dict[str, str], verb: str, job: str, *args: str) -> list[str]:
    """The records lane's take lines (seat_take ``take_argv``)."""
    return take_argv(layout, RECORDS, verb, job, *args)


def plan_argv(layout: dict[str, str], job: str) -> list[str]:
    return [layout["JOBS_PYTHON"], "-m", "jobs.records.plan_by_workspace", job, "--by", "workrunner"]


def send_argv(layout: dict[str, str], job: str, path: str, confirm: str | None, plan: str | None = None) -> list[str]:
    """The writer's dry run; or its confirm, which names both digests the dry run printed."""
    argv = [layout["JOBS_PYTHON"], "-m", "jobs.records.send_by_workspace", job, path, "--by", "workrunner"]
    return argv + (["--confirm", confirm, "--plan", str(plan)] if confirm else ["--dry-run"])


class RecordsOps(TakeOps):
    """The records lane's seat ops; mixed into RealSeat, which supplies ``_root``, ``_read_file``, ``_placed``
    and ``layout``."""

    layout: dict[str, str]

    def op_records_envelope(self, job: str) -> dict[str, Any]:
        return self.lane_envelope(RECORDS, job)

    def op_records_take(self, job: str) -> dict[str, Any]:
        return self.lane_take(RECORDS, job)

    def op_records_progress(self, job: str, marker: str, cents: int | None = None) -> dict[str, Any]:
        return self.lane_progress(RECORDS, job, marker, cents)

    def op_records_release(self, job: str) -> dict[str, Any]:
        return self.lane_release(RECORDS, job)

    def op_records_end(self, job: str, code: str, cents: int | None = None) -> dict[str, Any]:
        return self.lane_end(RECORDS, job, code, cents)

    def op_records_plan(self, job: str, dry: bool = False, envelope: dict[str, Any] | None = None) -> dict[str, Any]:
        """The plan (``dry``: any job of the lane, read only: a past request replayed; with ``envelope``, the one a
        replay rebuilt for a job the seat no longer keeps, placed on the seat for that one read)."""
        argv = [*plan_argv(self.layout, job), *(["--dry"] if dry else [])]
        if dry and envelope is not None:
            path = f"/tmp/workrunner-records-envelope-{job}.json"
            with self._placed(path, json.dumps(envelope).encode()) as placed:  # type: ignore[attr-defined]
                if not placed:
                    return {"ok": False, "error": "envelope_not_placed"}
                done = self._root([*argv, "--envelope", path])  # type: ignore[attr-defined]
        else:
            done = self._root(argv)  # type: ignore[attr-defined]
        if dry and (unknown := dry_unknown(done)) is not None:
            return unknown  # a seat on a release before its dry reads: said so, never an unreachable seat
        got = answer_of(done)
        if done.returncode == RETRY or not got:
            raise SeatUnreachable("the records plan was not read now")  # asked again: a read
        if done.returncode != DONE:
            return {"ok": False, "error": f"plan_refused:{refusal_code(got)}"}
        return {**got, "ok": bool(got.get("ok", True))}

    def op_records_send(
        self, job: str, record: dict[str, Any], confirm: str | None, plan: str | None = None
    ) -> dict[str, Any]:
        path = f"/tmp/workrunner-records-record-{job}.json"
        with self._placed(path, json.dumps(record).encode()) as placed:  # type: ignore[attr-defined]
            if not placed:
                return {"ok": False, "error": "record_not_placed"}
            done = self._root(send_argv(self.layout, job, path, confirm, plan))  # type: ignore[attr-defined]
        return written_answer(done, ALREADY, "changed")


__all__ = [
    "ALREADY",
    "MARKER_MOST",
    "RECORDS",
    "RECORDS_READS",
    "RecordsOps",
    "plan_argv",
    "records_argv",
    "send_argv",
]
