"""A recorded rule is watched until its install run says installed.

``establish_install_watch`` / ``establish_install_check``, under the
establishment lock (review 2026-11-19). The check reads each due run's status
here (``EstablishmentStore.status``) and returns the ones that ended in anything
else, can no longer be read, or are still not installed after
:data:`INSTALL_GIVE_UP_S`; the seat logs those at ERROR and SMD is owed them. The
watch lives in the audit DB beside the rules, so a restart does not forget it.

Ids and times only; never a rule's words.
"""

from __future__ import annotations

import logging
import time
from typing import Any

from .broker_context import BrokerContext
from .establishment_validation import (
    EstablishmentValidationError,
    _require_id,
    _require_proposal_id,
)
from core.knowledge_base import rule_owed_close, rule_retire_verbs

logger = logging.getLogger(__name__)

INSTALL_CHECK_AFTER_S = 5 * 60
INSTALL_GIVE_UP_S = 25 * 60

VERB_WATCH = "establish_install_watch"
VERB_CHECK = "establish_install_check"
VERBS: tuple[str, ...] = (VERB_WATCH, VERB_CHECK)

_CREATE = """CREATE TABLE IF NOT EXISTS own_rule_install_watch (
  run_id TEXT PRIMARY KEY, proposal_id TEXT NOT NULL, committed_at REAL NOT NULL, done_at REAL)"""


def _pending_store(broker: BrokerContext) -> Any:
    store = broker.establishment
    if store is None:
        raise ValueError("establishment spool not configured on this broker")
    return store._require_pending()


def _connect(pending: Any) -> Any:
    conn = pending._connect()
    conn.execute(_CREATE)
    return conn


def install_watch(broker: BrokerContext, request: dict[str, Any]) -> dict[str, Any]:
    """Watch one rule's run until it says installed."""
    pending = _pending_store(broker)
    proposal_id = _require_proposal_id(request.get("proposal_id"))
    run_id = _require_id(request.get("run_id"), "run_id")
    conn = _connect(pending)
    try:
        with conn:
            conn.execute(
                "INSERT OR IGNORE INTO own_rule_install_watch (run_id, proposal_id, committed_at) VALUES (?, ?, ?)",
                (run_id, proposal_id, time.time()),
            )
    finally:
        conn.close()
    return {"ok": True}


def _installed(pending: Any, proposal_id: str) -> bool:
    """Did another reader of the run's one-shot result already see it install?
    ``status`` stamps ``installed_at`` on the proposal whoever reads it."""
    row = pending.get(proposal_id) or {}
    return row.get("installed_at") is not None


def _verdict(store: Any, run_id: str, age: float, pending: Any = None, proposal_id: str = "") -> str:
    """``""`` installed, ``"wait"`` not yet due to give up, else why it failed."""
    try:
        answer = store.status({"run_id": run_id})
    except (EstablishmentValidationError, ValueError):
        # 2026-11-23: the result is one-shot; a run another reader collected
        # is installed when its proposal says so, not "lost".
        if pending is not None and proposal_id and _installed(pending, proposal_id):
            return ""
        return "its run can no longer be read"
    result = answer.get("result") if isinstance(answer, dict) else None
    if isinstance(result, dict):
        status = str(result.get("status") or "")
        return "" if status == "installed" else f"its install ended {status[:40] or 'without a status'}"
    return "it is still not installed" if age >= INSTALL_GIVE_UP_S else "wait"


def _owe_install(broker: BrokerContext, pending: Any, proposal_id: str, why: str, age: float) -> str:
    """The person was told the rule is recorded and its install did not say so.
    The store is read first (``rule_owed_close.judge``, 2026-12-02): a rule it
    carries is installed (stamped, and what was owed for it closed), a store
    that cannot vouch for it is read again on the next check (``retry``) until
    ``RETRY_GIVE_UP_S``, and then that is owed (``unreadable``, review
    2026-12-02); a rule absent from a usable store is owed (``failed``). Owed
    here so the triage lists it until closed (review 2026-11-19), keyed on the
    email the proposal came from."""
    verdict = rule_owed_close.judge(broker, pending, proposal_id, age=age)
    if verdict in (rule_owed_close.INSTALLED, rule_owed_close.RETRY):
        return verdict
    if not rule_owed_close.owe_failed(broker, proposal_id, rule_owed_close.owed_why(verdict, why, age)):
        logger.error("own_rule_verbs: an install failure of %s could not be recorded as owed", proposal_id)
    return verdict


def install_check(broker: BrokerContext, request: dict[str, Any]) -> dict[str, Any]:
    """Read every due run once; return the failures, and mark each one settled."""
    pending = _pending_store(broker)
    store = broker.establishment
    now = time.time()
    conn = _connect(pending)
    try:
        due = conn.execute(
            "SELECT run_id, proposal_id, committed_at FROM own_rule_install_watch "
            "WHERE done_at IS NULL AND committed_at <= ?",
            (now - INSTALL_CHECK_AFTER_S,),
        ).fetchall()
    finally:
        conn.close()
    failed: list[dict[str, str]] = []
    settled: list[str] = []
    for run_id, proposal_id, committed_at in due:
        age = now - float(committed_at)
        why = _verdict(store, str(run_id), age, pending, str(proposal_id))
        if why == "wait":
            continue
        verdict = _owe_install(broker, pending, str(proposal_id), why, age) if why else rule_owed_close.INSTALLED
        if verdict == rule_owed_close.RETRY:
            continue
        if not why:
            rule_owed_close.on_installed(broker, str(proposal_id))
        elif verdict != rule_owed_close.INSTALLED:
            owed = rule_owed_close.owed_why(verdict, why, age)
            failed.append({"proposal_id": str(proposal_id), "run_id": str(run_id), "why": owed})
        settled.append(str(run_id))
    if settled:
        conn = _connect(pending)
        try:
            with conn:
                conn.executemany(
                    "UPDATE own_rule_install_watch SET done_at=? WHERE run_id=?",
                    [(now, run_id) for run_id in settled],
                )
        finally:
            conn.close()
    # The same pass reads back SMD's rule retires (rule_retire_verbs): the step
    # that sees one land writes its audit row and stamps its row, once.
    rule_retire_verbs.read_back(broker)
    return {"ok": True, "failed": failed}


HANDLERS = {
    VERB_WATCH: install_watch,
    VERB_CHECK: install_check,
}

__all__ = [
    "HANDLERS",
    "INSTALL_CHECK_AFTER_S",
    "INSTALL_GIVE_UP_S",
    "VERBS",
    "install_check",
    "install_watch",
]
