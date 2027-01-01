"""One broker on a real store, for a test that drives its verbs (the seat's plugin tests use it too).

Names, addresses and ids are invented.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from workspace_broker.audit_ledger import LedgerWriter
from workspace_broker.establishment import EstablishmentStore
from workspace_broker.server import Broker

AGENT_UID = 1000
ATTORNEY = "pat@firm.example"
COLLEAGUE = "lee@firm.example"
SUBJECT = {"output_class": "outbound", "property": "voice"}


def _broker(tmp_path: Path) -> Broker:
    """A broker on ``tmp_path``'s database; a second call is a restart on the same one."""
    spool = tmp_path / "establish-spool"
    for child in ("staging", "runs", "results"):
        (spool / child).mkdir(parents=True, exist_ok=True)
    broker = Broker.__new__(Broker)
    broker.customer_slug = "smd"
    broker.gateway_pid = 42
    broker.agent_uid = AGENT_UID
    db_path = str(tmp_path / "audit.db")
    broker.ledger = LedgerWriter(db_path)
    broker.establishment = EstablishmentStore(spool, broker.ledger, pending_db_path=db_path)
    broker.db_path = db_path
    broker.audit_db_path = db_path
    broker.msgraph = None
    broker.agentmail = None
    return broker


def _call(broker: Broker, **request):
    return broker.handle(request, peer_pid=9999, peer_uid=AGENT_UID)


def _rows(broker: Broker, action_type: str) -> list[dict]:
    """The audit rows of one type, oldest first."""
    conn = sqlite3.connect(broker.audit_db_path)
    conn.row_factory = sqlite3.Row
    try:
        return [
            dict(r) for r in conn.execute("SELECT * FROM audit_log WHERE action_type=? ORDER BY id", (action_type,))
        ]
    finally:
        conn.close()


def _set(broker: Broker, proposal_id: str, **columns) -> None:
    """Write a pending row's columns the way time, a crash or an older image left them."""
    conn = sqlite3.connect(broker.audit_db_path)
    try:
        names = ", ".join(f"{name}=?" for name in columns)
        done = conn.execute(f"UPDATE pending_rules SET {names} WHERE proposal_id=?", (*columns.values(), proposal_id))  # noqa: S608 - built from this module's constant names, never from input
        assert done.rowcount == 1
        conn.commit()
    finally:
        conn.close()


def _rule(broker: Broker, text: str = "Keep my memos to one page.", *, by: str = ATTORNEY, subject=None) -> str:
    """A rule the rule record step has proposed and not yet committed."""
    return broker.establishment.propose(
        {"subject": subject or SUBJECT, "text": text, "instructed_by": by, "source_ref": "AAMkRule="}
    )["proposal_id"]


def _act(broker: Broker, text: str = "Create a matter for Dana Reyes.", *, by: str = ATTORNEY) -> str:
    """An act held for an administrator's yes."""
    return broker.establishment.pending.create(
        scope="act",
        subject={"tool": "create_matter"},
        text=text,
        instructed_by=by,
        kind="tool_call",
        payload={"client_name": "Dana Reyes"},
    )["proposal_id"]


def _metadata(row: dict) -> dict:
    return json.loads(row["metadata"])
