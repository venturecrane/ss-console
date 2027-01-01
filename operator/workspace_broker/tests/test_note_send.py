"""``note_send`` (note_send.py): the broker records an SMD note and sends it in
its recorded words, once, with no model. One test per ending the design names
and per critique fix the verb carries (1 recipients, 3 one lock and
already_sent only from sent, 4 preview again unless answered, 6 origin, 7 the
hand-filing gate refuses on a failed read, 8 template placeholders).
"""

from __future__ import annotations

import json
import sqlite3
import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_note_verbs as nv
import test_reply_binding as rb
from workspace_broker import bound_replies, delivered_matter, note_send, reply_binding
from workspace_broker.msgraph_ops import MsGraphTransportError

ORIGIN = "workrunner:01SEATJOB:wait-2:ask_scope"


def _req(text: str = nv.TEXT, **extra) -> dict:
    return {"graph_message_id": rb.GRAPH_ID, "text": text, "approved_by": "scott@smd.services", **extra}


def _digest(broker, text: str = nv.TEXT, **extra) -> str:
    out = nv._call(broker, "note_preview", **_req(text, **extra), send=True)
    assert out["accepted"] is True, out
    return out["digest"]


def _send(broker, text: str = nv.TEXT, confirm: str | None = None, **extra) -> dict:
    if confirm is None:
        confirm = _digest(broker, text, **{k: v for k, v in extra.items() if k not in ("origin", "recorded_by")})
    return nv._call(broker, "note_send", **_req(text, **extra), confirm=confirm)


def _located(broker) -> None:
    """Sent Items finds the message by its audit header."""
    broker.msgraph._locate_sent = lambda _graph_auth, conversation_id=None: {"lookup": "ok", "id": "S"}


def _posts(box) -> list[str]:
    return [u for m, u in box.calls if m == "POST" and (u.endswith("/reply") or u.endswith("/sendMail"))]


# -- the endings ---------------------------------------------------------------------


def test_a_reply_note_is_recorded_and_sent_once_in_her_thread_as_its_words(tmp_path: Path) -> None:
    broker, box = nv._seat(tmp_path)
    _located(broker)
    out = _send(broker, origin=ORIGIN)
    assert out["outcome"] == "sent" and out["located"] is True and len(out["task_id"]) == 26
    assert box.replies() and len(_posts(box)) == 1
    [row] = nv._notes(broker)
    assert (row["origin"], row["preview_digest"]) == (ORIGIN, _digest(broker))
    words = delivered_matter.stored(row)
    sent = box.bodies[-1]["message"]
    assert sent["body"] == {"contentType": "HTML", "content": note_send.plain_html(words)}
    assert [r["emailAddress"]["address"] for r in sent["ccRecipients"]] == [nv.OFFICE]
    [recorded] = rb._rows(broker, "NOTE_TASK_RECORDED")
    assert recorded["via"] == "note_send" and nv.TEXT not in json.dumps(recorded)


def test_sent_but_not_found_in_sent_items_is_sent_and_smd_is_paged(tmp_path: Path) -> None:
    broker, box = nv._seat(tmp_path)
    out = _send(broker)
    assert out["outcome"] == "sent" and out["located"] is False and len(_posts(box)) == 1
    [alert] = rb._rows(broker, "DELIVERY_PROOF_FAILED")
    assert alert["code"] == "reply_not_in_sent_items" and alert["task_id"] == out["task_id"]


def test_a_repeat_after_a_lost_answer_is_already_sent_and_sends_nothing(tmp_path: Path) -> None:
    broker, box = nv._seat(tmp_path)
    first = _send(broker)
    again = _send(broker)
    assert (again["outcome"], again["task_id"]) == ("already_sent", first["task_id"])
    assert len(_posts(box)) == 1 and len(nv._notes(broker)) == 1


def test_an_answered_note_reads_its_outcome_without_reading_the_mailbox(tmp_path: Path) -> None:
    """Fix 4: preview is skipped only when the key already has an outcome.
    FALSIFIER: run the preview first and the vanished email refuses it."""
    broker, box = nv._seat(tmp_path)
    first = _send(broker)
    box.present = False
    again = _send(broker, confirm=_digest_of_row(broker))
    assert (again["outcome"], again["task_id"]) == ("already_sent", first["task_id"])


def _digest_of_row(broker) -> str:
    return nv._notes(broker)[0]["preview_digest"]


def test_a_transport_failure_at_the_post_is_unknown_and_never_resent(tmp_path: Path) -> None:
    broker, box = nv._seat(tmp_path)
    box.post_status = 503
    out = _send(broker)
    assert out["outcome"] == "unknown" and out["task_id"]
    box.post_status = None
    again = _send(broker)
    assert again["outcome"] == "unknown" and len(_posts(box)) == 1


