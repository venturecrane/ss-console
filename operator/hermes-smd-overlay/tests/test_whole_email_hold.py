"""One email, one reply, at the turn's edges (``shared/whole_email.py``): a withheld act, the bound's offer still in
flight, and the Operator's own scratch writes. Invented values.

Driven through the reply plugin's real end-of-turn paths and one real broker, as ``tests/test_whole_email.py``.
"""

from __future__ import annotations

import json
import threading

from workspace_broker import seat_note

from shared import (
    action_classes,
    answered_messages,
    hook_worker,
    inbound,
    own_state_writes,
    whole_email,
)
from shared import smd_owed as owed_client
from tests.test_reply import relay_mod  # noqa: F401 - pytest finds the imported fixture by name
from tests.test_whole_email import (  # noqa: F401 - broker is a fixture pytest finds by name
    CLOSING,
    GRAPH,
    IMID,
    MOVE,
    ORDER_READBACK,
    READ,
    SEND,
    N,
    _calls,
    _hand_request_row,
    _rows,
    _turn,
    _withheld,
    broker,
)

OWED = whole_email.OWED_ACT_NOTE.format(act=ORDER_READBACK)


def _note(db: str) -> list:
    (row,) = _rows(db)
    return json.loads(row["envelope_json"]).get(seat_note.KEY) or []


# --- an act withheld for the firm's go-ahead ---------------------------------------------------------------------------


def test_a_withheld_act_is_never_asked_at_the_sessions_end(relay_mod, broker) -> None:  # noqa: F811
    """The turn left no closing text: on_session_end's settle, the path that sent the read-back, keeps it."""
    mod, _d1, sent = relay_mod
    _turn("s-owed")
    _hand_request_row(broker["db"])
    whole_email.note_handed(GRAPH)
    origin = inbound.SESSION_INBOUND_ORIGIN.bound_this_turn("s-owed")
    assert (
        mod._deliver_owed_act("s-owed", pending=_withheld(ORDER_READBACK), origin=origin)
        == "with_workspace"
    )
    mod._end_of_turn_settle("s-owed", origin, False, _withheld(ORDER_READBACK), {})
    assert sent == []
    assert _note(broker["db"]) == [{"request_ref": IMID, "text": OWED}]
    (row,) = _rows(broker["db"])
    assert json.loads(row["envelope_json"])[seat_note.OPEN_KEY] == {}  # the turn ended with no text


def test_a_withheld_act_seen_after_the_note_is_added_to_it(relay_mod, broker) -> None:  # noqa: F811
    mod, _d1, sent = relay_mod
    _turn("s-late")
    _hand_request_row(broker["db"])
    whole_email.note_handed(GRAPH)
    origin = inbound.SESSION_INBOUND_ORIGIN.bound_this_turn("s-late")
    mod._end_of_turn_text("s-late", CLOSING, origin, False, None)
    mod._end_of_turn_settle("s-late", origin, False, _withheld(ORDER_READBACK), {})
    mod._end_of_turn_settle("s-late", origin, False, _withheld(ORDER_READBACK), {})  # once
    assert sent == []
    assert _note(broker["db"]) == [{"request_ref": IMID, "text": f"{CLOSING}\n\n{OWED}"}]


def test_off_a_withheld_act_is_asked_as_today(relay_mod, broker, monkeypatch) -> None:  # noqa: F811
    mod = relay_mod[0]
    _turn("s-today")
    origin = inbound.SESSION_INBOUND_ORIGIN.bound_this_turn("s-today")
    assert not whole_email.hold_owed_act(origin, ORDER_READBACK)
    asked: list[str] = []
    monkeypatch.setattr(
        mod.relay, "send_reply", lambda **kw: asked.append(kw["text"]) or "sent-invented-1"
    )
    assert (
        mod._deliver_owed_act("s-today", pending=_withheld(ORDER_READBACK), origin=origin) == "sent"
    )
    assert len(asked) == 1 and ORDER_READBACK in asked[0]


# --- the bound's offer still in flight -------------------------------------------------------------------------------


def _slow_broker(monkeypatch) -> threading.Event:
    monkeypatch.setattr(hook_worker, "INLINE", False)
    gate, real = threading.Event(), owed_client._request

    def slow(payload):
        if payload.get("at") == owed_client.AT_READ_BOUND:
            gate.wait(10)
        return real(payload)

    monkeypatch.setattr(owed_client, "_request", slow)
    return gate


