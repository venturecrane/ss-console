"""The firm's workspace takes a waiting records request from the seat, and gives it back.

    python -m jobs.records.workspace_job take <job_id> --by workrunner
    python -m jobs.records.workspace_job progress <job_id> <marker> --by workrunner [--cents N]
    python -m jobs.records.workspace_job release <job_id> --by workrunner
    python -m jobs.records.workspace_job end <job_id> could-not <reason_code> --by workrunner [--cents N]

and what the run works from and what it sends:
``python -m jobs.records.plan_by_workspace <job_id> --by workrunner`` (read only) and
``python -m jobs.records.send_by_workspace <job_id> <record.json> --by workrunner --dry-run`` then
``--confirm <digest> --plan <plan>``, which checks every file again on the seat and sends the reply once.

Root only, on the seat, with the jobs venv's python. Each prints one JSON line and exits 0 (done),
4 (already so: an idempotent repeat, nothing written), 2 (refused, nothing written) or 3 (a write
failed partway; the same command again finishes it).

The take, progress, release and end are every lane's (``jobs.workspace_take``, which says how each
works); this module binds them to the records lane:

* the WAITING ROW is ``queued`` (the broker's ``records_job_submit`` queues each request), and the
  release edge ``running -> queued`` is the ledger's ``RELEASE_EDGE`` (``workspace_broker/records_ledger.py``),
  admitted only off a ``workrunner`` reason;
* a stage note keeps 40 characters (the ledger's ``stage`` column);
* spend is dated by the ledger as each increase is written (``records_spend``), so no record carries
  ``debit_now``;
* a release keeps the attempts and the cost; a send begun and not finished holds the take
  (``workspace_write.busy``): only its own confirm finishes it.

WHY (2026-12-09). Every records request the firm sent needed SMD, by construction (each reply was an SMD
review row, and the paid page finder chose the pages: two wrong-page replies). The kind moves onto the
rebuilt job runner in the firm's workspace, where two separate reads name each item's file and code
settles it (``records_contract.picks``); the seat keeps every check of the matter, the files and the
recipient, and the one send.
"""

from __future__ import annotations

import sys
from typing import Any, Callable

from .. import daemon as daemon_mod, records_lane, seat_config, workspace_take as wt, workspace_write
from records_contract import review_row

from ..workspace_take import ALREADY, DONE, PARTWAY, PREFIX, REFUSED, STATE, Already, Refused

#: The broker's waiting state for a records request (``records_ledger.ALLOWED_NEXT``).
WAITING = "queued"
#: The ledger keeps a stage note of 40 characters (``records_ledger._fields``).
MARKER_MAX = 40

BINDING = wt.Binding(
    noun="records request",
    waiting=WAITING,
    marker_max=MARKER_MAX,
    debit_now=False,
    keep_fields=("attempts", "cents"),
    # The lane's own settings, and the Smokeball client's (the names the daemon passes its children).
    env=(
        daemon_mod.SOCKET_ENV,
        seat_config.SLUG_VAR,
        daemon_mod.RUN_DIR_ENV,
        records_lane.QUEUE_ENV,
        records_lane.INPUTS_ENV,
        records_lane.STATE_ENV,
        records_lane.CUSTOMER_YAML_ENV,
        # Where the one review row and ROOT's decision on it go (records_contract.review_row).
        review_row.REVIEW_DIR_ENV,
        review_row.DECISIONS_DIR_ENV,
        *(n for n in daemon_mod.CHILD_ENV_PASS if n.startswith("SMOKEBALL_")),
    ),
    busy=workspace_write.busy,
)


def build() -> Any:
    """The records lane as the seat runs it, or None when the seat runs none."""
    return records_lane.build_lane(daemon_mod.build())


def take(d: Any, job_id: str, *, by: str) -> dict[str, Any]:
    return wt.take(d, job_id, by=by, b=BINDING)


def progress(d: Any, job_id: str, *, by: str, marker: str, cents: int | None = None) -> dict[str, Any]:
    return wt.progress(d, job_id, by=by, marker=marker, b=BINDING, cents=cents)


def release(d: Any, job_id: str, *, by: str) -> dict[str, Any]:
    return wt.release(d, job_id, by=by, b=BINDING)


def end(d: Any, job_id: str, *, by: str, code: str, cents: int | None = None) -> dict[str, Any]:
    return wt.end(d, job_id, by=by, code=code, b=BINDING, cents=cents)


def run(d: Any, act: Callable[[Any], Any]) -> int:
    return wt.run(d, act, BINDING)


def main(argv: list[str] | None = None) -> int:
    ap, _verbs = wt.parser("jobs.records.workspace_job", (__doc__ or "").split("\n\n")[0])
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