def test_a_claim_never_settled_is_unknown_never_sent_and_never_already_sent(tmp_path: Path) -> None:
    """Fix 3: already_sent comes only from outcome ``sent``. A claim the broker
    took and never settled (it stopped mid-POST) may have gone."""
    broker, box = nv._seat(tmp_path)
    digest = _digest(broker)
    _block_send(broker, "refused")
    recorded = _send(broker, confirm=digest)
    row = nv._notes(broker)[0]
    bound_replies.claim(broker.audit_db_path, reply_binding.reply_key("note_task", row["id"], row), rb.GRAPH_ID, "", "")
    out = _send(broker, confirm=digest)
    assert out["outcome"] == "unknown" and out["task_id"] == recorded["task_id"] and _posts(box) == []


def _block_send(broker, how: str) -> None:
    """The next bound send refuses (as a thread answered since) or fails to read the mailbox, once."""
    real = reply_binding.verify
    state = {"left": 1}

    def verify(b, raw, **kw):
        if state["left"]:
            state["left"] -= 1
            if how == "refused":
                raise reply_binding.BindingRefused("that thread was answered after the note was recorded")
            raise MsGraphTransportError("the mailbox did not answer")
        return real(b, raw, **kw)

    reply_binding.verify = verify  # type: ignore[assignment]
    _RESTORE.append(real)


_RESTORE: list = []


@pytest.fixture(autouse=True)
def _restore_verify():
    yield
    while _RESTORE:
        reply_binding.verify = _RESTORE.pop()  # type: ignore[assignment]


def test_refused_at_send_keeps_the_row_and_a_later_call_sends_it(tmp_path: Path) -> None:
    broker, box = nv._seat(tmp_path)
    _block_send(broker, "refused")
    out = _send(broker)
    assert out["outcome"] == "refused" and out["task_id"] and _posts(box) == []
    assert len(nv._notes(broker)) == 1
    again = _send(broker)
    assert (again["outcome"], again["task_id"]) == ("sent", out["task_id"]) and len(_posts(box)) == 1


def test_a_failure_before_the_post_sends_nothing_and_is_safe_to_call_again(tmp_path: Path) -> None:
    broker, box = nv._seat(tmp_path)
    _block_send(broker, "transport")
    out = _send(broker)
    assert out["outcome"] == "failed" and out["task_id"] and _posts(box) == []
    assert _send(broker)["outcome"] == "sent" and len(_posts(box)) == 1


def test_a_post_graph_refused_with_nothing_sent_is_released_and_sendable_again(tmp_path: Path) -> None:
    broker, box = nv._seat(tmp_path)
    box.post_status = 400
    out = _send(broker)
    assert out["outcome"] == "failed" and out["task_id"]
    box.post_status = None
    assert _send(broker)["outcome"] == "sent"


def test_refused_at_preview_records_nothing(tmp_path: Path) -> None:
    broker, box = nv._seat(tmp_path)
    out = nv._call(broker, "note_send", **_req("x" * 2001), confirm="0" * 64)
    assert (out["outcome"], out["task_id"], out["code"]) == ("refused", "", "preview")
    assert nv._notes(broker) == [] and _posts(box) == []


def test_a_confirm_that_is_not_the_fresh_preview_records_nothing(tmp_path: Path) -> None:
    broker, box = nv._seat(tmp_path)
    out = _send(broker, confirm="0" * 64)
    assert (out["outcome"], out["code"]) == ("refused", "confirm_mismatch")
    assert nv._notes(broker) == [] and _posts(box) == []


def test_a_recorded_unsent_note_is_previewed_again_before_it_goes(tmp_path: Path) -> None:
    """Fix 4: a row with no outcome runs preview and confirm again. FALSIFIER:
    send a recorded row without them and the changed copy list goes out unread."""
    broker, box = nv._seat(tmp_path)
    old = _digest(broker)
    _block_send(broker, "refused")
    _send(broker, confirm=old)
    box.message["ccRecipients"] = [{"emailAddress": {"address": "partner@firm.example"}}]
    out = _send(broker, confirm=old)
    assert (out["outcome"], out["code"]) == ("refused", "confirm_mismatch") and _posts(box) == []


