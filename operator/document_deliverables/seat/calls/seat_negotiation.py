"""The calls the negotiation watch's sitting makes to the firm's seat (mixed into seat_calls ``RealSeat``).

- ``negotiation_envelope``: the slot's queued envelope, root (``<NEGOTIATION_QUEUE>/<task>.json``, written by
  the broker's ``negotiation_job_submit``; once taken, the copy the task dir keeps).
- ``negotiation_take``, ``_progress``, ``_release``, ``_end``: ``python -m tasks.negotiation.workspace_task
  <verb> <task> ... --by workrunner`` (runners/tasks/tasks/workspace_take.py, bound for this kind of work): the slot
  taken (the row RUNNING with a ``workrunner`` reason), its stage note with the cost so far, given back to
  wait, or ended failed with a code (a declared stop: the next slot runs).
- ``negotiation_plan``: ``python -m tasks.negotiation.plan_by_workspace <task> --by workrunner``, root, read
  only: one JSON line, the slot's new documents (the seat sets the most, oldest first, each with its text as the seat
  extracts it), each matter's Negotiation Details tab as it stands, who the firm is, and the files the seat
  could not read. Valid for a waiting or a taken task. In place of the task, ``--held --ids-only`` gives the
  seat's held documents' ids, matters and counters with nothing fetched, and ``--files <id,...>`` plans
  exactly those (a dry sitting's hold-and-check pages the held set by them, negotiation_check.py). ``--held``
  alone (every held document fetched and read in one call) is never asked from here: it ran past the
  seat call's timeout (2026-12-13).
- ``negotiation_enter``: ``python -m tasks.negotiation.enter_by_workspace <task> <record> --by workrunner``,
  dry run then ``--confirm <digest>``, root (runners/tasks/tasks/workspace_write.py): every outcome the
  deciding code planned entered on its tab and the firm emailed once per notice, from the confirmed plan;
  exit 5 when a tab changed since the plan (nothing written: the next slot reads again).
- ``negotiation_state``: the slot's row as the broker's ledger has it, read only (``negotiation_job_status``).

    python -m document_deliverables.seat.calls.seat_negotiation state <row> --seat-app <app> --repo <checkout> --home <dir>

prints that state, one word (``queued``, ``running``, ``delivered`` or ``failed``), and exits 0; it exits 1,
printing nothing, when the seat gives no answer or has no such row. The arguments are ``seat_task``'s own.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from document_deliverables.seat.calls.seat_errors import CAUGHT, SENTINEL, SeatUnreachable, case_turns, error_code
from document_deliverables.seat.calls.seat_take import (
    DONE,
    SEAT_PAUSED,
    TAKE_VERBS,
    WorkKind,
    Pause,
    TakeOps,
    answer_of,
    dry_unknown,
    refusal_code,
    take_argv,
    written_answer,
)

#: plan_by_workspace's exit when a read of the seat failed for now (runners/tasks/tasks/workspace_plan.py).
RETRY = 3
#: The seat read's budget variable (runners/tasks/tasks/negotiation/plan_budget.py ``BUDGET_ENV``): one name in
#: two places, pinned equal by tests/test_negotiation_plan_budget.py.
BUDGET_ENV = "SMD_PLAN_BUDGET_S"
#: A task's plan read stops cleanly once this share of the seat call's wait is spent (``plan_budget_s``).
PLAN_SHARE = 0.6
#: The most tries one plan op makes while each keeps more reads than the last (the read resumes from them).
PLAN_RESUMES = 8
#: The ledger's stage column keeps 40 characters (workspace_broker/negotiation_ledger.py).
MARKER_MOST = 40
NEGOTIATION = WorkKind(
    module="tasks.negotiation.workspace_task",
    verbs=TAKE_VERBS,
    marker=re.compile(rf"\A[a-z][a-z0-9_]{{0,{MARKER_MOST - 1}}}\Z"),
    queue="NEGOTIATION_QUEUE",
    task_dir="{TASKS_RUN}/negotiation-tasks/{task}/envelope.json",
)
#: What the seat writer says on a refusal when the record is already the task's.
ALREADY = ("already entered", "already recorded")
#: The negotiation ops that only read the seat: asked again on a dropped connection (seat_calls ``READS``).
NEGOTIATION_READS = frozenset({"negotiation_envelope", "negotiation_plan", "negotiation_state"})
#: The states a slot's row holds (workspace_broker/negotiation_ledger.py ``STATES``).
ROW_STATES = ("queued", "running", "delivered", "failed")
#: The row's state asked of the broker, root, in the tasks venv: argv is the task.
STATE_SCRIPT = f"""
import json, os, sys
from tasks.broker_client import BrokerClient
from tasks.seat_env import SOCKET_ENV
from tasks.negotiation_work_kind import NegotiationBroker
row = NegotiationBroker(BrokerClient(os.environ[SOCKET_ENV])).status(sys.argv[1]) or {{}}
print({SENTINEL!r} + json.dumps({{"ok": True, "state": row.get("state")}}))
"""


def negotiation_argv(layout: dict[str, str], verb: str, task: str, *args: str) -> list[str]:
    """The negotiation kind's take lines (seat_take ``take_argv``)."""
    return take_argv(layout, NEGOTIATION, verb, task, *args)


