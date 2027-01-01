"""A reply whose broker answer was lost is counted as sent once the broker says it went (reply_confirm, 2026-12-23).

And a promise the broker could not record is told as "nothing was sent, end the turn". The plugin is the real one;
its effects are recorders, as in ``test_relay_steps``. Every value is invented.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from shared import matter_file_reply, msgraph_broker, request_index, send_policy
from shared.workspace_broker import BrokerError
from tests.test_relay_steps import ROUTE, SENDER, TEXT, _Cfg, _origin
from tests.test_relay_steps import mod as mod  # noqa: F401 - the fixture

REF_LEN = 32


def _posture(monkeypatch, mod: Any, adapter: str = "msgraph") -> None:
    monkeypatch.setattr(send_policy, "live_send_policy", lambda path: "policy")
    monkeypatch.setattr(mod, "_relay_rate_limit", lambda *a, **k: ("internal", adapter, "dg"))
    monkeypatch.setattr(request_index, "record_reply_opening", lambda *a, **k: None)


def _lost(monkeypatch, mod: Any) -> list[str]:
    """``_send_msgraph_reply`` whose answer is lost; returns the nonces it was handed."""
    refs: list[str] = []

    def lost(*_a: Any, dispatch_ref: str = "", **_k: Any) -> str:
        refs.append(dispatch_ref)
        raise mod.relay.RelayOutcomeUnknown("lost answer")

    monkeypatch.setattr(mod, "_send_msgraph_reply", lost)
    return refs


def _run(mod: Any, matter: tuple[Any, Any] = (None, None)) -> None:
    mod._relay_transmit_or_hold(
        _Cfg(), "s1", _origin(), None, "k", ROUTE, TEXT, matter, None, False
    )


def _names(mod: Any) -> list[str]:
    return [c[0] for c in mod.calls]


def _sent_rows(mod: Any) -> list[dict]:
    return [
        c[2]
        for c in mod.calls
        if c[0] == "_emit_reply_event" and c[2].get("action_type") == "REPLY_SENT"
    ]


def test_a_lost_answer_that_the_broker_sent_runs_the_sent_path_once(mod: Any, monkeypatch) -> None:
    """FALSIFIER: drop ``settle_once`` from the sweep, or the keep from the transmit step, and no REPLY_SENT
    row is ever written for a reply in the person's inbox (the 2026-12-23 incident)."""
    _posture(monkeypatch, mod)
    refs = _lost(monkeypatch, mod)
    _run(mod)
    assert len(refs) == 1 and len(refs[0]) == REF_LEN
    assert "_send_failed" in _names(mod) and _sent_rows(mod) == []
    asked: list[str] = []
    done = mod.reply_confirm.settle_once(
        mod._UNCONFIRMED, ask=lambda r: asked.append(r) or "sent-9"
    )
    assert done == 1 and asked == refs
    (row,) = _sent_rows(mod)
    assert row["metadata"]["sent_message_id"] == "sent-9"
    assert _names(mod).count("_discard_drafts") == 1
    # A second pass finds nothing kept: the sent path never runs twice.
    assert mod.reply_confirm.settle_once(mod._UNCONFIRMED, ask=lambda r: "sent-9") == 0
    assert len(_sent_rows(mod)) == 1


def test_the_sweep_settles_lost_answers(mod: Any, monkeypatch) -> None:
    """The held-reply sweeper's pass is where the asking happens, off the hook."""
    _posture(monkeypatch, mod)
    _lost(monkeypatch, mod)
    _run(mod)
    monkeypatch.setattr(msgraph_broker, "reply_dispatched", lambda r: "")
    monkeypatch.setattr(mod, "_review_once", lambda: None)
    monkeypatch.setattr(mod, "_HELD_STORE", None)
    mod._sweep_once()
    (row,) = _sent_rows(mod)
    assert row["metadata"]["sent_message_id"] == mod.reply_confirm.NO_ID


def test_a_files_reply_whose_answer_was_lost_sends_its_other_parts_once(
    mod: Any, monkeypatch
) -> None:
    """The variation: a reply with file parts. The rest of its files go once, after the broker says part 1 went."""
    _posture(monkeypatch, mod)
    _lost(monkeypatch, mod)
    monkeypatch.setattr(matter_file_reply.Prepared, "descriptors", staticmethod(lambda batch: []))
    monkeypatch.setattr(matter_file_reply, "audit_fields", lambda batch: {})
    discarded: list[str] = []
    monkeypatch.setattr(matter_file_reply, "discard", lambda s: discarded.append(s))
    prepared = SimpleNamespace(batches=[["a"], ["b"]])
    _run(mod, matter=(None, prepared))
    assert "_send_file_continuations" not in _names(mod)
    for _ in range(2):
        mod.reply_confirm.settle_once(mod._UNCONFIRMED, ask=lambda r: "sent-9")
    assert _names(mod).count("_send_file_continuations") == 1
    assert discarded == ["s1"]