def test_the_turns_end_waits_for_an_offer_in_flight(relay_mod, broker, monkeypatch) -> None:  # noqa: F811
    mod, _d1, sent = relay_mod
    gate = _slow_broker(monkeypatch)
    _turn("s-race")
    assert _calls(mod, "s-race", READ, N) == [None] * N
    # While the broker answers, a reply to the sender is refused as if handed; a file act still runs.
    assert _calls(mod, "s-race", SEND) == [{"action": "block", "message": whole_email.SEND_REFUSAL}]
    assert _calls(mod, "s-race", MOVE) == [None]
    origin = inbound.SESSION_INBOUND_ORIGIN.bound_this_turn("s-race")
    threading.Timer(0.3, gate.set).start()
    assert mod._deliver_text_reply("s-race", CLOSING, origin=origin) == "with_workspace"
    assert sent == [] and [r["request_ref"] for r in _rows(broker["db"])] == [IMID]
    assert _note(broker["db"]) == [{"request_ref": IMID, "text": CLOSING}]


def test_an_offer_the_broker_turns_down_lets_the_text_go(relay_mod, broker, monkeypatch) -> None:  # noqa: F811
    mod = relay_mod[0]
    gate = _slow_broker(monkeypatch)
    monkeypatch.setattr(owed_client, "hand_over_no_reply", lambda *a, **k: gate.wait(10) and False)
    _turn("s-down")
    _calls(mod, "s-down", READ, N)
    origin = inbound.SESSION_INBOUND_ORIGIN.bound_this_turn("s-down")
    threading.Timer(0.3, gate.set).start()
    assert not whole_email.keep_as_note(
        origin, CLOSING
    )  # waited, not handed: the text goes as today
    assert _calls(mod, "s-down", SEND) == [None] and _rows(broker["db"]) == []


def test_an_answered_email_is_not_offered(relay_mod, broker, monkeypatch) -> None:  # noqa: F811
    """The seat's text reply went while the offer waited on the worker: the bound opens no row beside it."""
    mod = relay_mod[0]
    monkeypatch.setattr(hook_worker, "INLINE", False)
    gate, queued = threading.Event(), []
    monkeypatch.setattr(
        whole_email._WORKER,
        "submit",
        lambda fn, *a: queued.append(threading.Thread(target=lambda: (gate.wait(10), fn(*a)))),
    )
    _turn("s-gone")
    _calls(mod, "s-gone", READ, N)
    answered_messages.note(GRAPH)
    (worker,) = queued
    worker.start()
    gate.set()
    worker.join(10)
    assert _rows(broker["db"]) == [] and broker["calls"] == []
    assert not whole_email.with_workspace(GRAPH)


# --- the Operator's own writes do not start the count again ----------------------------------------------------------


def test_scratch_and_memory_writes_between_reads_still_reach_the_bound(relay_mod, broker) -> None:  # noqa: F811
    mod = relay_mod[0]
    _turn("s-todo")
    _hand_request_row(broker["db"])
    for own in ("todo", "write_file", "remember", "clarify"):
        assert _calls(mod, "s-todo", READ, 6) == [None] * 6
        assert _calls(mod, "s-todo", own) == [None]
    assert _calls(mod, "s-todo", READ) == [None]  # the 25th
    assert whole_email.with_workspace(GRAPH)
    assert _calls(mod, "s-todo", READ) == [{"action": "block", "message": whole_email.READ_REFUSAL}]


def test_every_own_state_write_is_a_registry_write_and_none_is_a_connectors() -> None:
    """The set names only real write-class tools of the registry (no stale names), and no connector tool: a
    connector's write acts on the firm's systems."""
    known = action_classes.TOOL_ACTION_CLASS_MAP
    assert all(
        name in known and own_state_writes.write_class(name)
        for name in own_state_writes.OWN_STATE_WRITES
    )
    assert not any(name.startswith("mcp_") for name in own_state_writes.OWN_STATE_WRITES)
    assert own_state_writes.acts_for_the_firm(MOVE) and not own_state_writes.acts_for_the_firm(
        "todo"
    )
    assert not own_state_writes.acts_for_the_firm(READ) and not own_state_writes.acts_for_the_firm(
        ""
    )