def test_a_new_message_note_goes_as_one_new_email_to_the_authored_admin(tmp_path: Path) -> None:
    broker, box = nv._new_seat(tmp_path)
    confirm = nv._call(broker, "note_preview", **nv._new_req(), send=True)["digest"]
    out = nv._call(broker, "note_send", **nv._new_req(), confirm=confirm)
    assert out["outcome"] == "sent" and box.replies() == []
    sent = box.bodies[-1]["message"]
    assert [r["emailAddress"]["address"] for r in sent["toRecipients"]] == [rb.ADMIN]
    assert sent["subject"] == "The demand format is live" and not sent.get("ccRecipients")
    assert nv._call(broker, "note_send", **nv._new_req(), confirm=confirm)["outcome"] == "already_sent"


def test_note_send_is_root_only(tmp_path: Path) -> None:
    broker, _ = nv._seat(tmp_path)
    with pytest.raises(PermissionError):
        nv._call(broker, "note_send", uid=rb.AGENT_UID, pid=rb.GATEWAY_PID, **_req(), confirm="x")


# -- fix 3: one lock per note row -----------------------------------------------------


def test_two_calls_at_once_send_once_and_the_second_reads_the_first_outcome(tmp_path: Path, monkeypatch) -> None:
    """FALSIFIER: without the row lock the second call arrives while the first
    one's POST is in flight, finds its claim and answers ``unknown``, not
    ``already_sent``."""
    broker, box = nv._seat(tmp_path)
    confirm = _digest(broker)
    real = nv._Box.__call__

    def slow_post(self, request, timeout=None):
        if request.method == "POST":
            time.sleep(0.6)
        return real(self, request, timeout)

    monkeypatch.setattr(nv._Box, "__call__", slow_post)
    outs: list[dict] = []
    threads = [threading.Thread(target=lambda: outs.append(_send(broker, confirm=confirm))) for _ in range(2)]
    threads[0].start()
    time.sleep(0.3)
    threads[1].start()
    for t in threads:
        t.join()
    assert sorted(o["outcome"] for o in outs) == ["already_sent", "sent"] and len(_posts(box)) == 1


# -- fix 6: origin --------------------------------------------------------------------


def test_an_unsent_row_recorded_for_another_wait_is_refused(tmp_path: Path) -> None:
    broker, box = nv._seat(tmp_path)
    _block_send(broker, "refused")
    _send(broker, origin=ORIGIN)
    out = _send(broker, origin="workrunner:01SEATJOB:wait-3:ask_scope")
    assert (out["outcome"], out["code"]) == ("refused", "origin_differs") and _posts(box) == []
    assert _send(broker)["outcome"] == "sent"  # no origin (a hand note): no wait to match


def test_a_sent_note_is_already_sent_whatever_the_origin(tmp_path: Path) -> None:
    broker, _ = nv._seat(tmp_path)
    _send(broker, origin=ORIGIN)
    out = _send(broker, origin="workrunner:01SEATJOB:wait-9:ask_scope")
    assert (out["outcome"], out["origin"]) == ("already_sent", ORIGIN)


def test_a_malformed_origin_is_refused(tmp_path: Path) -> None:
    broker, _ = nv._seat(tmp_path)
    out = _send(broker, origin="smd; DROP")
    assert (out["outcome"], out["code"]) == ("refused", "preview") and nv._notes(broker) == []


# -- fix 7: the hand-filing gate, in the broker, refusing on a failed read --------------

HAND_TASK = "01HANDJ0BAAAAAAAAAAAAAAAAA"


def _drafting_columns(broker) -> None:
    """The drafting task table's state, reason and created_at, which the test's bare table lacks."""
    conn = sqlite3.connect(broker.audit_db_path)
    try:
        for col in ("state TEXT", "reason TEXT", "created_at TEXT"):
            try:
                conn.execute(f"ALTER TABLE drafting_tasks ADD COLUMN {col}")
            except sqlite3.OperationalError:
                pass
        conn.commit()
    finally:
        conn.close()


def _stopped_task(broker, *, settled: bool = False, thread: str = "CONV-1") -> None:
    nv._place(broker, "drafting", HAND_TASK, f"AAMkREQ{HAND_TASK}=", thread)
    _drafting_columns(broker)
    conn = sqlite3.connect(broker.audit_db_path)
    try:
        conn.execute(
            "UPDATE drafting_tasks SET state='failed', reason='stopped_by_smd: by smd', created_at='2026-12-01' "
            "WHERE id=?",
            (HAND_TASK,),
        )
        conn.commit()
    finally:
        conn.close()
    if settled:
        broker.ledger.append(
            {
                "action_type": "HAND_FILING_NONE",
                "actor": "workspace-broker",
                "metadata": json.dumps({"work_kind": "drafting", "task_id": HAND_TASK}),
            }
        )


