"""Papers from a matter's file on the one reply to a handed request, broker side (``handover_settle``,
``reply_binding``, ``msgraph_reply_files``): held to the send's own rules before the row closes, carried from the
row and never the caller, to the person who asked alone, once. Every value is invented."""

from __future__ import annotations

import base64
import hashlib
import json
import sqlite3
import urllib.error
from pathlib import Path

import pytest

from workspace_broker import bound_replies, handover, handover_return, msgraph_upload, smd_owed
from workspace_broker import attachment_intake as ai
from workspace_broker.reply_binding import BindingRefused
from workspace_broker.tests.test_msgraph_reply_files import PDF, _put_whole, _Upload
from workspace_broker.tests.test_reply_binding import (
    ADMIN,
    GRAPH_ID,
    MSG,
    YAML,
    FakeMailbox,
    _broker,
    _call,
    _job,
    _Response,
    _send,
)

FILES_YAML = YAML + "matter_file_delivery:\n  recipients:\n    - '@firm.example'\n"
BIG = b"%PDF-1.4\n1 0 obj << /Length 9 >>\nstream\n" + b"\x00\xff" * (1700 * 1024) + b"\nendstream\nendobj\n%%EOF"
WORDS = "The visit records you asked for are attached."
ROOT = {"peer_pid": 1, "peer_uid": 0}


class DraftBox(FakeMailbox):
    """The fake mailbox, with drafts: createReply, PATCH, attachments (inline and upload session), read-back, send."""

    def __init__(self, **over) -> None:
        copied = ("paralegal@firm.example", "outside@else.example")  # one the seat may send files to, one not
        super().__init__(ccRecipients=[{"emailAddress": {"address": a}} for a in copied], **over)
        self.draft: dict = {}
        self.papers: list[dict] = []
        self.up = bytearray()
        self.tamper = False
        self.send_status: int | None = None
        self.went: list[dict] = []
        self.deleted = 0

    def __call__(self, request, timeout=None):
        url, method = request.full_url, request.method
        if "/createReply" in url:
            sent = json.loads(request.data)
            words = (sent.get("message", {}).get("body") or {}).get("content") or sent.get("comment", "")
            self.papers, self.up = [], bytearray()
            self.draft = {"id": "DRAFT1", "toRecipients": [self.message["from"]], "body": {"content": words}}
        elif url.startswith("https://outlook.office.com/up/"):
            self.up.extend(request.data)
            if len(self.up) < len(BIG):
                return _Upload(200, {})
            self._hold("big", bytes(self.up))
            return _Upload(
                201, {"Location": f"https://graph.microsoft.com/v1.0/x/Attachments('{self.papers[-1]['id']}')"}
            )
        elif "/messages/DRAFT1" not in url:
            return super().__call__(request, timeout)
        self.calls.append((method, url))
        return self._drafted(method, url, request)

    def _hold(self, name: str, raw: bytes) -> None:
        raw += b"x" if self.tamper else b""
        self.papers.append({"id": f"A{len(self.papers)}", "name": name, "contentType": "application/pdf", "raw": raw})

    def _drafted(self, method, url, request):
        if method == "PATCH":
            self.draft.update(json.loads(request.data))
        elif method == "POST" and url.endswith("/createUploadSession"):
            self.big_name = json.loads(request.data)["AttachmentItem"]["name"]
            return _Upload(201, {}, json.dumps({"uploadUrl": "https://outlook.office.com/up/1"}).encode())
        elif method == "POST" and url.endswith("/attachments"):
            body = json.loads(request.data)
            self._hold(body["name"], base64.b64decode(body["contentBytes"]))
        elif method == "GET" and url.endswith("/$value"):
            raw = next(p["raw"] for p in self.papers if f"/attachments/{p['id']}/" in url)
            out = _Response("")
            out.read = lambda: raw  # type: ignore[method-assign]
            return out
        elif method == "GET" and "/attachments" in url:
            rows = [{**p, "raw": None, "name": self.big_name if p["name"] == "big" else p["name"]} for p in self.papers]
            return _Response(json.dumps({"value": rows}))
        elif method == "DELETE":
            self.deleted += 1
        elif method == "POST" and url.endswith("/send"):
            if self.send_status:
                raise urllib.error.HTTPError(url, self.send_status, "x", {}, None)  # type: ignore[arg-type]
            self.went.append(self.draft | {"papers": list(self.papers)})
        return _Response(json.dumps(self.draft))


