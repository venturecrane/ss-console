"""Whether new mail waits because the gateway is about to stop (2026-12-16).

A release restarts a seat only when a probe finds nothing running. An email
forwarded after that probe starts a turn the stop then cuts off, and a cut-off
turn is never run again (``shared/lost_turns.py``). So the poller forwards
nothing while either file in the tasks run dir says the gateway is going:

* ``quiesce`` carrying ``"workspace": true``. The release sets that flag only
  while nothing but the client workspace's own calls stands between it and the
  restart, and takes its idle answer from a probe made after the flag stood
  (``operator/bin/lib/fleet/busy.py`` ``_hold_workspace``). A marker WITHOUT the
  flag is a release waiting on a busy seat, for up to an hour: mail goes through.
  So is one that adds ``"restarted": true``: the release is checking the seat it
  has already restarted, which takes up to half an hour more.
* ``gateway-stopping``, written by the supervisor when the Machine is stopping
  for any reason (``operator/runners/supervisor/entrypoint-supervisor.sh``). It
  is its own file because the supervisor leaves another writer's live quiesce
  alone, and that one need not carry the flag.

Both carry an expiry. An expired, missing or unreadable one holds nothing, so a
writer that died never stops a firm's mail. A seat with no kinds of work has no run
dir and is never held.

NO WINDOW BETWEEN THE CHECK AND THE PROBE. A forward already under way when the
flag goes up must read as busy. So :class:`Forwarding` writes its own file FIRST
and looks for the flag second, while the release raises the flag first and probes
second (``remote_busy_probe.py`` reads the file): whichever comes first, one of
them sees the other. The file outlasts the gateway's answer by a few seconds,
because a turn shows as running a moment after the email is admitted, and it
expires by itself, so a poller that died holds no release.
"""

from __future__ import annotations

import json
import logging
import os
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

from shared import seat_layout

logger = logging.getLogger("hermes-smd-msgraph-poller")

QUIESCE = "quiesce"
STOPPING = "gateway-stopping"
#: Beside the poller's state file; read by the release's probe.
FORWARDING = "forwarding.json"
#: Longer than the poller waits for an answer (30 s) ...
UNDER_WAY_S = 60.0
#: ... and, once answered, long enough for the turn to show as running.
SETTLE_S = 10.0


def _live(path: str, now: float) -> dict[str, Any]:
    """The file's record while it stands, else {}."""
    try:
        with open(path, encoding="utf-8") as fh:
            doc = json.load(fh)
        return doc if float(doc["until"]) > now else {}
    except (OSError, ValueError, TypeError, KeyError):
        return {}


def active(*, run_dir: str = seat_layout.TASKS_RUN, now: float | None = None) -> bool:
    """True while new mail should wait in the mailbox."""
    at = time.time() if now is None else now
    if _live(os.path.join(run_dir, STOPPING), at):
        return True
    marker = _live(os.path.join(run_dir, QUIESCE), at)
    return marker.get("workspace") is True and marker.get("restarted") is not True


class Waiting(Exception):
    """New mail waits in the mailbox: the gateway is about to stop."""


class Forwarding:
    """Says one forward is under way, for the release's probe to read."""

    def __init__(self, path: str, is_active: Callable[[], bool] = active) -> None:
        self._path = path
        self._is_active = is_active

    def _say(self, seconds: float) -> None:
        """Best-effort: a volume that refuses this write must not stop mail."""
        tmp = self._path + ".tmp"
        try:
            os.makedirs(os.path.dirname(self._path), exist_ok=True)
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump({"until": time.time() + seconds}, fh)
            os.replace(tmp, self._path)
        except OSError as exc:
            logger.warning("msgraph poller: could not say a forward is under way (%s)", exc)

    @contextmanager
    def one(self, *, retry: bool) -> Iterator[None]:
        """``with`` one forward. Raises :class:`Waiting` when mail should wait.

        A ``retry`` of an email the gateway has not been taking says nothing: a
        gateway that is down or frozen would otherwise read as busy for as long as
        it holds mail, and the release that repairs it would wait on it. The
        gateway taking it is said either way, because its turn starts then."""
        if not retry:
            self._say(UNDER_WAY_S)
        if self._is_active():
            if not retry:
                self._say(0)
            raise Waiting
        try:
            yield
        except BaseException:
            if not retry:
                self._say(SETTLE_S)  # it may have been taken without an answer
            raise
        self._say(SETTLE_S)


__all__ = ["FORWARDING", "QUIESCE", "STOPPING", "Forwarding", "Waiting", "active"]
