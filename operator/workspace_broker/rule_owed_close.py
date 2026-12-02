"""A recorded rule observed installed closes what SMD owed for it (2026-12-02).

WHY. On a client seat on 2026-12-01, 14 of 18 open ``rule_stated`` items were
for rules already in the store, and rows said ``rule_install_failed`` for rules
the store carried: SMD's list of what it owes the firm was wrong.

WHICH ROW A RULE CLOSES. A ``rule_stated`` item is keyed on the email that
stated the rule (``shared/rules_by_hand.py`` records one per call, with no rule
text, so one email stating three rules leaves three identical items). A
proposal's evidence is the email its ``RULE_PROPOSED`` audit row names as
``source_ref`` (the ``pending_rules`` table keeps no source). An installed
proposal closes exactly ONE open item of that email, the oldest, and marks it
``closed_why = "rule <id> installed"``, so seeing the same install twice closes
nothing more. A proposal that failed closes nothing: its item stays open.

Items it never closes: "reply about a rule" items (``rules_by_hand.reply_note``),
keyed on a reply that may restate, confirm or merely mention a rule. Nothing in
code says which rule a reply is about, so they stay for SMD to close in
work-health-closed.yaml.

A ``rule_install_failed`` item names its proposal in its detail
(:func:`install_failed_detail`); an install observed later closes it.

INSTALLED BY THE STORE (B). Before an install is owed as failed, the store is
read (``rule_store_read``): the rule present under a vouching manifest is
installed (``installed_at`` is stamped from its committed run, the same
conditional write ``EstablishmentStore.status`` makes), a store that cannot be
trusted is read again on the next check, and only a rule absent from a usable
store is a failure.

Every close is recorded on the item itself (``closed_at``, ``closed_why`` naming
the proposal), the way ``smd_owed.close_for_job`` records its close.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from collections.abc import Iterable
from typing import Any

from . import rule_store_read, smd_owed
from .audit_ledger import _iso_utc
from .broker_context import BrokerContext

logger = logging.getLogger(__name__)

INSTALLED = "installed"
RETRY = "retry"
FAILED = "failed"

#: The detail ``rules_by_hand.record`` writes for a stated rule (the overlay's
#: ``propose_answer``), as opposed to "reply about a rule".
STATED_PREFIX = "rule stated;"
_RULE_SCOPES = ("firm_adjust", "person")


def install_failed_detail(proposal_id: str, why: str) -> str:
    """The detail of a ``rule_install_failed`` item: names the proposal first."""
    return f"rule {proposal_id} was confirmed and recorded, but {why}"


def closed_why(proposal_id: str) -> str:
    return f"rule {proposal_id} installed"


def norm_ref(ref: Any) -> str:
    """An email id as two are compared: no angle brackets, no case."""
    return str(ref or "").strip().strip("<>").strip().casefold()


def _proposed(conn: sqlite3.Connection, proposal_id: str | None = None) -> Iterable[dict[str, Any]]:
    """``RULE_PROPOSED`` metadata of rule scopes (one proposal, or all)."""
    like = f'%"proposal_id":"{proposal_id}"%' if proposal_id else "%"
    try:
        rows = conn.execute(
            "SELECT metadata FROM audit_log WHERE action_type='RULE_PROPOSED' AND metadata LIKE ? ORDER BY ts",
            (like,),
        ).fetchall()
    except sqlite3.Error:
        return []
    out = []
    for (raw,) in rows:
        try:
            meta = json.loads(raw or "{}")
        except ValueError:
            continue
        if isinstance(meta, dict) and meta.get("scope") in _RULE_SCOPES and meta.get("proposal_id"):
            if proposal_id is None or meta["proposal_id"] == proposal_id:
                out.append(meta)
    return out


def proposal_ref(db_path: str, proposal_id: str) -> str:
    """The email a proposal's evidence came from, or ``""``."""
    try:
        conn = sqlite3.connect(db_path, timeout=5.0)
    except sqlite3.Error:
        return ""
    try:
        found = list(_proposed(conn, proposal_id))
    finally:
        conn.close()
    return str(found[0].get("source_ref") or "") if found else ""


def refs_by_proposal(conn: sqlite3.Connection) -> dict[str, str]:
    """Every rule proposal's email (the replay's read)."""
    return {str(m["proposal_id"]): str(m.get("source_ref") or "") for m in _proposed(conn)}