def test_a_note_in_a_stopped_tasks_thread_waits_for_its_hand_filing(tmp_path: Path) -> None:
    broker, box = nv._seat(tmp_path)
    _stopped_task(broker)
    out = _send(broker)
    assert (out["outcome"], out["code"], out["task_id"]) == ("refused", "hand_filing_unrecorded", "")
    assert HAND_TASK in out["why"] and nv._notes(broker) == [] and _posts(box) == []


def test_a_settled_stopped_task_or_another_thread_holds_nothing(tmp_path: Path) -> None:
    broker, _ = nv._seat(tmp_path)
    _stopped_task(broker, settled=True)
    assert _send(broker)["outcome"] == "sent"
    (tmp_path / "b").mkdir()
    other, _ = nv._seat(tmp_path / "b")
    _stopped_task(other, thread="CONV-OTHER")
    assert _send(other)["outcome"] == "sent"


def test_a_mailbox_that_cannot_place_the_stopped_task_refuses_never_passes(tmp_path: Path) -> None:
    """FALSIFIER: the command's copy answered "nothing waits" on a failed read."""
    broker, box = nv._seat(tmp_path)
    _stopped_task(broker)
    confirm = _digest(broker)
    box.requests_fail = True
    out = _send(broker, confirm=confirm)
    assert (out["outcome"], out["code"]) == ("refused", "hand_filing_unreadable") and nv._notes(broker) == []


#: Each request a reply could not be sent to, which says nothing about its thread.
_NOT_A_REPLY_TARGET = {
    "reply_to_elsewhere": {"replyTo": [{"emailAddress": {"address": rb.STRANGER}}]},
    "sent_by_this_mailbox": {"from": {"emailAddress": {"address": rb.MAILBOX}}},
    "outside_the_inbox": {"parentFolderId": "SENTITEMSFOLDER"},
}


def _odd_stopped_task(broker, box, thread: str, kind: str) -> None:
    """A stopped task in ``thread`` whose request email no reply could be bound to (``kind``)."""
    _stopped_task(broker, thread=thread)
    if kind == "disagreeing_copies":
        box.requests[-1]["internetMessageId"] = "<req-odd@firm.example>"
        box.requests.append({**box.requests[-1], "id": "AAMkCOPY=", "from": {"emailAddress": {"address": rb.ADMIN}}})
        conn = sqlite3.connect(broker.audit_db_path)
        try:
            conn.execute("UPDATE drafting_tasks SET request_ref='<req-odd@firm.example>' WHERE id=?", (HAND_TASK,))
            conn.commit()
        finally:
            conn.close()
    else:
        box.requests[-1].update(_NOT_A_REPLY_TARGET[kind])


@pytest.mark.parametrize("kind", [*_NOT_A_REPLY_TARGET, "disagreeing_copies"])
def test_a_stopped_task_in_another_thread_holds_nothing_however_odd_its_request(tmp_path: Path, kind: str) -> None:
    """FALSIFIER (review fix 2): read the stopped task's request as a reply target, and one task whose request
    has a replyTo elsewhere, was sent by this mailbox or has disagreeing Inbox copies refuses every reply
    note on the seat as hand_filing_unreadable until that unrelated task is settled."""
    broker, box = nv._seat(tmp_path)
    _odd_stopped_task(broker, box, "CONV-OTHER", kind)
    out = _send(broker)
    assert out["outcome"] == "sent", out
    assert len(_posts(box)) == 1


@pytest.mark.parametrize("kind", [*_NOT_A_REPLY_TARGET, "disagreeing_copies"])
def test_a_stopped_task_in_this_thread_holds_the_note_however_odd_its_request(tmp_path: Path, kind: str) -> None:
    """The thread is read without vetting, so an odd request in this thread still holds the note back."""
    broker, box = nv._seat(tmp_path)
    _odd_stopped_task(broker, box, "CONV-1", kind)
    out = _send(broker)
    assert (out["outcome"], out["code"]) == ("refused", "hand_filing_unrecorded") and _posts(box) == []


def test_a_stopped_task_whose_request_the_mailbox_does_not_hold_holds_nothing(tmp_path: Path) -> None:
    broker, box = nv._seat(tmp_path)
    _stopped_task(broker, thread="CONV-OTHER")
    box.requests.clear()  # Graph answers 404
    assert _send(broker)["outcome"] == "sent"


def test_an_unreadable_audit_log_refuses_the_gate(tmp_path: Path) -> None:
    from workspace_broker import note_hand_filing

    bad = tmp_path / "not-a-db"
    bad.write_bytes(b"not sqlite at all, " * 50)
    with pytest.raises(note_hand_filing.Unreadable):
        note_hand_filing.waiting(str(bad), "CONV-1", lambda _ref: frozenset({"CONV-1"}))


