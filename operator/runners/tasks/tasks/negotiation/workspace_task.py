"""The firm's workspace takes a waiting negotiation watch run from the seat, and gives it back.

    python -m tasks.negotiation.workspace_task take <task_id> --by workrunner
    python -m tasks.negotiation.workspace_task progress <task_id> <marker> --by workrunner [--cents N]
    python -m tasks.negotiation.workspace_task release <task_id> --by workrunner
    python -m tasks.negotiation.workspace_task end <task_id> could-not <reason_code> --by workrunner [--cents N]

and what the run works from and what it enters:
``python -m tasks.negotiation.plan_by_workspace <task_id> --by workrunner`` (read only) and
``python -m tasks.negotiation.enter_by_workspace <task_id> <record.json> --by workrunner --dry-run`` then
``--confirm <digest> --plan <plan>``, which enters the rows, sends the notices and ends the task delivered.

Root only, on the seat, with the tasks venv's python. Each prints one JSON line and exits 0 (done),
4 (already so: an idempotent repeat, nothing written), 2 (refused, nothing written) or 3 (a write
failed partway; the same command again finishes it).

The take, progress, release and end are every kind's (``tasks.workspace_take``, which says how each
works); this module binds them to the negotiation watch:

* the WAITING ROW is ``queued`` (the broker's ``negotiation_task_submit`` queues each weekday slot's
  run), and the release edge ``running -> queued`` is the ledger's ``RELEASE_EDGE``
  (``workspace_broker/negotiation_ledger.py``), admitted only off a ``workrunner`` reason;
* a stage note keeps 40 characters (the ledger's ``stage`` column);
* spend is dated by the ledger as each increase is written (``negotiation_spend``), so no record
  carries ``debit_now``;
* a release keeps the attempts and the cost; an entry begun and not finished holds the take
  (``workspace_write.busy``): only its own confirm finishes it.

WHY (2026-12-08). The weekday watch missed real offers, demands and a carrier's acceptances
(``docs/plans/document-deliverables/remaining-kinds.md``, "Negotiation"). It moves onto the Document Deliverables System
in the firm's workspace, where the readers each list every matter's events and code counts the entries
they give alike (``votes``); the seat keeps the writes, the cursor and what the firm is emailed.
"""

from __future__ import annotations

import sys
from typing import Any, Callable

from .. import arrivals, daemon as daemon_mod, negotiation_work_kind, seat_config, workspace_take as wt, workspace_write
from ..matter import store as page_store_mod
from . import plan_budget, state as state_mod
from ..workspace_take import ALREADY, DONE, PARTWAY, PREFIX, REFUSED, STATE, Already, Refused

#: The broker's waiting state for a scheduled run (``negotiation_ledger._ALLOWED_NEXT``).
WAITING = "queued"
#: The ledger keeps a stage note of 40 characters (``negotiation_ledger._apply``).
MARKER_MAX = 40

BINDING = wt.Binding(
    noun="negotiation watch",
    waiting=WAITING,
    marker_max=MARKER_MAX,
    debit_now=False,
    keep_fields=("attempts", "cents"),
    # The kind's own settings, and the Smokeball client's (the names the daemon passes its children).
    env=(
        daemon_mod.SOCKET_ENV,
        seat_config.SLUG_VAR,
        daemon_mod.RUN_DIR_ENV,
        negotiation_work_kind.QUEUE_ENV,
        state_mod.STATE_ENV,
        arrivals.DATA_ENV,
        page_store_mod.ENV,
        *(n for n in daemon_mod.CHILD_ENV_PASS if n.startswith("SMOKEBALL_")),
    ),
    busy=workspace_write.busy,
)


def build() -> Any:
    """The negotiation kind of work as the seat runs it, or None when the seat runs none."""
    from ..negotiation_work_kind import build_work_kind

    return build_work_kind(daemon_mod.build())


def take(d: Any, task_id: str, *, by: str) -> dict[str, Any]:
    return wt.take(d, task_id, by=by, b=BINDING)


def progress(d: Any, task_id: str, *, by: str, marker: str, cents: int | None = None) -> dict[str, Any]:
    return wt.progress(d, task_id, by=by, marker=marker, b=BINDING, cents=cents)


def release(d: Any, task_id: str, *, by: str) -> dict[str, Any]:
    return wt.release(d, task_id, by=by, b=BINDING)


def end(d: Any, task_id: str, *, by: str, code: str, cents: int | None = None) -> dict[str, Any]:
    """The task ended failed, and its plan read's kept reads removed (``plan_budget.forget``; a release's
    ``keep_only`` removes them with the rest of the task dir)."""
    out = wt.end(d, task_id, by=by, code=code, b=BINDING, cents=cents)
    plan_budget.forget(d, task_id)
    return out


def run(d: Any, act: Callable[[Any], Any]) -> int:
    return wt.run(d, act, BINDING)


def main(argv: list[str] | None = None) -> int:
    ap, _verbs = wt.parser("tasks.negotiation.workspace_task", (__doc__ or "").split("\n\n")[0])
    a = ap.parse_args(argv)
    wt.daemon_env(BINDING)
    return run(build(), wt.acts(a, BINDING)[a.verb])


__all__ = [
    "ALREADY",
    "Already",
    "BINDING",
    "DONE",
    "MARKER_MAX",
    "PARTWAY",
    "PREFIX",
    "REFUSED",
    "Refused",
    "STATE",
    "WAITING",
    "build",
    "end",
    "main",
    "progress",
    "release",
    "take",
]


if __name__ == "__main__":
    sys.exit(main())