def _open_stated(conn: sqlite3.Connection, ref: str) -> list[sqlite3.Row]:
    want = norm_ref(ref)
    rows = conn.execute(
        "SELECT id, request_ref, detail FROM smd_owed WHERE kind=? AND closed_at IS NULL ORDER BY created_at, id",
        (smd_owed.KIND_RULE,),
    ).fetchall()
    return [r for r in rows if norm_ref(r["request_ref"]) == want and str(r["detail"]).startswith(STATED_PREFIX)]


def close_for_installed(db_path: str | None, proposal_id: str, ref: str) -> list[str]:
    """Close one open stated item of ``ref``'s email and every open install
    failure naming ``proposal_id``. Idempotent. Returns the ids closed; never raises."""
    if not db_path:
        return []
    why = closed_why(proposal_id)
    try:
        conn = smd_owed._connect(db_path)
        try:
            with conn:
                closed = [
                    str(r[0])
                    for r in conn.execute(
                        "SELECT id FROM smd_owed WHERE kind=? AND closed_at IS NULL AND detail LIKE ?",
                        (smd_owed.KIND_INSTALL, f"rule {proposal_id} %"),
                    ).fetchall()
                ]
                done = conn.execute(
                    "SELECT 1 FROM smd_owed WHERE kind=? AND closed_why=?", (smd_owed.KIND_RULE, why)
                ).fetchone()
                stated = _open_stated(conn, ref) if ref and done is None else []
                if stated:
                    closed.append(str(stated[0]["id"]))
                now = _iso_utc()
                conn.executemany(
                    "UPDATE smd_owed SET closed_at=?, closed_why=? WHERE id=? AND closed_at IS NULL",
                    [(now, why, owed_id) for owed_id in closed],
                )
        finally:
            conn.close()
    except sqlite3.Error:
        logger.exception("rule_owed_close: the items owed for rule %s could not be closed", proposal_id)
        return []
    if closed:
        logger.info("rule %s installed: closed owed items %s", proposal_id, ",".join(closed))
    return closed


def closed_for(db_path: str | None, proposal_id: str) -> list[str]:
    """Every owed item closed for this rule's install, whenever it was."""
    if not db_path:
        return []
    try:
        conn = smd_owed._connect(db_path)
        try:
            rows = conn.execute("SELECT id FROM smd_owed WHERE closed_why=? ORDER BY id", (closed_why(proposal_id),))
            return [str(r[0]) for r in rows.fetchall()]
        finally:
            conn.close()
    except sqlite3.Error:
        return []


def on_installed(broker: BrokerContext, proposal_id: str) -> list[str]:
    """An install was observed: close what was owed for it."""
    db = broker.audit_db_path
    return close_for_installed(db, proposal_id, proposal_ref(db, proposal_id) if db else "")


def judge(broker: BrokerContext, pending: Any, proposal_id: str, *, write: bool = True) -> str:
    """Whether a rule whose run did not say installed is installed after all:
    INSTALLED (stamped and closed, when ``write``), RETRY or FAILED."""
    state = rule_store_read.read_store().presence(proposal_id)
    if state == rule_store_read.UNUSABLE:
        return RETRY
    if state == rule_store_read.ABSENT:
        return FAILED
    if write:
        row = pending.get(proposal_id) or {}
        run_id = str(row.get("consumed_run_id") or "")
        if run_id and not row.get("for_admin"):
            pending.mark_installed(run_id)
        on_installed(broker, proposal_id)
    return INSTALLED


def owe_failed(broker: BrokerContext, proposal_id: str, why: str) -> bool:
    """Record an install failure as owed, keyed on the proposal's email."""
    db = broker.audit_db_path
    append = broker.ledger.append if broker.ledger is not None else None
    ref = proposal_ref(db, proposal_id) if db else ""
    return smd_owed.record(db, append, smd_owed.KIND_INSTALL, ref, install_failed_detail(proposal_id, why))


__all__ = [
    "FAILED",
    "INSTALLED",
    "RETRY",
    "close_for_installed",
    "closed_for",
    "closed_why",
    "install_failed_detail",
    "judge",
    "norm_ref",
    "on_installed",
    "owe_failed",
    "proposal_ref",
    "refs_by_proposal",
]
