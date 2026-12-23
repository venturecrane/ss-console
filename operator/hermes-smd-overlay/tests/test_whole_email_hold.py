"""One email, one reply, at the turn's edges (``shared/whole_email.py``): a withheld act, the bound's offer still in
flight, the open mark, and the Operator's own-state writes. Invented values.

Driven through the reply plugin's real end-of-turn paths and one real broker, as ``tests/test_whole_email.py``.
"""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
import threading
import time
import types
from pathlib import Path

import pytest
from workspace_broker import seat_note

from shared import (
    action_classes,
    answered_messages,
    hook_worker,
    inbound,
    own_state_writes,
    pending_acts,
    rule_confirm,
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
    _hand_request_row(broker["db"])
    whole_email.note_handed(_turn("s-owed"))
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
    _hand_request_row(broker["db"])
    whole_email.note_handed(_turn("s-late"))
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


ADMIN = "pat.admin@firm.example"


def test_a_held_acts_later_go_ahead_completes_it_once(relay_mod, broker) -> None:  # noqa: F811
    """Held act -> the note carries its line word for word -> the lead's reply states it -> an administrator's
    later "Go ahead", a fresh inbound quoting that reply, confirms it through the trust gate's own path, once."""
    mod = relay_mod[0]
    _hand_request_row(broker["db"])
    origin = _turn("s-held")
    whole_email.note_handed(origin)
    assert (
        mod._deliver_owed_act("s-held", pending=_withheld(ORDER_READBACK), origin=origin)
        == "with_workspace"
    )
    whole_email.end_of_turn(origin)
    (note,) = _note(broker["db"])
    assert ORDER_READBACK in note["text"] and "?" not in whole_email.OWED_ACT_NOTE
    lead_reply = f"The records order has not been placed yet. {ORDER_READBACK}"
    later = f"Go ahead\n\nOn Tuesday the Operator wrote:\n> {lead_reply}"
    row = {
        "proposal_id": "0a1b2c3d",
        "kind": "tool_call",
        "text": ORDER_READBACK,
        "instructed_by": ADMIN,
    }
    verdict = rule_confirm.resolve(later, [row], ADMIN, True)
    assert verdict.kind == rule_confirm.CONFIRMED and verdict.proposal_id == "0a1b2c3d"
    # Without the line (the lead paraphrased it), nothing is confirmed: the seat asks which act is meant.
    assert rule_confirm.resolve("Go ahead", [row], ADMIN, True).reason == rule_confirm.ASK_NEEDS_TAG
    # The later email is its own session: the seat adopts the act from the broker's row, and spends it once.
    store = pending_acts.PendingActRegister()
    act = pending_acts.ConfirmedAct(
        proposal_id="0a1b2c3d", tool="mcp_smokeball_place_records_order", payload={"block": "invented"},
        instructed_by=ADMIN, confirmed_by=ADMIN, confirmed_message_id="AAMk-later=", confirmed_at=time.time(),
    )  # fmt: skip
    assert store.mark_confirmed("s-later", act)
    assert store.take_in_flight("s-later", act.tool) is not None
    assert store.take_in_flight("s-later", act.tool) is None


# --- the open mark: only on the seat's own word ----------------------------------------------------------------------


def _open(db: str) -> dict:
    (row,) = _rows(db)
    return json.loads(row["envelope_json"]).get(seat_note.OPEN_KEY) or {}


def test_the_broker_never_marks_a_lanes_handover_on_its_own(broker) -> None:  # noqa: F811
    _hand_request_row(broker["db"])
    assert _open(broker["db"]) == {}  # the lane's handed answer marks nothing
    assert not whole_email.note_handed(None)  # a second email in one session: no bound origin
    no_id = inbound.InboundOrigin(
        sender_address="a@firm.example", message_id=GRAPH, internet_message_id=""
    )
    assert not whole_email.note_handed(no_id)  # the lanes plugin passed no id
    assert _open(broker["db"]) == {} and not whole_email.with_workspace(GRAPH)
    assert whole_email.note_handed(_turn("s-mark"))  # the seat's own word, for its own email
    assert IMID in _open(broker["db"])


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


def test_the_turns_end_never_waits_for_an_offer_in_flight(relay_mod, broker, monkeypatch) -> None:  # noqa: F811
    """The offer is still with the broker at the turn's end: the turn is not held (its text goes as today), and
    when the broker then opens the row anyway, the seat's word that it answered closes it: one reply."""
    mod = relay_mod[0]
    gate = _slow_broker(monkeypatch)
    _turn("s-race")
    assert _calls(mod, "s-race", READ, N) == [None] * N
    # While the broker answers, a reply to the sender is refused as if handed; a file act still runs.
    assert _calls(mod, "s-race", SEND) == [{"action": "block", "message": whole_email.SEND_REFUSAL}]
    assert _calls(mod, "s-race", MOVE) == [None]
    origin = inbound.SESSION_INBOUND_ORIGIN.bound_this_turn("s-race")
    began = time.monotonic()
    assert not whole_email.keep_as_note(origin, CLOSING)
    assert time.monotonic() - began < 0.5  # the shared end-of-turn worker is not held
    mod._REPLIED.commit(GRAPH)  # the seat's text went out
    mod._end_of_turn_settle("s-race", origin, False, None, {})
    gate.set()
    assert whole_email._WORKER.wait_idle(10)
    (row,) = _rows(broker["db"])  # the broker opened it after the seat stopped waiting ...
    assert (
        row["closed_at"] and row["closed_why"] == seat_note.ANSWERED_WHY
    )  # ... and closed it on the seat's word
    assert json.loads(row["envelope_json"])[seat_note.OPEN_KEY] == {}
    assert not whole_email.with_workspace(
        GRAPH
    )  # the late "handed" did not take the email from the seat


def test_lost_answer_no_reply_row_to_lead(relay_mod, broker, monkeypatch) -> None:  # noqa: F811
    """The broker opened the row but its answer never reached the seat, and the turn sent no reply: the row stays
    for the lead, its mark cleared, so the lead's reply is not held for the bound."""
    mod = relay_mod[0]
    real = owed_client._request

    def lost(payload):
        answer = real(payload)
        if payload.get("at") == owed_client.AT_READ_BOUND:
            raise TimeoutError("invented")
        return answer

    monkeypatch.setattr(owed_client, "_request", lost)
    _turn("s-lost")
    _calls(mod, "s-lost", READ, N)
    origin = inbound.SESSION_INBOUND_ORIGIN.bound_this_turn("s-lost")
    assert not whole_email.with_workspace(GRAPH)
    whole_email.end_of_turn(origin, lambda _e: False)
    (row,) = _rows(broker["db"])
    assert not row["closed_at"] and json.loads(row["envelope_json"])[seat_note.OPEN_KEY] == {}


def test_the_seats_answer_landing_before_its_slow_offer_leaves_no_row(relay_mod, broker) -> None:  # noqa: F811
    """The broker is threaded: the seat's seat_answered can arrive while the offer it gave up on is still writing.
    The offer then opens nothing, so the lead never replies beside the seat's own reply."""
    assert owed_client.seat_answered(IMID) is False  # no row yet: only the mark is left
    assert owed_client.offer_at_bound(IMID) is False
    assert _rows(broker["db"]) == []


def test_a_later_stop_of_an_email_the_seat_answered_is_handed_over(relay_mod, broker) -> None:  # noqa: F811
    """The row the seat answered is the record, not a hold: the no-reply alarm on the same email hands it over."""
    assert owed_client.offer_at_bound(IMID) is True
    assert owed_client.seat_answered(IMID) is True
    assert owed_client.hand_over_no_reply(IMID) is True
    rows = _rows(broker["db"])
    assert sorted(bool(r["closed_at"]) for r in rows) == [False, True]


def test_every_broker_answer_lost_still_leaves_one_reply(relay_mod, broker, monkeypatch) -> None:  # noqa: F811
    """The broker does each call and every answer is lost on the way back: the turn is not held, its reply goes,
    and its word that it answered still closes the row the bound opened."""
    mod = relay_mod[0]
    real = owed_client._request

    def late(payload):
        real(payload)
        raise TimeoutError("invented")

    monkeypatch.setattr(owed_client, "_request", late)
    _turn("s-late")
    _calls(mod, "s-late", READ, N)
    origin = inbound.SESSION_INBOUND_ORIGIN.bound_this_turn("s-late")
    assert not whole_email.keep_as_note(origin, CLOSING)
    mod._REPLIED.commit(GRAPH)
    mod._end_of_turn_settle("s-late", origin, False, None, {})
    (row,) = _rows(broker["db"])
    assert row["closed_at"] and json.loads(row["envelope_json"])[seat_note.OPEN_KEY] == {}


def test_a_reply_naming_another_message_of_the_thread_is_refused_while_held(broker) -> None:  # noqa: F811
    whole_email.note_handed(_turn("s-other"))
    got = whole_email.refusal(
        "mcp_agentmail_reply_to_message",
        "s-other",
        is_send=True,
        args={"message_id": "earlier-in-thread"},
    )
    assert got == whole_email.SEND_REFUSAL


def test_an_offer_the_broker_turns_down_lets_the_text_go(relay_mod, broker, monkeypatch) -> None:  # noqa: F811
    mod = relay_mod[0]
    monkeypatch.setattr(owed_client, "offer_at_bound", lambda *a, **k: False)
    _turn("s-down")
    _calls(mod, "s-down", READ, N)
    origin = inbound.SESSION_INBOUND_ORIGIN.bound_this_turn("s-down")
    assert not whole_email.keep_as_note(origin, CLOSING)  # not handed: the text goes as today
    calls = len(broker["calls"])
    whole_email.end_of_turn(origin, lambda _e: True)
    assert len(broker["calls"]) == calls  # nothing opened, so nothing to settle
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


# --- the agent's own writes do not start the count again -------------------------------------------------------------


def _pinned_core_tools() -> list[str]:
    """``_HERMES_CORE_TOOLS`` as the pinned Hermes writes it (read from its source, not typed here)."""
    src = os.environ.get("HERMES_AGENT_SRC", "")
    if not src:
        if os.environ.get("CI"):
            pytest.fail("CI must check out the pinned Hermes and set HERMES_AGENT_SRC")
        pytest.skip("HERMES_AGENT_SRC not set")
    tree = ast.parse((Path(src) / "tools" / "toolsets.py").read_text(encoding="utf-8"))
    (found,) = [
        ast.literal_eval(node.value)
        for node in tree.body
        if isinstance(node, ast.Assign)
        and any(getattr(t, "id", "") == "_HERMES_CORE_TOOLS" for t in node.targets)
    ]
    return found


@pytest.fixture
def hermes_registry(monkeypatch):
    """The live registry's ``core_tool_names`` as the pinned Hermes sets it, in a process without Hermes's deps."""
    names = frozenset(_pinned_core_tools())
    tools = types.ModuleType("tools")
    registry = types.ModuleType("tools.registry")
    registry.registry = types.SimpleNamespace(core_tool_names=names)  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "tools", tools)
    monkeypatch.setitem(sys.modules, "tools.registry", registry)
    return names


