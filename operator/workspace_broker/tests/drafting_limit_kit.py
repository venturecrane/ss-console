"""One invented firm whose drafting has a limit: its settings, its mailbox and its broker, for the seat's tests."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from workspace_broker import drafting_usage_seat as seat_of
from workspace_broker.tests import test_reply_binding as rb
from workspace_broker.tests.test_drafting_usage import AT, ONE, owe, payload, run

FIRST, SECOND, STAFF, SMD = "dana@firm.example", "robin@firm.example", "lee@firm.example", "desk@smd.services"
CAP_THREAD = "CONV-CAP"
FIRM = f"""
connectors:
  Email:
    adapter: msgraph
    enabled: true
    msgraph_auth:
      mailbox: {rb.MAILBOX}
scope:
  inbound_allow_from: ['@firm.example', '{SMD}']
  outbound_roster:
    - {{address: '{SMD}', class: firm_staff}}
  admins: ['{SECOND}', '{FIRST}', '{SMD}']
users:
  - {{email: '{FIRST}', role: admin, full_name: Dana Alder}}
  - {{email: '{SECOND}', role: admin, full_name: Robin Birch}}
  - {{email: '{STAFF}', role: member, full_name: Lee Cedar}}
business_hours: {{timezone: America/Phoenix}}
personas:
  - slug: operator
    skills:
      - name: medical-chronology-maintainer
        settings: {{chronology_package_cycle_anchor_day: 15}}
"""
LIMIT = f"""
drafting_cost_limit:
  per_cycle_usd: 3500
  tell_at_usd: 2800
  ask_step_usd: 1000
  work_kinds: [medchron, demand, drafting]
  copy_to: ['{SMD}']
"""


class Firm:
    """The broker, its mailbox and the folder its tables are in, at a time a test may move."""

    def __init__(self, folder: Path, monkeypatch: Any, limit: str = LIMIT) -> None:
        self.folder, self.box, self.at = folder, rb.FakeMailbox(), AT
        monkeypatch.setattr(seat_of, "now", lambda: self.at)
        self.broker = rb._broker(folder, self.box, FIRM + limit)
        assert self.broker.msgraph is not None
        self.broker.msgraph._sleep = lambda _s: None
        self.thread = CAP_THREAD
        locate = self.broker.msgraph._locate_sent
        self.broker.msgraph._locate_sent = lambda token, **kw: (  # type: ignore[method-assign]
            locate(token, **kw) if kw else {"lookup": "ok", "conversation_id": self.thread}
        )

    def settings(self, limit: str) -> None:
        (self.folder / "customer.yaml").write_text(FIRM + limit)

    def call(self, action: str, *, root: bool = False, **request: Any) -> dict[str, Any]:
        pid, uid = (999, 0) if root else (rb.GATEWAY_PID, rb.AGENT_UID)
        return self.broker.handle({"action": action, **request}, peer_pid=pid, peer_uid=uid)

    def spend(self, usd: float, rid: str = ONE, *, delivered: bool = True, **more: Any) -> dict[str, Any]:
        """A chronology that has cost ``usd``, reported by the workspace."""
        with_row = (
            sqlite3.connect(self.folder / "audit.db")
            .execute("SELECT 1 FROM sqlite_master WHERE name = 'smd_owed'")
            .fetchone()
        )
        if not with_row or not self.rows("SELECT 1 FROM smd_owed WHERE id = ?", rid):
            owe(self.folder, rid, "medchron")
        sent = payload(rid, run("worker-1", "worker", usd), delivered=delivered, **more)
        return self.call("usage_report", root=True, requests=[sent])

    def rows(self, sql: str, *values: Any) -> list[Any]:
        conn = sqlite3.connect(self.folder / "audit.db")
        try:
            return conn.execute(sql, values).fetchall()
        finally:
            conn.close()

    def mails(self) -> list[dict[str, Any]]:
        """The new messages sent (never a reply): ``to``, ``cc``, ``subject``, ``text``."""
        return [_mail(b["message"]) for b in self.box.bodies if "subject" in b.get("message", {})]

    def replies(self) -> list[str]:
        return [
            _text(b["message"]["body"]["content"]) for b in self.box.bodies if "subject" not in b.get("message", {})
        ]

    def writes(self, words: str, *, sender: str = FIRST, thread: str = CAP_THREAD, n: int = 1, body: str = "") -> str:
        """The next email the firm sends, and its Message-ID."""
        ref = f"<mail-{n}@firm.example>"
        self.box.message |= {
            "from": {"emailAddress": {"address": sender}},
            "conversationId": thread,
            "internetMessageId": ref,
            "receivedDateTime": self.at,
            "uniqueBody": {"contentType": "text", "content": words},
            "body": {"contentType": "text", "content": body or words},
        }
        self.box.sent.clear()
        return ref

    def approve(self, words: str, *, said: str = "yes", amount: Any = None, given: str = "", **mail: Any) -> dict:
        ref = self.writes(words, **mail)
        return self.call("drafting_usage_approve", message_ref=ref, said=said, amount=amount, words=given or words)

    def ask(self, sender: str = FIRST, n: int = 1) -> str:
        """The answer an email asking about usage gets."""
        ref = self.writes("Where are we on drafting this month?", sender=sender, thread="CONV-ASK", n=n)
        assert self.call("drafting_usage_read", message_ref=ref)["sent"] is True
        return self.replies()[-1]

    def pages(self) -> list[str]:
        return [row["code"] for row in rb._rows(self.broker, "DELIVERY_PROOF_FAILED")]


def _mail(message: dict[str, Any]) -> dict[str, Any]:
    def addresses(key: str) -> list[str]:
        return sorted(r["emailAddress"]["address"] for r in message.get(key) or [])

    text = _text(message["body"]["content"])
    return {
        "to": addresses("toRecipients"),
        "cc": addresses("ccRecipients"),
        "subject": message["subject"],
        "text": text,
    }


def _text(markup: str) -> str:
    for tag, plain in (("</p>", "\n\n"), ("<p>", ""), ("<br>", "\n"), ("&#x27;", "'"), ("&amp;", "&")):
        markup = markup.replace(tag, plain)
    return markup.strip()
