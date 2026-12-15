"""The hand-over end to end on what the REAL seat code returns (#4658 review, round 3): the seat's own row read
(``handover_return.read_row``) and mail read (``handover_mail.mail`` through ``Broker.handle``) feed the workspace
driver, so neither fix is shown only on a test double's answer. Every value is invented."""

from __future__ import annotations

import hashlib
import sqlite3
from datetime import datetime, timedelta, timezone


from workrunner_adapters.tests import test_handover_job as t
from workspace_broker import handover, handover_return, smd_owed


def _open(db: str, ref: str) -> str:
    env = {"request_ref": ref, "document_class": "legal_memo", "matter": {"number": "900301", "id": "M-ID-2"}}
    assert smd_owed.owe_drafting(db, lambda r: "row", env, "prior_filed_by_smd") is True
    conn = sqlite3.connect(db)
    try:
        owed = conn.execute("SELECT id FROM smd_owed WHERE request_ref = ?", (ref,)).fetchone()[0]
        with conn:
            conn.execute("UPDATE smd_owed SET conversation_id = 'CONV-1' WHERE id = ?", (owed,))
        return owed
    finally:
        conn.close()


def test_a_second_email_after_a_hand_over_is_shown_the_first_ones_delivery(tmp_path, monkeypatch) -> None:
    """pE: email 1's hand-over filed Brief.docx; email 2's row, read by the real seat, carries it with its sha, and
    the second reader of email 2's work is shown it as delivered before. FALSIFIER: read only the lanes' delivered
    jobs and row 2 is empty, so a whole second brief goes out with no BEFORE in front of the reader."""
    monkeypatch.setattr(handover, "switched_on", lambda: frozenset({"change_to_filed"}))
    db = str(tmp_path / "audit.db")
    data = t._variant("Spruce Hill")
    first = _open(db, "<CA1@mail.firm.example>")
    handover_return.read_row(db, first)
    filed = [{"file_id": "fi-A", "name": "Brief.docx", "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}]
    assert handover_return.deliver(db, None, first, "new_document", filed, [])["delivered"] is True
    row = handover_return.read_row(db, _open(db, "<CA2@mail.firm.example>"))
    assert [(f["file_id"], f["sha256"]) for f in row["delivered"]] == [("fi-A", filed[0]["sha256"])]
    seat = t.FakeSeat(files={"fi-A": ("Brief.docx", data)}, before=row["delivered"], document_class="legal_memo",
                      email="Please add the damages section to the brief.")  # fmt: skip
    result = t._manifest({"need": "add the damages section to the brief", "is": "new", "path": "Brief.docx",
                          "library_class": "legal_memo"}, files={"Brief.docx": t._variant("Totally Rewritten")})  # fmt: skip
    t.READ_BRIEFS.clear()
    t._sitting(tmp_path / "ws", seat, result)
    assert '"document": "Brief.docx", "delivered_before_this_request": true' in t.READ_BRIEFS[-1]


def test_a_quoted_earlier_ask_read_by_the_real_seat_is_never_done_again(tmp_path, monkeypatch) -> None:
    """pG: the real seat reads email 2 from a mailbox that answers as Graph does (the body with email 1 quoted, the
    uniqueBody with email 2's own words); a need quoting email 1 is refused on what the seat returned."""
    from workspace_broker.tests import test_handover_mail as m
    from workspace_broker.tests.test_reply_binding import GRAPH_ID

    monkeypatch.setattr(handover, "switched_on", lambda: frozenset({"could_not_reply", "change_to_filed"}))
    later = (datetime.now(timezone.utc) + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    box = m._thread_box(later)
    own = "Also please draft the notice of motion."
    box.message["body"] = {
        "contentType": "text",
        "content": f"{own}\n\nOn Mon, an attorney wrote:\n> Please draft the brief.",
    }
    box.message["uniqueBody"] = {"contentType": "text", "content": own}
    broker = m._broker(tmp_path, box)
    owed = m._open(str(broker.audit_db_path), GRAPH_ID)
    broker.handle({"action": "handover_row", "owed_id": owed}, **m.ROOT)
    req = broker.handle({"action": "handover_mail", "owed_id": owed}, **m.ROOT)["request"]
    assert req["own_text"] == own and "Please draft the brief" in req["text"]
    seat = t.FakeSeat(files={}, document_class="legal_memo", email=req["text"], own=req["own_text"])
    result = t._manifest(
        {"need": "draft the notice of motion", "is": "new", "path": "Notice.docx", "library_class": "legal_memo"},
        {"need": "Please draft the brief", "is": "new", "path": "Brief.docx", "library_class": "legal_memo"},
        files={"Notice.docx": t._variant("Oak Lane"), "Brief.docx": t._variant("Willow Bend")},
    )
    assert t._sitting(tmp_path / "ws", seat, result) == "could_not:manifest_refused"
    assert seat.filed == []