@pytest.fixture
def spool(tmp_path: Path, monkeypatch) -> Path:
    base = tmp_path / "spool"
    monkeypatch.setenv("SMD_BROKER_ATTACHMENT_SPOOL", str(base))
    monkeypatch.setattr(msgraph_upload, "CHUNK_BYTES", 1024 * 1024)
    monkeypatch.setattr(handover, "switched_on", lambda: frozenset({"could_not_reply"}))
    return base


def _papers(spool: Path, *datas: bytes) -> list[dict]:
    out = []
    for n, data in enumerate(datas):
        put = _put_whole(spool, data, chunk=1024 * 1024)
        out.append({"file_id": f"F-{n}", "name": f"Visit {n}.pdf", "pages": "", "size": len(data), **put})
    return out


def _seat(tmp_path: Path, box: FakeMailbox, yaml_text: str = FILES_YAML):
    broker = _broker(tmp_path, box, yaml_text)
    path = str(broker.audit_db_path)
    assert smd_owed.owe_not_fulfilled(path, lambda r: "row", GRAPH_ID, "looking_into") is True
    conn = sqlite3.connect(path)
    owed = conn.execute("SELECT id FROM smd_owed").fetchone()[0]
    conn.close()
    return broker, owed


def _deliver(broker, owed: str, attach, **over) -> dict:
    ask = {"action": "handover_deliver", "owed_id": owed, "form": "answer", "files": [], "answer": [], "message": WORDS}
    return broker.handle({**ask, "attach": attach, **over}, **ROOT)


def _reply(broker, owed: str) -> dict:
    return broker.handle({"action": "job_note_send", "kind": "handover_job", "job_id": owed}, **ROOT)


def _open(broker) -> int:
    return len(smd_owed.open_items(str(broker.audit_db_path))["owed"])


def _claimed(broker, owed: str) -> bool:
    return bound_replies.claimed(str(broker.audit_db_path), f"handover_job:{owed}:1:delivered")


def test_the_papers_go_once_on_one_reply_to_the_person_who_asked_alone(tmp_path, spool) -> None:
    """One paper under 3 MiB and one over (the upload session). FALSIFIER: claim at the first POST of any kind and the
    claim is spent on the draft; drop ``asker_only`` and a person copied on the request is judged for a copy."""
    box = DraftBox()
    broker, owed = _seat(tmp_path, box)
    papers = _papers(spool, PDF, BIG)
    assert _deliver(broker, owed, papers) == {"ok": True, "delivered": True}
    assert _reply(broker, owed)["outcome"] == "sent"
    (went,) = box.went
    assert [r["emailAddress"]["address"] for r in went["toRecipients"]] == [ADMIN] and went["ccRecipients"] == []
    assert [hashlib.sha256(p["raw"]).hexdigest() for p in went["papers"]] == [p["sha256"] for p in papers]
    assert WORDS in went["body"]["content"] and "Attached: Visit 0.pdf, Visit 1.pdf" in went["body"]["content"]
    assert _reply(broker, owed)["outcome"] == "already_sent" and len(box.went) == 1 and box.replies() == []
    assert _claimed(broker, owed)
    assert list(spool.glob("*.bin")) == []  # nothing left to fill the broker's spool
    conn = sqlite3.connect(str(broker.audit_db_path))
    types = [
        r[0]
        for r in conn.execute("SELECT action_type FROM audit_log WHERE metadata LIKE ?", (f"%{papers[1]['sha256']}%",))
    ]
    conn.close()
    assert types == ["CONFIRM_SEND_INTENT", "CONFIRM_SEND_DISPATCHED"]


@pytest.mark.parametrize("data", [PDF, BIG], ids=["inline", "upload session"])
def test_a_draft_that_does_not_read_back_leaves_the_claim_unspent_and_is_smds(tmp_path, spool, data) -> None:
    box = DraftBox()
    box.tamper = True
    broker, owed = _seat(tmp_path, box)
    _deliver(broker, owed, _papers(spool, data))
    assert _reply(broker, owed)["outcome"] == "refused"  # never "failed", which is asked for again without end
    assert box.went == [] and box.replies() == [] and box.deleted == 1
    assert not _claimed(broker, owed)


def test_a_refused_send_is_smds_and_a_blip_before_it_is_asked_for_again(tmp_path, spool) -> None:
    box = DraftBox(id=GRAPH_ID)
    broker, owed = _seat(tmp_path, box)
    _deliver(broker, owed, _papers(spool, PDF))
    box.fail_reply_source_get = True
    assert _reply(broker, owed)["outcome"] == "failed" and not _claimed(broker, owed)
    box.fail_reply_source_get, box.send_status = False, 413
    assert _reply(broker, owed)["outcome"] == "refused" and box.deleted == 1 and box.went == []