def test_the_preview_for_send_reports_the_wait_and_is_not_refused(tmp_path: Path) -> None:
    broker, box = nv._seat(tmp_path)
    _stopped_task(broker)
    out = nv._call(broker, "note_preview", **_req(), send=True)
    assert out["accepted"] is True and out["hand_filing"]["task_id"] == HAND_TASK
    box.requests_fail = True
    out = nv._call(broker, "note_preview", **_req(), send=True)
    assert out["accepted"] is True and "could not be checked" in out["hand_filing"]["unreadable"]


def test_the_old_preview_is_unchanged_by_the_send_preview(tmp_path: Path) -> None:
    broker, _ = nv._seat(tmp_path)
    _stopped_task(broker)
    out = nv._call(broker, "note_preview", **_req())
    assert out["accepted"] is True and "hand_filing" not in out and "task_id" not in out


def test_a_note_citing_documents_not_recorded_as_filed_here_records_nothing(tmp_path: Path) -> None:
    broker, box = nv._seat(tmp_path)
    out = _send(broker, text=nv.NOTE_FACTS, filed=nv.FILED)
    assert (out["outcome"], out["code"]) == ("refused", "filed_unrecorded") and nv._notes(broker) == []
    nv._prove(broker, nv.SHA_A)
    _drafting_columns(broker)  # a delivered task, never one SMD stopped: no hand filing waits
    again = _send(broker, text=nv.NOTE_FACTS, filed=nv.FILED)
    assert again["outcome"] == "sent" and len(_posts(box)) == 1, again


def test_the_dry_run_says_when_a_cited_document_would_be_refused(tmp_path: Path) -> None:
    """The dry run asks the live run's own question. FALSIFIER: leave it out and the dry run reads as success."""
    broker, box = nv._seat(tmp_path)

    def wait() -> str | None:
        out = nv._call(broker, "note_preview", **_req(nv.NOTE_FACTS, filed=nv.FILED), send=True)
        assert out["accepted"] is True, out
        return out["filed_wait"]

    refused = _send(broker, text=nv.NOTE_FACTS, filed=nv.FILED)["why"]
    assert wait() == refused and "--corrected" in refused and refused.endswith("Nothing was recorded")
    nv._prove(broker, nv.SHA_A)
    assert wait() is None
    box.requests_fail = True
    assert "mailbox could not say" in (wait() or "")


# -- fix 8 and the HTML body -------------------------------------------------------------


@pytest.mark.parametrize("slot", ["<name>", "<file name>"])
def test_a_note_still_holding_a_template_placeholder_is_refused(tmp_path: Path, slot: str) -> None:
    broker, _ = nv._seat(tmp_path)
    out = nv._call(broker, "note_preview", **_req(f"Hi {slot},\n\nThe rep letter for matter 900417 is filed.\n"))
    assert out["accepted"] is False and slot in out["reason"]


def test_the_html_body_reads_back_as_exactly_the_words() -> None:
    from workspace_broker import fixed_wording

    words = "Hi,\n\n1. The letter_v2 file\n2. A < B & C\n\nThanks,"
    body = note_send.plain_html(words)
    assert body == "<p>Hi,</p><p>1. The letter_v2 file<br>2. A &lt; B &amp; C</p><p>Thanks,</p>"
    fixed_wording.check("note_task", {"text": "x"}, words, body, [words])


def test_the_html_body_is_the_overlays_twin() -> None:
    import importlib.util

    path = Path(__file__).resolve().parents[2] / "hermes-smd-overlay/plugins/hermes-smd-reply/task_reply.py"
    spec = importlib.util.spec_from_file_location("job_reply_twin", path)
    mod = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    sys.modules[spec.name] = mod  # type: ignore[union-attr]
    try:
        spec.loader.exec_module(mod)  # type: ignore[union-attr]
    except ImportError:
        pytest.skip("the overlay's shared package is not installed here")
    finally:
        sys.modules.pop(spec.name, None)  # type: ignore[union-attr]
    for words in ("a\nb\n\nc", "x <y> & z", "1. one\r\n2. two\n\n\n\nend"):
        assert note_send.plain_html(words) == mod.plain_html(words)


def test_approved_words_go_out_exactly_as_written(tmp_path: Path) -> None:
    """A dash, capitals and an exclamation mark are the approver's to choose."""
    broker, box = nv._seat(tmp_path)
    words = "All set! Both parts are in — please do NOT file it again.\n"
    assert _send(broker, words)["outcome"] == "sent"
    assert words.strip() in json.dumps(box.bodies[-1], ensure_ascii=False)