def plan_argv(
    layout: dict[str, str],
    task: str,
    files: list[str] | None = None,
    held: bool = False,
    dry: bool = False,
    budget_s: int | None = None,
) -> list[str]:
    """A task's plan; or, for a dry sitting's hold-and-check (no task row read), the held set's ids, matters
    and counters (``held``: ``--held --ids-only``, nothing fetched) or the plan of exactly the documents
    ``files`` names. ``dry``: a task's plan read whatever its state (read only: a past request replayed).
    ``budget_s``: the try's budget, in the environment the seat's read takes it from (``BUDGET_ENV``; a seat
    older than it ignores it and reads as before)."""
    which = ["--held", "--ids-only"] if held else ["--files", ",".join(files)] if files is not None else [task]
    dry_flag = ["--dry"] if dry and files is None and not held else []
    budget = ["env", f"{BUDGET_ENV}={int(budget_s)}"] if budget_s else []
    return [
        *budget,
        layout["TASKS_PYTHON"],
        "-m",
        "tasks.negotiation.plan_by_workspace",
        *which,
        "--by",
        "workrunner",
        *dry_flag,
    ]


def plan_budget_s(wait_s: float) -> int:
    """A plan read's budget for one try under a seat call that waits ``wait_s``: ``PLAN_SHARE`` of it, so the
    step in flight when it is spent, and the answer, land well inside the seat's own bound (``seat_bound``,
    30 s short of the wait): the seat's connector stops a rate-limit wait a reserve past the budget."""
    return int(wait_s * PLAN_SHARE)


def enter_argv(layout: dict[str, str], task: str, path: str, confirm: str | None, plan: str | None = None) -> list[str]:
    """The writer's dry run; or its confirm, which names both digests the dry run printed (the record's and
    its plan's: workspace_write.py)."""
    argv = [layout["TASKS_PYTHON"], "-m", "tasks.negotiation.enter_by_workspace", task, path, "--by", "workrunner"]
    return argv + (["--confirm", confirm, "--plan", str(plan)] if confirm else ["--dry-run"])


def entered_answer(done: subprocess.CompletedProcess[bytes]) -> dict[str, Any]:
    """The writer's answer: on a dry run its digests (the record's and its plan's) and the outcomes it
    decided, ``ok`` on a confirm, ``already_delivered`` when the record is already the task's (``already``),
    ``tab_changed`` when a document or a tab moved since the plan (exit 5: nothing written), or the code
    ``seat_paused`` while the client has the Operator paused."""
    if answer_of(done).get("code") == SEAT_PAUSED:
        return {"ok": False, "error": f"deliver_{SEAT_PAUSED}", "code": SEAT_PAUSED}
    return written_answer(done, ALREADY, "tab_changed", extra=("outcomes",))