def test_a_draft_whose_reply_was_taken_meanwhile_is_deleted_not_left_in_the_mailbox(tmp_path, spool) -> None:
    """The claim refuses at the send itself: nothing went, so the finished draft holding the papers goes too."""

    class Taken(DraftBox):
        def _drafted(self, method, url, request):
            if method == "PATCH":
                key = f"handover_job:{owed}:1:delivered"
                assert bound_replies.claim(str(broker.audit_db_path), key, GRAPH_ID, "", "")
            return super()._drafted(method, url, request)

    box = Taken()
    broker, owed = _seat(tmp_path, box)
    _deliver(broker, owed, _papers(spool, PDF))
    assert _reply(broker, owed)["outcome"] == "already_sent" and box.went == [] and box.deleted == 1


def test_a_paper_gone_from_the_spool_never_sends_the_words_alone(tmp_path, spool) -> None:
    box = DraftBox()
    broker, owed = _seat(tmp_path, box)
    papers = _papers(spool, PDF)
    _deliver(broker, owed, papers)
    ai.discard(spool, papers[0]["handle"])
    assert _reply(broker, owed)["outcome"] == "refused"
    assert box.went == [] and box.replies() == [] and not _claimed(broker, owed)


@pytest.mark.parametrize(
    ("spoil", "error"),
    [
        (lambda p, _b: p[0].update(sha256="0" * 64), "attach_refused"),
        (lambda p, _b: p[0].update(name="../x.exe"), "attach_refused"),
        (lambda p, _b: p[0].update(handle=""), "bad_attach"),
        (lambda _p, b: b.message.update({"from": {"emailAddress": {"address": "x@else.example"}}}), None),
        (lambda _p, b: setattr(b, "inbox_status", 503), "mailbox_unread"),
    ],
    ids=["other bytes", "bad name", "no handle", "outsider", "mailbox down"],
)
def test_a_refused_set_leaves_the_row_open_sends_nothing_and_empties_the_spool(tmp_path, spool, spoil, error) -> None:
    """FALSIFIER: vet after the INSERT and the row closes with no reply; drop the discard and the spool fills."""
    box = DraftBox()
    broker, owed = _seat(tmp_path, box)
    papers = _papers(spool, PDF)
    kept = papers[0]["handle"]
    spoil(papers, box)
    got = _deliver(broker, owed, papers)
    assert got["ok"] is False and got["error"] == (error or "asker_may_not_receive")
    assert _open(broker) == 1 and _reply(broker, owed)["outcome"] != "sent" and box.went == [] == box.replies()
    assert (spool / f"{kept}.bin").exists() is (error == "bad_attach")  # that one named no handle to drop


def test_a_set_with_a_paper_never_wholly_spooled_is_refused_and_drops_the_rest(tmp_path, spool) -> None:
    """What the seat names when a later paper is not taken (``handover_attach.prepare``): the first is whole, the
    second is a piece with no sha256, the third was never begun."""
    broker, owed = _seat(tmp_path, DraftBox())
    whole, piece, never = _papers(spool, PDF, PDF, PDF)
    ai.discard(spool, piece["handle"])
    ai.discard(spool, never["handle"])
    begun = ai.put(spool, {"offset": 0, "chunk_b64": base64.b64encode(PDF[:20]).decode(), "final": False})
    piece = {**{k: v for k, v in piece.items() if k != "sha256"}, "handle": begun["handle"]}
    never = {k: v for k, v in never.items() if k not in ("handle", "sha256")}
    assert len(list(spool.glob("*.bin"))) == 1 and len(list(spool.glob("*.part"))) == 1
    assert _deliver(broker, owed, [whole, piece, never])["error"] == "bad_attach"
    assert list(spool.iterdir()) == [] and _open(broker) == 1


def test_the_row_says_whether_the_person_who_asked_may_be_sent_papers(tmp_path, spool) -> None:
    box = DraftBox()
    broker, owed = _seat(tmp_path, box)
    ask = {"action": "handover_row", "owed_id": owed}
    assert "attach" in broker.handle(ask, **ROOT)["supports"]
    box.inbox_status = 503  # could not look is never "may not"
    assert "attach" in broker.handle(ask, **ROOT)["supports"]
    box.inbox_status = None
    Path(broker.customer_path).write_text(YAML)  # this seat sends nobody papers
    supports = broker.handle(ask, **ROOT)["supports"]
    assert "attach" not in supports and "message" in supports
    assert _deliver(broker, owed, _papers(spool, PDF))["error"] == "attach_refused"


