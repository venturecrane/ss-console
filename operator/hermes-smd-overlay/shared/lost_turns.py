"""Emails whose turn died with the gateway, found at the next start (2026-12-16).

Hermes runs an email it admitted but had not started when the process died. One
it HAD started it never runs again: the next start fences the admission and
settles it ``interrupted`` (``gateway/session_unattended_unknown.py``), because
nobody can know what the dead turn already did. A normal stop ends a webhook
turn the same way, with no resume. Until now the only thing that noticed was the
NO REPLY check, half an hour after the email was listed.

This reads those admissions from Hermes' own ledger after a start and marks the
listed requests they were for (``request_index.mark_turns_lost``). The same NO
REPLY check then takes each at its next tick, with its own "already answered"
and "has a task" tests and its one card per request. Nothing here re-runs a turn.

The ledger is read, never written. A row is tied to its email by the
``message_id:`` line of the prompt the turn was given, above the untrusted body.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
from pathlib import Path

from core.gatekeeper import inbound
from core.scheduler.skipped_sessions import profile_homes

from shared import request_index

logger = logging.getLogger(__name__)

#: The newest admissions looked at: a turn a stop just cut off is among the last
#: few, and the ledger of a busy seat holds thousands.
NEWEST = 500
#: A start settles its lost turns before it takes mail, but how long it takes to
#: get there varies with the seat (about four minutes at 1 GB, ten under load),
#: so the thread looks this often, this many times, and then stops.
EVERY_S = 30.0
LOOKS = 40

_SQL = (
    "SELECT payload_json FROM (SELECT seq, outcome, payload_json FROM session_admissions"
    " ORDER BY seq DESC LIMIT ?) WHERE outcome = 'interrupted'"
)


def lost_message_ids(home: Path) -> list[str]:
    """The email ids of the interrupted webhook turns in one Hermes store."""
    conn = sqlite3.connect(f"file:{home / 'state.db'}?mode=ro", uri=True, timeout=5)
    try:
        rows = conn.execute(_SQL, (NEWEST,)).fetchall()
    finally:
        conn.close()
    found = []
    for (payload,) in rows:
        try:
            doc = json.loads(payload)
            webhook = "webhook_delivery" in doc["native_text_v1"]
            message_id = inbound.prompt_message_id(doc["text"]) if webhook else ""
        except (ValueError, KeyError, TypeError):
            continue
        if message_id:
            found.append(message_id)
    return found


def run_pass(homes: list[Path] | None = None) -> int:
    """Mark every listed request whose turn was lost. Returns how many are new."""
    marked = 0
    for home in profile_homes() if homes is None else homes:
        try:
            marked += request_index.mark_turns_lost(lost_message_ids(home))
        except sqlite3.Error as exc:
            logger.warning("lost turns: cannot read %s (%s)", home / "state.db", exc)
    if marked:
        logger.warning("lost turns: %d email(s) lost their turn to a restart", marked)
    return marked


_start_lock = threading.Lock()
_started = False


def start_thread() -> bool:
    """Look after a start, in the gateway process only. Idempotent; never raises."""
    global _started
    from shared.gateway_identity import _env_says_gateway

    with _start_lock:
        if _started or not _env_says_gateway():
            return False
        _started = True

    def _loop() -> None:
        pause = threading.Event()
        for _ in range(LOOKS):
            try:
                run_pass()
            except Exception as exc:  # noqa: BLE001 - the half-hour check still finds them
                logger.warning("lost turns: pass failed (%s: %s)", type(exc).__name__, exc)
            pause.wait(EVERY_S)

    threading.Thread(target=_loop, name="smd-lost-turns", daemon=True).start()
    return True


__all__ = ["EVERY_S", "LOOKS", "lost_message_ids", "run_pass", "start_thread"]
