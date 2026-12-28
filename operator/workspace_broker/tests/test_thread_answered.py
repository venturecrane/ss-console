"""``thread_answered`` (thread_recent.py): the text of the one message of ours that a received email answers."""

from __future__ import annotations

import json
import sys
import urllib.error
import urllib.parse
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_reply_binding as rb
from workspace_broker import thread_recent

OTHER = "paralegal@firm.example"
BEFORE = "2020-01-01T0{}:00:00Z"


class SentMailbox(rb.FakeMailbox):
    """Sent Items as Graph answers it: by message id, or by conversation up to a time, newest first."""

    status: int | None = None

    def __call__(self, request, timeout=None):
        url = request.full_url
        asked = urllib.parse.unquote(url)
        if "/mailFolders/sentitems/messages" not in url:
            return super().__call__(request, timeout)
        self.calls.append((request.method, url))
        if self.status:
            raise urllib.error.HTTPError(url, self.status, "x", {}, None)  # type: ignore[arg-type]
        if "internetMessageId eq '" in asked:
            wanted = asked.split("internetMessageId eq '", 1)[1].split("'", 1)[0]
            hits = [m for m in self.sent if m["internetMessageId"] == wanted]
        else:
            before = asked.split("sentDateTime le ", 1)[1].split(" ", 1)[0]
            conversation = asked.split("conversationId eq '", 1)[1].split("'", 1)[0]
            hits = [m for m in self.sent if m["sentDateTime"] <= before and m["conversationId"] == conversation]
            hits.sort(key=lambda m: m["sentDateTime"], reverse=True)
        return rb._Response(json.dumps({"value": hits}))


def _sent(name: str, hour: int, text: str, *, to: str = rb.ADMIN, conversation: str = "CONV-1", **over) -> dict:
    return {
        "id": name,
        "internetMessageId": f"<{name}@mail.example>",
        "sentDateTime": BEFORE.format(hour),
        "conversationId": conversation,
        "toRecipients": [{"emailAddress": {"address": to}}],
        "ccRecipients": [],
        "uniqueBody": {"contentType": "html", "content": text},
        "body": {"contentType": "html", "content": f"{text}<p>On Monday Dana wrote:</p><p>older words</p>"},
        **over,
    }


def _seat(tmp_path: Path, *sent: dict, answers: str = ""):
    headers = [{"name": "In-Reply-To", "value": f"<{answers}@mail.example>"}] if answers else []
    box = SentMailbox(internetMessageHeaders=headers, receivedDateTime=BEFORE.format(5))
    box.sent = list(sent)
    return rb._broker(tmp_path, box), box


def _ask(broker, pid: int = rb.GATEWAY_PID, **over) -> dict:
    request = {"action": "thread_answered", "graph_message_id": rb.GRAPH_ID, **over}
    return broker.handle(request, peer_pid=pid, peer_uid=rb.AGENT_UID)


OLD_TEXT = "1. Close the task\n2. Keep the hearing"
OLD = _sent("old", 1, "<p>1. Close the task</p><p>2. Keep the hearing</p>")
NEW = _sent("new", 3, "<p>The list you asked for is filed.</p>")
LATER = _sent("later", 6, "<p>Sent after they wrote.</p>")


def test_the_older_message_the_reply_names_is_the_one(tmp_path: Path) -> None:
    broker, _ = _seat(tmp_path, OLD, NEW, LATER, answers="old")
    assert _ask(broker) == {"ok": True, "accepted": True, "text": OLD_TEXT, "dispatch_ref": ""}


@pytest.mark.parametrize(
    ("answers", "outcome", "ref"), [("old", "sent", "a" * 32), ("old", "failed", ""), ("", "sent", "")]
)
def test_the_send_is_named_only_when_the_reply_names_its_message(tmp_path: Path, answers, outcome, ref) -> None:
    """With no In-Reply-To the newest message is a guess, and a guess names no send."""
    broker, _ = _seat(tmp_path, OLD, answers=answers)
    meta = {"dispatch_ref": "a" * 32, "vendor_message_id": OLD["internetMessageId"], "outcome": outcome}
    row = {"action_type": "CONFIRM_SEND_DISPATCHED", "actor": "operator", "metadata": json.dumps(meta)}
    broker.ledger.append(row)
    answer = _ask(broker)
    assert (answer["text"], answer["dispatch_ref"]) == (OLD_TEXT, ref)


def test_a_message_we_sent_in_another_conversation_is_found_by_name(tmp_path: Path) -> None:
    elsewhere = _sent("else", 1, "<p>From another thread</p>", conversation="CONV-2")
    broker, _ = _seat(tmp_path, elsewhere, NEW, answers="else")
    assert _ask(broker)["text"] == "From another thread"


@pytest.mark.parametrize("answers", ["somebody-elses", ""])
def test_otherwise_it_is_the_newest_we_sent_before_the_reply(tmp_path: Path, answers: str) -> None:
    broker, _ = _seat(tmp_path, OLD, NEW, LATER, answers=answers)
    assert _ask(broker)["text"] == "The list you asked for is filed."


@pytest.mark.parametrize("answers", ["fwd", ""])
def test_a_message_that_did_not_go_to_them_is_never_shown(tmp_path: Path, answers: str) -> None:
    broker, _ = _seat(tmp_path, OLD, _sent("fwd", 4, "<p>For Pat only</p>", to=OTHER), answers=answers)
    assert _ask(broker)["text"] == "1. Close the task\n2. Keep the hearing"


def test_nothing_sent_is_no_text(tmp_path: Path) -> None:
    broker, _ = _seat(tmp_path)
    assert _ask(broker) == {"ok": True, "accepted": True, "text": "", "dispatch_ref": ""}


def test_a_body_with_no_unique_part_is_cut_at_its_quote_and_a_long_one_at_its_end(tmp_path: Path) -> None:
    broker, _ = _seat(tmp_path, {**NEW, "uniqueBody": None})
    assert _ask(broker)["text"] == "The list you asked for is filed."
    long = "a" + "b" * thread_recent.ANSWERED_CHARS
    broker, _ = _seat(tmp_path, _sent("long", 3, long))
    assert _ask(broker)["text"] == long[:-1]


def test_a_failed_read_is_an_error_never_no_message(tmp_path: Path) -> None:
    broker, box = _seat(tmp_path, OLD, answers="old")
    box.status = 503
    with pytest.raises(Exception, match="503|HTTP"):
        _ask(broker)


def test_only_the_gateway_reads_it_and_only_for_a_received_email(tmp_path: Path) -> None:
    broker, box = _seat(tmp_path, OLD)
    with pytest.raises(PermissionError):
        _ask(broker, pid=999)
    assert _ask(broker, graph_message_id="short")["accepted"] is False
    box.message["parentFolderId"] = "ELSEWHERE"
    assert _ask(broker)["accepted"] is False
