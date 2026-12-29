"""The hand-over's clock on the seat: each lane daemon's tick asks the broker to end every
hand-over row past its deadline (workspace_broker/handover.py ``sweep``, verb ``handover_sweep``,
root only), at most once a minute per daemon. The broker ends each row once and pages SMD; the
seat keeps the clock whether or not the firm's workspace or smd-ops is alive. Never raises."""

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)

#: How often one daemon asks. Several lane daemons asking is harmless: a row is ended once.
SWEEP_SECONDS = 60.0


def sweep(d: Any) -> bool:
    """Ask the broker for the sweep when a minute has passed since this daemon last asked.
    True when it asked (whatever the answer)."""
    now = float(d.clock())
    if now - float(getattr(d, "_handover_swept_at", float("-inf"))) < SWEEP_SECONDS:
        return False
    # A lane's own broker wrapper (DraftingBroker and its twins) holds the runner's client as ``client``.
    ask = getattr(d.broker, "handover_sweep", None) or getattr(
        getattr(d.broker, "client", None), "handover_sweep", None
    )
    if ask is None:
        return False
    d._handover_swept_at = now
    try:
        ask()
    except Exception as exc:  # noqa: BLE001 - the tick goes on; the next minute asks again
        logger.warning("the hand-over sweep was not answered: %s", exc)
    return True


__all__ = ["SWEEP_SECONDS", "sweep"]
