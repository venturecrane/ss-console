"""A pause stops the email code sends with no tool call.

The trust plugin's pause wall covers tool calls. A scheduled email and a held
reply's release make none, so each asks ``cost_breaker.sending_held`` itself.
"""

from __future__ import annotations

import dataclasses

import pytest

from shared import cost_breaker, send_dispatch, written_messages
from shared.send_policy import DEFAULT_SEND_POLICY
from tests.conftest import load_plugin

_MOD = load_plugin("hermes-smd-reply")


@pytest.fixture(autouse=True)
def stop_file(tmp_path, monkeypatch):
    path = tmp_path / "sticky_stop.db"
    monkeypatch.setenv("SMD_STICKY_STOP_DB_PATH", str(path))
    return path


def _pause():
    cost_breaker.pin_hard_stops(actor_id="admin", reason="client pause")


def _resume():
    cost_breaker.clear_hard_stops(captain_id="client resume", reason="client resume")


@pytest.fixture
def sent(monkeypatch):
    out: list[dict] = []

    def sender(**kwargs):
        out.append(kwargs)
        return send_dispatch.DispatchResult(sent=True, message_id="m1")

    monkeypatch.setattr(send_dispatch, "_SENDER", sender)
    return out


def _dispatch():
    return send_dispatch.dispatch(
        to=["person@firm.test"], subject="s", text="t", anchor=None, lane="skill:x"
    )


def test_a_scheduled_email_waits_out_a_pause_and_goes_after_it(sent):
    assert _dispatch().sent  # no stop file: a seat that was never stopped
    _pause()
    result = _dispatch()
    assert not result.sent and result.reason == send_dispatch.PAUSED
    assert len(sent) == 1
    _resume()
    assert _dispatch().sent


def test_a_stop_file_that_cannot_be_read_holds(sent, stop_file):
    stop_file.write_text("not a database")
    assert not _dispatch().sent
    assert sent == []


@pytest.fixture
def held_reply(tmp_path, monkeypatch):
    store = _MOD.held_store.HeldReplyStore(str(tmp_path / "held.db"))
    store.enqueue(
        sender="person@firm.test",
        sender_class="internal",
        adapter="agentmail",
        inbox_id="i",
        message_id="msg",
        send_text="body",
        send_html="",
        body_digest="d",
        hold_reason="rate_limited_per_sender",
    )
    released: list[str] = []
    reviewed: list[int] = []
    policy = dataclasses.replace(DEFAULT_SEND_POLICY, held_release_enabled=True)
    monkeypatch.setattr(_MOD, "_HELD_STORE", store)
    monkeypatch.setattr(_MOD, "_LIMITER", _MOD.relay.RateLimiter())
    monkeypatch.setattr(_MOD.send_policy, "live_send_policy", lambda _p: policy)
    monkeypatch.setattr(_MOD, "_release_send", lambda row: released.append(row.message_id) or "s1")
    monkeypatch.setattr(_MOD, "_emit_reply_event", lambda **_k: None)
    monkeypatch.setattr(_MOD.sweeper.matter_file_review, "rows", lambda: [{"id": "r"}])
    monkeypatch.setattr(_MOD, "_review_one", lambda _row: reviewed.append(1))
    yield released, reviewed, store
    store.close()


def test_held_and_reviewed_replies_wait_out_a_pause_and_go_after_it(held_reply):
    released, reviewed, store = held_reply
    _pause()
    _MOD._sweep_once()
    assert released == [] and reviewed == []
    assert store.pending_count() == 1
    _resume()
    _MOD._sweep_once()
    assert released == ["msg"] and reviewed == [1]


def test_a_timed_message_is_not_claimed_while_paused(monkeypatch):
    """Claimed, it would be closed as failed and never sent after the resume."""
    claims: list[str] = []
    monkeypatch.setattr(written_messages.space_mod, "space_config", lambda: claims.append("read"))
    _pause()
    assert written_messages.tick() == [] and claims == []
    _resume()
    written_messages.tick()
    assert claims == ["read"]
