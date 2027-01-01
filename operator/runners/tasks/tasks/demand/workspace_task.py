"""The demand task's settings from the seat's environment, for a firm's workspace that names them here.

The firm's workspace reads a matter's record on the seat with a script it sends
(``document_deliverables/support/seat_matter_record.py`` ``RECORD_SCRIPT``), and the script takes the daemon's
environment through ``BINDING``. A workspace on an earlier release sends that same script, and one that cannot
import this module cannot read a matter's record, so the module stays while the script names it.

The commands that took a demand from the seat, gave it back, ended it and read its inputs were removed
2026-12-31: no firm's workspace takes a demand by its task. A demand is handed to the workspace as it arrives.
"""

from __future__ import annotations

from .. import daemon as daemon_mod, demand_work_kind, hand_notify, seat_config
from .. import workspace_take as wt

BINDING = wt.Binding(
    noun="demand",
    waiting="submitted",
    marker_max=60,
    debit_now=False,
    keep_fields=("attempts", "cents"),
    env=(
        daemon_mod.SOCKET_ENV,
        seat_config.SLUG_VAR,
        daemon_mod.RUN_DIR_ENV,
        demand_work_kind.QUEUE_ENV,
        demand_work_kind.INPUTS_ENV,
        *hand_notify.ENV_NAMES,
    ),
)


__all__ = ["BINDING"]
