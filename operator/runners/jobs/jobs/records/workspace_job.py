"""The firm's workspace takes a waiting records job from the seat, and gives it back.

    python -m jobs.records.workspace_job take <job_id> --by workrunner
    python -m jobs.records.workspace_job progress <job_id> <marker> --by workrunner [--cents N]
    python -m jobs.records.workspace_job release <job_id> --by workrunner
    python -m jobs.records.workspace_job end <job_id> could-not <reason_code> --by workrunner [--cents N]

Every lane's take (``jobs.workspace_take``, which says how each works), bound to the
records lane: the waiting row is ``queued`` (its note ``lane_unproven: matter-records``),
a stage keeps 40 characters (``records_ledger._fields``), and a record of spend needs
no debit date (the lane dates each cents increase when it is written, ``records_spend``).
"""

from __future__ import annotations

import sys

from .. import daemon as daemon_mod, seat_config
from .. import workspace_take as wt
from .send_check import send_in_progress

BINDING = wt.Binding(
    noun="records",
    waiting="queued",
    marker_max=40,
    debit_now=False,
    env=(
        daemon_mod.SOCKET_ENV,
        seat_config.SLUG_VAR,
        daemon_mod.RUN_DIR_ENV,
        "SMD_RECORDS_QUEUE_DIR",
    ),  # records_lane.QUEUE_ENV
    busy=send_in_progress,  # a send cut short is finished by its own --confirm, never released or ended
)


def main(argv: list[str] | None = None) -> int:
    ap, _verbs = wt.parser("jobs.records.workspace_job", (__doc__ or "").split("\n\n")[0])
    a = ap.parse_args(argv)
    wt.daemon_env(BINDING)
    from .. import records_lane  # the lane's module loads the whole records runner: only for the CLI

    return wt.run(records_lane.build_lane(daemon_mod.build()), wt.acts(a, BINDING)[a.verb], BINDING)


if __name__ == "__main__":
    sys.exit(main())
