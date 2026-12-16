"""Whether new mail waits because the gateway is about to stop (2026-12-16).

A release restarts a seat only when a probe finds nothing running. An email
forwarded after that probe starts a turn the stop then cuts off, and a cut-off
turn is never run again (``shared/lost_turns.py``). So the poller forwards
nothing while either file in the jobs run dir says the gateway is going:

* ``quiesce`` carrying ``"workspace": true``. The release sets that flag only
  while nothing but the client workspace's own calls stands between it and the
  restart, and takes its idle answer from a probe made after the flag stood
  (``operator/bin/lib/fleet/busy.py`` ``_hold_workspace``). A marker WITHOUT the
  flag is a release waiting on a busy seat, for up to an hour: mail goes through.
* ``gateway-stopping``, written by the supervisor when the Machine is stopping
  for any reason (``operator/runners/supervisor/entrypoint-supervisor.sh``). It
  is its own file because the supervisor leaves another writer's live quiesce
  alone, and that one need not carry the flag.

Both carry an expiry. An expired, missing or unreadable one holds nothing, so a
writer that died never stops a firm's mail. A seat with no job lanes has no run
dir and is never held.

THE WINDOW LEFT. A forward that passed this check just before the flag stood,
and that the gateway admits only after the release's probe, is not seen as busy.
That email is still not lost or doubled: not admitted, it is retried; admitted
and not started, it runs at the next start; started, the no-reply check takes it
at the next start.
"""

from __future__ import annotations

import json
import os
import time
from typing import Any

from shared import seat_layout

QUIESCE = "quiesce"
STOPPING = "gateway-stopping"


def _live(path: str, now: float) -> dict[str, Any]:
    """The file's record while it stands, else {}."""
    try:
        with open(path, encoding="utf-8") as fh:
            doc = json.load(fh)
        return doc if float(doc["until"]) > now else {}
    except (OSError, ValueError, TypeError, KeyError):
        return {}


def active(*, run_dir: str = seat_layout.JOBS_RUN, now: float | None = None) -> bool:
    """True while new mail should wait in the mailbox."""
    at = time.time() if now is None else now
    if _live(os.path.join(run_dir, STOPPING), at):
        return True
    return _live(os.path.join(run_dir, QUIESCE), at).get("workspace") is True


__all__ = ["QUIESCE", "STOPPING", "active"]
