"""The firm's workspace takes a waiting chronology from the seat, and gives it back.

    python -m tasks.medchron.workspace_task take <task_id> --by workrunner
    python -m tasks.medchron.workspace_task progress <task_id> <marker> --by workrunner [--cents N]
    python -m tasks.medchron.workspace_task hold-allowance <task_id> <pages> <left> <over> --by workrunner
    python -m tasks.medchron.workspace_task release <task_id> --by workrunner
    python -m tasks.medchron.workspace_task end <task_id> could-not <reason_code> --by workrunner [--cents N]
    python -m tasks.medchron.workspace_task approved <task_id> --by workrunner      (prints an integer)
    python -m tasks.medchron.workspace_task approve-standing <task_id> <need> <pages> <left> --by workrunner

and the delivery: ``python -m tasks.medchron.deliver_by_smd ... --by workrunner``,
which requires the take and closes it. SMD decides a page-allowance wait with
``python -m tasks.medchron.allowance approve|decline <task_id> --by NAME``.

Root only, on the seat, with the tasks venv's python, like ``deliver_by_smd``.
Each prints one JSON line and exits 0 (done), 4 (already so: an idempotent
repeat, nothing written), 2 (refused, nothing written) or 3 (a write failed
partway; the same command again finishes it).

The take, progress, release and end are every kind's (``tasks.workspace_take``,
which says how each works); this module binds them to the chronology and keeps
what is the chronology's own:

* the WAITING ROW is ``submitted``, and a stage note keeps 60 characters;
* a record of spend dates the row's debit (``debit_now``: a chronology debits the
  cycle of its ``created_at``);
* A PAGE-ALLOWANCE WAIT stays ``running``: its reason is ``workrunner: waiting on
  page allowance approval: ...`` with the figures, and the ops machine sends the
  one email; the seat pages nobody. A take of a task in that wait puts it back
  running (a new cycle or a raised allowance may have freed it; the delivery record still
  checks the pages);
* on a seat whose customer.yaml sets ``limits.mode: proceed``, a task past the
  allowance never waits: ``approve-standing`` writes the approval SMD's ``approve`` writes,
  attributed to the setting (``allowance.approve_standing``);
* a RELEASE keeps SMD's approval file and the attempts, decision, hold figures and
  cost, so a later approval of the same pages is already so.
"""

from __future__ import annotations

import sys
from typing import Any, Callable

from .. import daemon as daemon_mod, seat_config
from .. import workspace_take as wt
from ..hand_delivery import Refused
from ..workspace_take import ALREADY, DONE, PARTWAY, PREFIX, REFUSED, STATE, Already
from . import allowance

TAKEN = wt.TAKEN
HOLD_NAME = wt.HOLD_NAME
DEBIT_NOW = wt.DEBIT_NOW
#: The wait for SMD's approval of pages past the allowance (``allowance.WORKSPACE_WAITING``).
WAITING = allowance.WORKSPACE_WAITING
#: The daemon fields a release keeps: what SMD decided and what was spent.
KEPT_ON_RELEASE = ("attempts", "allowance_decision", "allowance_hold", "cents")

BINDING = wt.Binding(
    noun="chronology",
    waiting="submitted",
    marker_max=60,  # ``medchron_progress._STAGE_RE``
    debit_now=True,
    keep_fields=KEPT_ON_RELEASE,
    keep_files=(allowance.APPROVAL_FILE,),
    retake=lambda row: str(row.get("reason") or "").startswith(WAITING),
    env=(daemon_mod.SOCKET_ENV, seat_config.SLUG_VAR, daemon_mod.RUN_DIR_ENV),
)
MARKER = BINDING.marker()


def take(d: Any, task_id: str, *, by: str) -> dict[str, Any]:
    return wt.take(d, task_id, by=by, b=BINDING)


def progress(d: Any, task_id: str, *, by: str, marker: str, cents: int | None = None) -> dict[str, Any]:
    return wt.progress(d, task_id, by=by, marker=marker, b=BINDING, cents=cents)


def release(d: Any, task_id: str, *, by: str) -> dict[str, Any]:
    return wt.release(d, task_id, by=by, b=BINDING)


def end(d: Any, task_id: str, *, by: str, code: str, cents: int | None = None) -> dict[str, Any]:
    return wt.end(d, task_id, by=by, code=code, b=BINDING, cents=cents)


def hold_allowance(d: Any, task_id: str, *, by: str, pages: int, left: int, over: int) -> dict[str, Any]:
    """The wait for SMD's approval of pages past the allowance: still ``running``."""
    if min(pages, left) < 0 or over <= 0:
        raise Refused("the wait needs pages and left >= 0, and over > 0")
    row, st = wt.mine(d, task_id, by, BINDING)
    reason = f"{WAITING}: the matter's file is {pages:,} pages, {left:,} remain in the allowance, over by {over:,}"
    if row.get("reason") == reason:
        raise Already(f"task {task_id} already waits on this approval")
    if not wt.ours(row):
        raise Refused(f"task {task_id} is {row.get('state')}; only a task the workspace runs waits on the allowance")
    attempt = int(st.get("attempts") or 0) + 1
    fig = {"pages": pages, "remaining": left, "over": over, "projected_cents": 0, "attempt": attempt}
    d._write_state(task_id, attempts=attempt, allowance_hold=fig)
    d.broker.record(task_id, "running", {"reason": reason})
    return {"ok": True, "task_id": task_id, "waiting": reason}


def approved(d: Any, task_id: str) -> int:
    """The pages SMD approved past the allowance for this task (``allowance-approval.json``)."""
    return allowance.approved_pages(d.task_dir(task_id))


def run(d: Any, act: Callable[[Any], Any]) -> int:
    return wt.run(d, act, BINDING)


def main(argv: list[str] | None = None) -> int:
    ap, verbs = wt.parser(
        "tasks.medchron.workspace_task",
        (__doc__ or "").split("\n\n")[0],
        ("hold-allowance", "approved", "approve-standing"),
    )
    for name in ("pages", "left", "over"):
        verbs["hold-allowance"].add_argument(name, type=int)
    for name in ("need", "pages", "left"):
        verbs["approve-standing"].add_argument(name, type=int)
    a = ap.parse_args(argv)
    by = a.by.strip()
    acts = {
        **wt.acts(a, BINDING),
        "hold-allowance": lambda d: hold_allowance(d, a.task_id, by=by, pages=a.pages, left=a.left, over=a.over),
        "approved": lambda d: approved(d, a.task_id),
        "approve-standing": lambda d: allowance.approve_standing(d, a.task_id, need=a.need, pages=a.pages, left=a.left),
    }
    wt.daemon_env(BINDING)
    from . import work_kind as kind_mod

    return run(kind_mod.build(), acts[a.verb])


__all__ = [
    "ALREADY",
    "Already",
    "BINDING",
    "DONE",
    "PARTWAY",
    "PREFIX",
    "REFUSED",
    "Refused",
    "STATE",
    "WAITING",
    "approved",
    "end",
    "hold_allowance",
    "main",
    "progress",
    "release",
    "take",
]


if __name__ == "__main__":
    sys.exit(main())