class NegotiationOps(TakeOps):
    """The negotiation watch's seat ops; mixed into RealSeat, which supplies ``_root``, ``_read_file``,
    ``_placed`` and ``layout``."""

    layout: dict[str, str]

    def op_negotiation_envelope(self, task: str) -> dict[str, Any]:
        return self.work_kind_envelope(NEGOTIATION, task)

    def op_negotiation_take(self, task: str) -> dict[str, Any]:
        return self.work_kind_take(NEGOTIATION, task)

    def op_negotiation_progress(self, task: str, marker: str, cents: int | None = None) -> dict[str, Any]:
        return self.work_kind_progress(NEGOTIATION, task, marker, cents)

    def op_negotiation_release(self, task: str) -> dict[str, Any]:
        return self.work_kind_release(NEGOTIATION, task)

    def op_negotiation_end(self, task: str, code: str, cents: int | None = None) -> dict[str, Any]:
        return self.work_kind_end(NEGOTIATION, task, code, cents)

    def op_negotiation_state(self, task: str) -> dict[str, Any]:
        """The row's state, or ``no_such_row``; no answer from the seat is asked again (seat_calls ``READS``)."""
        env = ["env", self.broker_env()]  # type: ignore[attr-defined]
        done = self._root([*env, self.layout["TASKS_PYTHON"], "-c", STATE_SCRIPT, task])  # type: ignore[attr-defined]
        got = self._payload(done.stdout)  # type: ignore[attr-defined]
        if not got.get("ok"):
            raise SeatUnreachable("no state from the seat")
        state = got.get("state")
        return {"ok": True, "state": state} if state in ROW_STATES else {"ok": False, "error": "no_such_row"}

    def op_negotiation_plan(
        self, task: str, files: list[str] | None = None, held: bool = False, dry: bool = False
    ) -> dict[str, Any]:
        """The plan; a refusal as ``refused:<code>`` (seat_take ``refusal_code``), never an exit number; a
        read the seat could not make now (exit 3, ``retry``) asked again like a dropped connection."""
        from document_deliverables.seat.calls.seat_calls import (
            TIMEOUT_S,
        )  # the seat call's wait; seat_calls imports this module

        budget = plan_budget_s(TIMEOUT_S) if files is None and not held and not dry else None
        kept = -1
        for _ in range(PLAN_RESUMES):
            with case_turns().turn(getattr(self, "mark", None)):  # the plan lists whole cases, on the seat
                done = self._root(plan_argv(self.layout, task, files, held, dry, budget))  # type: ignore[attr-defined]
            got = answer_of(done)
            # The read stopped on its own budget and kept more than its last try: asked again at once, it goes on
            # from what it kept (runners/tasks/tasks/negotiation/plan_budget.py). One that kept nothing new stops.
            if budget and done.returncode == RETRY and got.get("resume") and int(got.get("kept") or 0) > kept:
                kept = int(got.get("kept") or 0)
                self.log(f"seat negotiation_plan: budget spent, {kept} reads kept, resumed")  # type: ignore[attr-defined]
                continue
            break
        if dry and (unknown := dry_unknown(done)) is not None:
            return unknown  # a seat on a release before its dry reads: said so, never an unreachable seat
        if not got or done.returncode == RETRY or got.get("retry"):
            raise SeatUnreachable("no negotiation plan from the seat now")
        if done.returncode != DONE or "refused" in got:
            return {"ok": False, "error": f"refused:{refusal_code(got)}"}
        return {**got, "ok": bool(got.get("ok", True))}

    def op_negotiation_enter(
        self, task: str, record: dict[str, Any], confirm: str | None, plan: str | None = None
    ) -> dict[str, Any]:
        """A confirm the seat holds because the client paused the Operator waits for the resume and is asked again,
        its record off the seat meanwhile: the writer finds what it had already entered."""
        pause = Pause(self.log)  # type: ignore[attr-defined]
        while True:
            asked_at = time.monotonic()
            try:
                got = self._entered(task, record, confirm, plan)
            except CAUGHT as exc:
                if not pause.again(error_code(exc), asked_at):
                    raise
                continue
            if not pause.again(got.get("code") or got.get("error"), asked_at):
                return got

    def _entered(self, task: str, record: dict[str, Any], confirm: str | None, plan: str | None) -> dict[str, Any]:
        path = f"/tmp/workrunner-negotiation-record-{task}.json"
        with self._placed(path, json.dumps(record).encode()) as placed:  # type: ignore[attr-defined]
            if not placed:
                return {"ok": False, "error": "record_not_placed"}
            done = self._root(enter_argv(self.layout, task, path, confirm, plan))  # type: ignore[attr-defined]
        return entered_answer(done)


def main(argv: list[str] | None = None) -> int:
    """``state <row>``: the row's one word (the module's head). Its log goes to stderr."""
    from document_deliverables.seat.calls.seat_calls import RealSeat
    from document_deliverables.coordinator.seat_task import build_parser

    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] != ["state"]:
        print("usage: seat_negotiation state <row> --seat-app <app> --repo <checkout> --home <dir>", file=sys.stderr)
        return 2
    args = build_parser().parse_args(argv[1:])
    seat = RealSeat(args.seat_app, Path(args.repo), log=lambda line: print(line, file=sys.stderr))
    got = seat("negotiation_state", {"task": args.task_id})
    if not got.get("ok"):
        return 1
    print(got["state"])
    return 0


__all__ = [
    "BUDGET_ENV",
    "MARKER_MOST",
    "NEGOTIATION",
    "NEGOTIATION_READS",
    "NegotiationOps",
    "ROW_STATES",
    "enter_argv",
    "entered_answer",
    "main",
    "negotiation_argv",
    "plan_argv",
    "plan_budget_s",
]


if __name__ == "__main__":
    raise SystemExit(main())