def test_a_lost_answer_the_broker_did_not_send_stays_a_failure(mod: Any, monkeypatch) -> None:
    clock = {"t": 0.0}
    monkeypatch.setattr(
        mod, "_UNCONFIRMED", mod.reply_confirm.Unconfirmed(ttl=60, clock=lambda: clock["t"])
    )
    _posture(monkeypatch, mod)
    _lost(monkeypatch, mod)
    _run(mod)
    assert mod.reply_confirm.settle_once(mod._UNCONFIRMED, ask=lambda r: None) == 0
    assert mod._UNCONFIRMED.due(), "kept while its time runs"
    clock["t"] = 61.0
    assert mod.reply_confirm.settle_once(mod._UNCONFIRMED, ask=lambda r: None) == 0
    assert mod._UNCONFIRMED.due() == [] and _sent_rows(mod) == []


def test_a_broker_that_cannot_be_asked_is_asked_again(mod: Any, monkeypatch) -> None:
    _posture(monkeypatch, mod)
    _lost(monkeypatch, mod)
    _run(mod)

    def down(_ref: str) -> str | None:
        raise BrokerError("socket gone", code="unreachable")

    assert mod.reply_confirm.settle_once(mod._UNCONFIRMED, ask=down) == 0
    assert mod.reply_confirm.settle_once(mod._UNCONFIRMED, ask=lambda r: "sent-9") == 1


def test_a_reply_that_was_refused_or_sent_is_not_kept(mod: Any, monkeypatch) -> None:
    _posture(monkeypatch, mod)

    def refused(*_a: Any, **_k: Any) -> str:
        raise mod.relay.RelaySendError("broker refused the reply: not on the roster")

    monkeypatch.setattr(mod, "_send_msgraph_reply", refused)
    _run(mod)
    monkeypatch.setattr(mod, "_send_msgraph_reply", lambda *a, **k: "sent-1")
    _run(mod)
    assert mod._UNCONFIRMED.due() == []


def test_an_agentmail_seat_keeps_nothing(mod: Any, monkeypatch) -> None:
    _posture(monkeypatch, mod, adapter="agentmail")

    def lost(**_k: Any) -> str:
        raise mod.relay.RelayOutcomeUnknown("lost answer")

    monkeypatch.setattr(mod.relay, "send_reply", lost)
    _run(mod)
    assert mod._UNCONFIRMED.due() == []


def _two_calls_one_thread(mod: Any, monkeypatch, second: str) -> list[str]:
    """A Graph reply that went (its nonce on the broker's dispatch row), then on the same thread a ``second``
    send whose answer is lost. Returns the nonces any lookup was asked about."""
    _posture(monkeypatch, mod)
    first: list[str] = []
    monkeypatch.setattr(
        mod,
        "_send_msgraph_reply",
        lambda *a, dispatch_ref="", **k: first.append(dispatch_ref) or "s-A",
    )
    _run(mod)
    assert len(first) == 1 and len(first[0]) == REF_LEN

    def lost(*_a: Any, **_k: Any) -> str:
        raise mod.relay.RelayOutcomeUnknown("lost answer")

    if second == "bound":
        monkeypatch.setattr(mod, "_send_bound_reply", lost)
        mod._relay_transmit_or_hold(
            _Cfg(),
            "s1",
            _origin(),
            SimpleNamespace(task_id="01JINVENTED"),
            "k2",
            ROUTE,
            TEXT,
            (None, None),
            None,
            False,
        )
    else:
        _posture(monkeypatch, mod, adapter="agentmail")
        monkeypatch.setattr(mod.relay, "send_reply", lambda **_k: lost())
        _run(mod)
    asked: list[str] = []
    # A broker that says yes to anything: only a nonce some send of THIS reply carried may be confirmed.
    assert (
        mod.reply_confirm.settle_once(mod._UNCONFIRMED, ask=lambda r: asked.append(r) or "s-A") == 0
    )
    return asked


@pytest.mark.parametrize("second", ["bound", "agentmail"])
def test_a_lost_answer_is_never_confirmed_by_an_earlier_sends_nonce(
    mod: Any, monkeypatch, second: str
) -> None:
    """FALSIFIER (review of #4864): the nonce lived on the thread, so a bound task reply whose answer was lost on the
    thread of an earlier Graph reply was kept under that reply's nonce, and the sweeper recorded the task's document
    as delivered with the earlier reply's id. A send with no nonce of its own is never kept: its failure stands
    and SMD is paged, as before the confirm."""
    assert _two_calls_one_thread(mod, monkeypatch, second) == []
    assert mod._UNCONFIRMED.due() == []
    assert _sent_rows(mod) == [] or all(
        r["metadata"].get("sent_message_id") == "s-A" for r in _sent_rows(mod)
    )
    assert _names(mod).count("_send_failed") == 1