def _own_writes_probe(mod, broker, session: str, own: list[str]) -> None:  # noqa: F811
    """24 reads, then each own-state write 4 times between reads: still handed over at the 25th read."""
    _turn(session)
    _hand_request_row(broker["db"])
    assert _calls(mod, session, READ, N - 1) == [None] * (N - 1)
    for name in own * 4:
        assert _calls(mod, session, name) == [None], name
    assert not whole_email.with_workspace(GRAPH)
    assert _calls(mod, session, READ) == [None]
    assert whole_email.with_workspace(GRAPH)
    assert _calls(mod, session, READ) == [{"action": "block", "message": whole_email.READ_REFUSAL}]


def test_hermes_own_writes_do_not_reset_the_count(relay_mod, broker, hermes_registry) -> None:  # noqa: F811
    own = sorted(n for n in hermes_registry if own_state_writes.write_class(n))
    assert own  # the pinned Hermes has write tools of its own the registry classes as writes
    _own_writes_probe(relay_mod[0], broker, "s-own", own)


@pytest.mark.parametrize("name", sorted(own_state_writes.OWN_STATE_WRITES))
def test_each_own_state_write_does_not_reset_the_count(relay_mod, broker, name) -> None:  # noqa: F811
    _own_writes_probe(relay_mod[0], broker, f"s-own-{name}", [name])