def test_the_caller_never_adds_papers_and_words_alone_go_as_before(tmp_path, spool) -> None:
    """A words-only reply is one POST. FALSIFIER: read attachments from the payload and any caller sends a file."""
    box = DraftBox()
    broker, owed = _seat(tmp_path, box)
    assert _deliver(broker, owed, None)["delivered"] is True
    paper = _papers(spool, PDF)[0]
    files = [{"name": "X.pdf", "content_type": "application/pdf", "handle": paper["handle"], "sha256": paper["sha256"]}]
    from workspace_broker import reply_text

    words = reply_text.texts_for(broker, "handover_job", owed)[0]
    assert "Attached:" not in words
    binding = {"kind": "handover_job", "job_id": owed}
    _call(broker, "msgraph_reply_bound", binding, payload={"comment": words, "attachments": files})
    assert len(box.replies()) == 1 and box.went == [] and "attachments" not in json.dumps(box.bodies)
    assert _claimed(broker, owed)


def test_the_unstamped_retry_of_a_words_only_reply_takes_the_claim_once(tmp_path) -> None:
    class Once400(FakeMailbox):
        def __call__(self, request, timeout=None):
            if request.method == "POST" and request.full_url.endswith("/reply") and not self.replies():
                self.calls.append((request.method, request.full_url))
                raise urllib.error.HTTPError(request.full_url, 400, "x", {}, None)  # type: ignore[arg-type]
            return super().__call__(request, timeout)

    box = Once400()
    broker = _broker(tmp_path, box)
    binding = {"kind": "demand_job", "job_id": _job(tmp_path, ["running", "delivered"])}
    _send(broker, binding)
    assert len(box.replies()) == 2 and len(box.bodies) == 1
    with pytest.raises(BindingRefused):
        _send(broker, binding)
    assert len(box.replies()) == 2


def test_a_plain_bound_message_is_still_claimed_at_its_post(tmp_path) -> None:
    box = FakeMailbox()
    broker = _broker(tmp_path, box)
    _send(broker, MSG)
    with pytest.raises(BindingRefused):
        _send(broker, MSG)
    assert len(box.replies()) == 1


def test_an_older_seats_delivery_table_gains_the_papers_column(tmp_path, spool) -> None:
    box = DraftBox()
    broker, owed = _seat(tmp_path, box)
    conn = sqlite3.connect(str(broker.audit_db_path))
    conn.execute(
        "CREATE TABLE handover_deliveries (owed_id TEXT PRIMARY KEY, delivered_at TEXT NOT NULL, form TEXT NOT NULL,"
        " files_json TEXT NOT NULL, text TEXT NOT NULL, reply_sent_at TEXT, reply_key TEXT)"
    )
    conn.commit()
    conn.close()
    assert _deliver(broker, owed, _papers(spool, PDF))["delivered"] is True
    assert _reply(broker, owed)["outcome"] == "sent" and len(box.went) == 1


#: The delivery's reply as the code before papers read it (its ``HandoverLedger.read``): these columns and no others.
OLD_READ = (
    "SELECT form, text, files_json, delivered_at, reply_sent_at, reply_key FROM handover_deliveries WHERE owed_id = ?"
)


def test_a_seat_gone_back_to_code_without_papers_has_no_words_to_send(tmp_path, spool, monkeypatch) -> None:
    """FALSIFIER: keep the reply in ``text`` and the older code sends it, papers named, with none attached."""
    box = DraftBox()
    broker, owed = _seat(tmp_path, box)
    assert _deliver(broker, owed, _papers(spool, PDF))["delivered"] is True
    conn = sqlite3.connect(str(broker.audit_db_path))
    conn.row_factory = sqlite3.Row
    old = dict(conn.execute(OLD_READ, (owed,)).fetchone())
    conn.close()
    assert old["text"] == ""
    now = handover_return.HandoverLedger.read
    with monkeypatch.context() as back:
        back.setattr(
            handover_return.HandoverLedger,
            "read",
            lambda self, oid: {k: v for k, v in {**now(self, oid), **old}.items() if k != "attach"},
        )
        assert _reply(broker, owed)["outcome"] == "refused"
    assert box.went == [] and box.replies() == [] and not _claimed(broker, owed)
    assert _reply(broker, owed)["outcome"] == "sent" and len(box.went) == 1  # the seat brought forward again


def test_a_reply_of_words_alone_is_kept_where_the_older_code_reads_it(tmp_path, spool) -> None:
    broker, owed = _seat(tmp_path, DraftBox())
    assert _deliver(broker, owed, None)["delivered"] is True
    conn = sqlite3.connect(str(broker.audit_db_path))
    assert conn.execute("SELECT text, attach_json FROM handover_deliveries").fetchall() == [(WORDS, "[]")]
    conn.close()