# -- a promise the broker could not record


def test_the_broker_refusal_maps_to_promise_unrecorded(mod: Any) -> None:
    exc = mod.relay.reply_failure(
        BrokerError("nothing was sent", code="PromiseUnrecorded"), "reply"
    )
    assert isinstance(exc, mod.relay.PromiseUnrecorded)


def test_a_refused_promise_is_told_to_end_the_turn_and_is_not_kept(mod: Any, monkeypatch) -> None:
    """FALSIFIER: drop the ``notice_reason`` and the turn is told the generic send failure, which invites a resend."""
    _posture(monkeypatch, mod)

    def refused(*_a: Any, **_k: Any) -> str:
        raise mod.relay.PromiseUnrecorded("promise_unrecorded: nothing was sent")

    monkeypatch.setattr(mod, "_send_msgraph_reply", refused)
    _run(mod)
    (failed,) = [c for c in mod.calls if c[0] == "_send_failed"]
    assert failed[2]["notice_reason"] == mod.notice.PROMISE_UNRECORDED
    assert mod._UNCONFIRMED.due() == []
    assert "_commit_reply" not in _names(mod), "the email stays unanswered for the hand-over"


def test_the_promise_notice_says_nothing_went_and_to_end_the_turn(mod: Any) -> None:
    text = mod.notice.render(
        mod.notice.HoldNotice(
            reason=mod.notice.PROMISE_UNRECORDED, recipient=SENDER, message_id="m"
        )
    )
    assert "NOT SENT" in text and "end the turn" in text and "Do not resend" in text


def test_send_failed_records_the_notice_reason_and_pages_send_failed(monkeypatch) -> None:
    from tests.conftest import load_plugin

    m = load_plugin("hermes-smd-reply")
    recorded: list[dict] = []
    paged: list[dict] = []
    monkeypatch.setattr(m, "_emit_reply_event", lambda **k: None)
    monkeypatch.setattr(m._HOLD_NOTICES, "record", lambda **k: recorded.append(k))
    monkeypatch.setattr(m, "_notify_hold", lambda **k: paged.append(k))
    m._send_failed("x", _origin(), notice_reason=m.notice.PROMISE_UNRECORDED)
    m._send_failed("y", _origin())
    assert [r["reason"] for r in recorded] == [m.notice.PROMISE_UNRECORDED, m._SEND_FAILED_REASON]
    assert [p["reason"] for p in paged] == [m._SEND_FAILED_REASON] * 2


@pytest.mark.parametrize("given", ["", None])
def test_mark_ignores_a_send_with_no_nonce(given) -> None:
    from tests.conftest import load_plugin

    m = load_plugin("hermes-smd-reply")
    store = m.reply_confirm.Unconfirmed()
    store.mark(given or "")
    assert store.keep("", ("a",)) is False and store.due() == []


# -- the wire: the nonce rides beside the payload, and the answer is read back


def test_send_reply_carries_the_nonce_only_when_set(monkeypatch) -> None:
    calls: list[dict] = []
    monkeypatch.setattr(msgraph_broker, "_call", lambda action, payload, **k: calls.append(k) or {})
    msgraph_broker.send_reply("g1", "hi", anchor={}, dispatch_ref="a" * REF_LEN)
    msgraph_broker.send_reply("g1", "hi", anchor={})
    assert calls[0]["audit_extra"] == {"dispatch_ref": "a" * REF_LEN}
    assert calls[1]["audit_extra"] is None


def test_reply_dispatched_reads_the_brokers_answer(monkeypatch) -> None:
    answers = iter(
        [
            {"ok": True, "dispatched": True, "sent_id": "<s1@x.example>"},
            {"ok": True, "dispatched": True, "sent_id": ""},
            {"ok": True, "dispatched": False, "sent_id": ""},
        ]
    )
    monkeypatch.setattr(msgraph_broker, "request", lambda payload, timeout: next(answers))
    assert [msgraph_broker.reply_dispatched("a" * REF_LEN) for _ in range(3)] == [
        "<s1@x.example>",
        "",
        None,
    ]


def test_the_transmit_step_hands_the_nonce_to_the_send(mod: Any, monkeypatch) -> None:
    _posture(monkeypatch, mod)
    seen: list[str] = []
    monkeypatch.setattr(
        mod,
        "_send_msgraph_reply",
        lambda *a, dispatch_ref="", **k: seen.append(dispatch_ref) or "s",
    )
    _run(mod)
    _run(mod)
    assert len(seen) == 2 and seen[0] != seen[1] and all(len(r) == REF_LEN for r in seen)
