"""What the control and the Operator's older path have to know of each other, read from the broker's audit log and
written there: whether the Operator has itself answered an email, whether it waits to hear from someone, and that an
email arrived which the control answers for (control_verbs.py).
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .broker_context import BrokerContext
from .msgraph_ops import MsGraphRefused

#: Where the arrival row of an email says it was taken in; the older path's rows say ``webhook``.
SURFACE = "control"


class AnsweredByOperator(MsGraphRefused):
    """The Operator has answered this very email by its own path, so no second reply went."""


class FilesNotSent(MsGraphRefused):
    """The files may not go with this reply, so no reply went."""


def answered(conn: sqlite3.Connection, graph_id: str) -> str:
    """The id of the reply the Operator sent to a listed email by its own path, or empty. A reply that says it could
    not, or promises to look into it, answers nothing. The control's own replies are other rows of the log."""
    row = conn.execute("SELECT * FROM control_emails WHERE graph_id = ?", (graph_id,)).fetchone()
    if row is None:
        return ""
    since = datetime.fromtimestamp(row["listed_at"], timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
    said = conn.execute(
        "SELECT metadata FROM audit_log WHERE action_type = 'REPLY_SENT' AND ts >= ? ORDER BY ts", (since,)
    ).fetchall()
    emails = {graph_id, row["internet_message_id"]} - {""}
    for (raw,) in said:
        try:
            meta = json.loads(raw or "{}")
        except ValueError:
            continue
        if not isinstance(meta, dict) or meta.get("could_not"):
            continue
        if {str(meta.get("in_reply_to") or ""), str(meta.get("message_id") or "")} & emails:
            return str(meta.get("sent_message_id") or "") or f"operator:{graph_id}"
    return ""


#: What the older path may be waiting to hear on from a person, by the table it keeps it in.
_OPEN = {
    "pending_rules": "SELECT 1 FROM pending_rules WHERE consumed_at IS NULL AND declined_at IS NULL "
    "AND lapsed_at IS NULL AND expires_at >= :now AND kind != 'ops_request' "
    "AND (instructed_by = :who OR (:admin AND for_admin = 1)) LIMIT 1",
    "send_as_acts": "SELECT 1 FROM send_as_acts WHERE status IN ('open', 'sending') AND approver = :who "
    "AND expires_at >= :now LIMIT 1",
}


def waiting(customer: Path, conn: sqlite3.Connection, who: str, now: float) -> bool:
    from .enrollment_verbs import _admins  # here: it loads the enrollment store

    asked = {"now": now, "who": who, "admin": int(who in _admins(customer))}
    there = {n for (n,) in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    return any(conn.execute(sql, asked).fetchone() is not None for table, sql in _OPEN.items() if table in there)


def arrived(broker: BrokerContext, graph_id: str, sender: str, text: str) -> None:
    """The ``INBOUND_RECEIVED`` row of an email no turn runs for, in the form the older path's router writes it
    (hermes-smd-webhook-router ``_emit_inbound_received``): ids and hashes, no address and no text. The control only
    takes mail from the firm's own roster, which is what ``internal`` says."""
    from shared import audit_contract, inbound  # pyright: ignore[reportMissingImports]

    envelope = inbound.make_envelope(
        content=text,
        source="msgraph",
        surface=SURFACE,
        verification="verified",
        trust_class=inbound.TRUST_CLASS_INTERNAL,
    )
    if broker.ledger is None:  # control_verbs refuses every verb without one
        raise ValueError("the broker has no audit ledger")
    said: dict[str, Any] = {"per_inbound_received": True, "customer": broker.customer_slug, **envelope.audit_metadata()}
    if key := audit_contract.sender_key(sender):
        said["sender_key"] = key
    row = {"action_type": "INBOUND_RECEIVED", "actor": "operator"}
    broker.ledger.append({**row, "metadata": json.dumps({**said, "vendor_message_id": graph_id})})


def replied(conn: sqlite3.Connection, graph_id: str) -> bool:
    """Whether the control has sent, or is sending, a reply to this email. False on a seat that never had it on."""
    there = "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'control_replies'"
    if conn.execute(there).fetchone() is None:
        return False
    return conn.execute("SELECT 1 FROM control_replies WHERE graph_id = ?", (graph_id,)).fetchone() is not None


__all__ = ["SURFACE", "AnsweredByOperator", "FilesNotSent", "answered", "arrived", "replied", "waiting"]