def test_every_write_tool_is_decided(hermes_registry) -> None:
    """A write-class tool in the registry that is neither the Operator's own state nor an act for the firm fails
    here, so a new tool is decided when it is classed (the module's rule). Connectors are acts by rule."""
    writes = {
        name for name, klass in action_classes.TOOL_ACTION_CLASS_MAP.items()
        if klass in own_state_writes._WRITE_CLASSES
    }  # fmt: skip
    own, acts = own_state_writes.OWN_STATE_WRITES, own_state_writes.ACTS_FOR_THE_FIRM
    assert not own & acts and not acts & hermes_registry and not own & hermes_registry
    undecided = {n for n in writes if not n.startswith("mcp_")} - own - acts - hermes_registry
    assert not undecided, f"decide each in shared/own_state_writes.py: {sorted(undecided)}"
    assert not (own | acts) - writes, "a decided name the registry no longer classes as a write"
    assert all(own_state_writes.acts_for_the_firm(n) for n in acts)
    assert not any(own_state_writes.acts_for_the_firm(n) for n in own)


def test_a_connector_or_plugin_write_still_starts_the_count_again(hermes_registry) -> None:
    assert own_state_writes.acts_for_the_firm(MOVE)  # a connector's (toolset mcp-*)
    assert own_state_writes.acts_for_the_firm("drafting_job_submit")  # an SMD plugin's
    assert not own_state_writes.acts_for_the_firm(READ) and not own_state_writes.acts_for_the_firm(
        ""
    )
    assert not any(own_state_writes.acts_for_the_firm(n) for n in hermes_registry)


def test_without_hermes_every_write_counts_as_before(monkeypatch) -> None:
    monkeypatch.setitem(sys.modules, "tools.registry", None)  # import fails
    assert own_state_writes.agents_own_tools() == frozenset()
    assert own_state_writes.acts_for_the_firm("write_file")


def test_the_pinned_hermes_registry_keeps_its_own_tools() -> None:
    """Tripwire for a pin bump: the live registry still exposes ``core_tool_names`` once its toolsets load."""
    src = os.environ.get("HERMES_AGENT_SRC", "")
    if not src:
        if os.environ.get("CI"):
            pytest.fail("CI must check out the pinned Hermes and set HERMES_AGENT_SRC")
        pytest.skip("HERMES_AGENT_SRC not set")
    code = (
        "import sys; sys.path.insert(0, sys.argv[1]); import tools.toolsets;"
        "from tools.registry import registry; print(sorted(registry.core_tool_names))"
    )
    out = subprocess.run(
        [sys.executable, "-c", code, src], capture_output=True, text=True, check=False, cwd=src
    )
    assert out.returncode == 0, out.stderr[-2000:]
    assert ast.literal_eval(out.stdout.strip().splitlines()[-1]) == sorted(
        set(_pinned_core_tools())
    )
