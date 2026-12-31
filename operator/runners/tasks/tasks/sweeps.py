"""The seat's own sweeps, each run from every kind daemon (``Daemon``), never raising.

* :func:`before_wipe`, at the top of each tick's wipe (``Daemon.wipe_expired``): the hourly
  unrecorded-spend sweep (``spend.py``), before a workdir whose usage it reads can go, then the
  prune of set-aside envelopes (``retention.prune_set_aside``), in that order as before.
* :func:`after_tick`, after each tick of the daemon's loop (``Daemon.run_forever``): the handed request's
  clock (``handover_tick.py``: handed rows past their deadline end and page SMD). It runs after the
  tick, outside it, so a tick's own broker traffic is what it was.
"""

from __future__ import annotations

from typing import Any

from . import handover_tick, retention, spend


def before_wipe(d: Any) -> None:
    spend.sweep(d)
    retention.prune_set_aside(d)


def after_tick(d: Any) -> None:
    handover_tick.sweep(d)


__all__ = ["after_tick", "before_wipe"]
