"""``reply_dispatched``: did this broker send the Operator's reply stamped with one dispatch nonce? (2026-12-23)

A reply whose broker answer was lost (the seat's socket read timed out while the broker was still sending) may be
in the person's inbox. The broker wrote ``CONFIRM_SEND_DISPATCHED`` when the vendor call returned, carrying the
seat's per-send ``dispatch_ref`` (``transmit_verbs._CALLER_AUDIT_KEYS``). The seat asks here, by that nonce, so a
reply that went is counted as sent for everything that keys off a sent reply (the overlay's ``reply_confirm``),
and one that did not stays a failure. The answer is read from the broker's own ledger, never from the caller.

Only the Operator's own reply verbs are read (``msgraph_reply``, ``agentmail_reply``), and only ``outcome: sent``.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from .broker_context import BrokerContext
from .digest_ref import valid_dispatch_ref

VERB = "reply_dispatched"
_REPLY_VERBS = ("msgraph_reply", "agentmail_reply")
_SQL = (
    "SELECT metadata FROM audit_log WHERE action_type = 'CONFIRM_SEND_DISPATCHED'"
    " AND json_extract(metadata, '$.dispatch_ref') = ?"
    " AND json_extract(metadata, '$.verb') IN (?, ?)"
    " AND json_extract(metadata, '$.outcome') = 'sent' LIMIT 1"
)


def verb(broker: BrokerContext, _action: str, request: dict[str, Any], _pid: int, _uid: int | None) -> dict[str, Any]:
    """``{"ok": True, "dispatched": bool, "sent_id": str}`` for the nonce asked about. A malformed nonce is refused;
    an unreadable ledger raises, so the seat never reads "could not look" as "not sent"."""
    ref = request.get("dispatch_ref")
    if not isinstance(ref, str) or not valid_dispatch_ref(ref):
        raise ValueError("dispatch_ref must be the send's 32-hex nonce")
    db_path = broker.audit_db_path
    if not db_path:
        raise ValueError("this broker has no audit ledger to read")
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=5)
    try:
        row = conn.execute(_SQL, (ref, *_REPLY_VERBS)).fetchone()
    finally:
        conn.close()
    if row is None:
        return {"ok": True, "dispatched": False, "sent_id": ""}
    meta = json.loads(row[0] or "{}")
    sent_id = next((str(meta[k]) for k in ("vendor_message_id", "message_id") if meta.get(k)), "")
    return {"ok": True, "dispatched": True, "sent_id": sent_id}


__all__ = ["VERB", "verb"]
