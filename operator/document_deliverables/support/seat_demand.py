"""The calls a demand's sitting makes to the firm's seat (mixed into seat_calls ``RealSeat``).

- ``demand_envelope``: the waiting demand's envelope, root (``<DEMAND_QUEUE>/<task>.json``, written by the
  broker's ``demand_job_submit``; once taken, the copy its task dir keeps);
- ``demand_take``, ``_progress``, ``_release``, ``_end``: ``python -m tasks.demand.workspace_task <verb> <task> ...
  --by workrunner`` (runners/tasks/tasks/workspace_take.py, bound for the demand kind);
- ``demand_inputs``: ``python -m tasks.demand.workspace_task inputs <task> --by workrunner``, root, read only: the
  matter record as the kind reads it, the firm's demand settings and the files they pin, the attorney roster,
  and the task's limits (the cap is the firm's own ``budget.per_job_cap_usd``, never a figure here);
- ``demand_pull``: the matter's files pulled into the workspace by the demand kind's own pull
  (tasks/demand/pull.py ``run``, its selection, its fetch and its email wall), through the seat's Smokeball
  client over ssh (tasks/seat.py ``SshSeat``): it reads the seat and writes nothing there.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from document_deliverables.support.seat_take import (
    DONE,
    TAKE_VERBS,
    WorkKind,
    TakeOps,
    REFUSED,
    answer_of,
    dry_unknown,
    refusal_code,
    take_argv,
)

#: The longest stage note a demand's progress row carries (tasks/demand/workspace_task.py ``MARKER_MAX``).
MARKER_MOST = 60
DEMAND = WorkKind(
    module="tasks.demand.workspace_task",
    verbs=(*TAKE_VERBS, "inputs"),
    marker=re.compile(rf"\A[a-z][a-z0-9_]{{0,{MARKER_MOST - 1}}}\Z"),
    queue="DEMAND_QUEUE",
    task_dir="{TASKS_RUN}/demand-tasks/{task}/envelope.json",
)
#: The demand ops that only read the seat: asked again on a dropped connection (seat_calls ``READS``).
DEMAND_READS = frozenset({"demand_envelope", "demand_inputs", "demand_pull"})


def demand_argv(layout: dict[str, str], verb: str, task: str, *args: str) -> list[str]:
    """The demand kind's take lines (seat_take ``take_argv``)."""
    return take_argv(layout, DEMAND, verb, task, *args)


class DemandOps(TakeOps):
    """The demand's seat ops; mixed into RealSeat, which supplies ``_root``, ``_read_file``, ``_ssh_seat`` and
    ``layout``."""

    layout: dict[str, str]

    def op_demand_envelope(self, task: str) -> dict[str, Any]:
        return self.work_kind_envelope(DEMAND, task)

    def op_demand_take(self, task: str) -> dict[str, Any]:
        return self.work_kind_take(DEMAND, task)

    def op_demand_progress(self, task: str, marker: str, cents: int | None = None) -> dict[str, Any]:
        return self.work_kind_progress(DEMAND, task, marker, cents)

    def op_demand_release(self, task: str) -> dict[str, Any]:
        return self.work_kind_release(DEMAND, task)

    def op_demand_end(self, task: str, code: str, cents: int | None = None) -> dict[str, Any]:
        return self.work_kind_end(DEMAND, task, code, cents)

    def op_demand_inputs(self, task: str, dry: bool = False) -> dict[str, Any]:
        """The demand's inputs (``dry``: any task the ledger holds, for a dry sitting: read only)."""
        done = self._root(demand_argv(self.layout, "inputs", task, *(["--dry"] if dry else [])))  # type: ignore[attr-defined]
        got = answer_of(done)
        if dry and (unknown := dry_unknown(done)) is not None:
            return unknown  # a seat on a release before its dry reads: said so, never an unreachable seat
        if done.returncode == REFUSED or got.get("error") == "refused":
            # The reader's refusal as its fixed code (seat_take ``refusal_code``: no_job, not_waiting, ...).
            return {"ok": False, "error": f"inputs_refused:{refusal_code(got)}"}
        if done.returncode != DONE or not got.get("ok"):
            return {"ok": False, "error": f"inputs_{got.get('error') or done.returncode}"}
        return got

    def op_demand_pull(self, matter_id: str, firm_dir: str, client_emails: list[str], dest: str) -> dict[str, Any]:
        """The demand kind's own pull of the matter into ``dest`` (corpus.json, walled.json, pull-report.json)."""
        from tasks.demand import firm as firm_mod, pull  # pyright: ignore[reportMissingImports] - the task runner

        firm = firm_mod.load(firm_dir)
        try:
            report = pull.run(self._ssh_seat(), matter_id, firm, set(client_emails), Path(dest), lambda _m: None)  # type: ignore[attr-defined]
        except pull.PullError as exc:
            return {"ok": False, "error": "pull_incomplete", "why": str(exc)[:300]}
        except OSError as exc:
            return {"ok": False, "error": "no_space" if exc.errno == 28 else "pull_failed"}
        return {"ok": True, "listed": report["listed"], "selected": report["selected"]}


__all__ = [
    "DEMAND",
    "DEMAND_READS",
    "MARKER_MOST",
    "DemandOps",
    "demand_argv",
]
