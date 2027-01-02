"""The seat delivers an act line the model proposed and did not send.

Live failure this pins (pilot-smokeball 2026-09-25, session
20260925_214749_dbc67acb): the gate withheld a delete and minted
``[act 527116d6]``; the model ended the turn with the line as final text and
sent nothing, so the administrator was never asked.

FALSIFIER: on the parent commit the reply plugin registers no end-of-turn hook
and has no ``on_turn_end``, so every delivery test below fails (AttributeError
or nothing sent).
"""

from __future__ import annotations

import html

import pytest
from core.gatekeeper import inbound

from shared.pending_acts import PENDING_ACTS, ConfirmedAct
from tests.conftest import load_plugin
from tests.test_reply import _draft, _record_origin, relay_mod  # noqa: F401 - fixture reuse

SESSION = "s1"
PROPOSAL = "527116d6"
TOOL = "mcp_smokeball_delete_events"
LINE = (
    f"[act {PROPOSAL}] Delete 1 Smokeball calendar event: 1 on matter 2026-PI-102 "
    '(2026-11-03 "[SMD-PROBE] delete-act probe 2 EDITED"). Should I go ahead?'
)


@pytest.fixture(autouse=True)
def _clean(relay_mod):  # noqa: F811 - pytest fixture injection
    mod, _d1, _sent = relay_mod
    PENDING_ACTS.clear()
    mod._ACT_BODIES.clear()
    yield
    PENDING_ACTS.clear()
    mod._ACT_BODIES.clear()


def _propose():
    _record_origin(sender="greg@whitfield.example", message_id="msg_in", session=SESSION)
    assert PENDING_ACTS.note_proposed(SESSION, PROPOSAL, TOOL, LINE)


def test_registers_the_end_of_turn_hooks(fake_ctx, monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("SMD_CUSTOMER_YAML_PATH", str(tmp_path / "absent.yaml"))
    mod = load_plugin("hermes-smd-reply")
    mod.register(fake_ctx)
    assert "post_llm_call" in fake_ctx.registered
    assert "on_session_end" in fake_ctx.registered


def test_a_turn_that_sent_nothing_gets_the_line_delivered_by_the_seat(relay_mod):  # noqa: F811
    mod, d1, sent = relay_mod
    _propose()
    mod.on_turn_end(session_id=SESSION)
    assert len(sent) == 1
    assert sent[0]["message_id"] == "msg_in"  # threaded to the admin's own message
    assert LINE in sent[0]["text"]  # byte for byte
    assert PENDING_ACTS.proposed(SESSION) == []  # no longer owed
    rows = [m for a, m in d1.events() if a == "REPLY_SENT"]
    assert rows and rows[-1]["seat_delivered_act"] == PROPOSAL


def test_both_end_of_turn_hooks_deliver_it_once(relay_mod):  # noqa: F811
    mod, _d1, sent = relay_mod
    _propose()
    mod.on_turn_end(session_id=SESSION)  # post_llm_call
    mod.on_turn_end(session_id=SESSION)  # on_session_end
    assert len(sent) == 1


def test_a_reply_that_carried_the_line_is_not_repeated(relay_mod):  # noqa: F811
    mod, _d1, sent = relay_mod
    _propose()
    mod.on_post_tool_call(
        tool_name="mcp_agentmail_create_draft",
        args=_draft(["greg@whitfield.example"], text=f"Holding this for you.\n\n{LINE}"),
        session_id=SESSION,
    )
    assert len(sent) == 1
    mod.on_turn_end(session_id=SESSION)
    assert len(sent) == 1


def test_a_reply_with_an_edited_line_does_not_count(relay_mod):  # noqa: F811
    """The live model restored neutralized brackets: a reply carrying an EDITED
    line is not the line the administrator must answer."""
    mod, _d1, sent = relay_mod
    _propose()
    edited = LINE.replace("[SMD-PROBE]", "(SMD-PROBE)")
    mod.on_post_tool_call(
        tool_name="mcp_agentmail_create_draft",
        args=_draft(["greg@whitfield.example"], text=edited),
        session_id=SESSION,
    )
    mod.on_turn_end(session_id=SESSION)
    assert len(sent) == 2 and LINE in sent[1]["text"]


def test_a_failed_delivery_is_loud(relay_mod, monkeypatch):  # noqa: F811
    mod, d1, _sent = relay_mod
    _propose()

    def _boom(**_kw):
        raise mod.relay.RelaySendError("broker transmit unavailable")

    monkeypatch.setattr(mod.relay, "send_reply", _boom)
    assert mod._deliver_owed_act(SESSION) == "failed"
    failed = [m for a, m in d1.events() if a == "REPLY_FAILED"]
    assert failed and failed[-1]["reason"].startswith("act_line_undelivered")
    assert PENDING_ACTS.proposed(SESSION) == [LINE]  # still owed, still visible


def test_nothing_is_sent_when_no_act_is_owed(relay_mod):  # noqa: F811
    mod, _d1, sent = relay_mod
    _record_origin(sender="greg@whitfield.example", message_id="msg_in", session=SESSION)
    mod.on_turn_end(session_id=SESSION)
    assert sent == []


OTHER_LINE = "[act 0b91ee42] Delete 1 Smokeball calendar event. Should I go ahead?"


def _agree(proposal_id=PROPOSAL, line=LINE):
    act = ConfirmedAct(
        proposal_id=proposal_id,
        tool=TOOL,
        payload={"events": []},
        instructed_by="greg@whitfield.example",
        confirmed_by="greg@whitfield.example",
        confirmed_message_id="msg_yes",
        confirmed_at=1.0,
        line=line,
    )
    assert PENDING_ACTS.mark_confirmed(SESSION, act)


def _run_one():
    assert PENDING_ACTS.take_in_flight(SESSION, TOOL, "run-1") and PENDING_ACTS.finish(
        SESSION, TOOL
    )


@pytest.fixture
def told(relay_mod, monkeypatch):  # noqa: F811
    rows: list = []
    monkeypatch.setattr(
        relay_mod[0].turn_over.smd_owed, "record", lambda *a, **k: rows.append((*a, k)) or True
    )
    return rows


def _end_turn(mod, text):
    """The two hooks Hermes fires at the end of a turn, in its order."""
    mod.on_post_llm_call(session_id=SESSION, assistant_response=text)
    mod.on_turn_end(session_id=SESSION)


def test_an_act_that_ran_is_not_asked_again(relay_mod, told):  # noqa: F811
    mod, _d1, sent = relay_mod
    _propose()
    _agree()
    _run_one()
    mod.on_turn_end(session_id=SESSION)
    assert sent == [] and told == []


@pytest.mark.parametrize(
    "ran, text", [(0, "The old deadline is deleted."), (1, "Both are deleted.")]
)
def test_an_agreed_act_nobody_called_is_never_reported_as_done(relay_mod, told, ran, text):  # noqa: F811
    """FALSIFIER: count an agreed act as past asking, and the person is told it was done."""
    mod, _d1, sent = relay_mod
    _record_origin(sender="greg@whitfield.example", message_id="msg_yes", session=SESSION)
    for act in (("0b91ee42", OTHER_LINE), (PROPOSAL, LINE))[1 - ran :]:
        _agree(*act)
    for _ in range(ran):
        _run_one()
    _end_turn(mod, text)
    [reply] = sent
    assert LINE in reply["text"] and OTHER_LINE not in reply["text"]
    assert "deleted" not in reply["text"].lower().replace(LINE.lower(), "")
    assert "has not been done" in reply["text"]
    [(kind, message_id, detail, code)] = told
    assert detail.startswith("agreed to and not done") and code == {"code": "act_not_done"}
    assert kind == mod.turn_over.smd_owed.KIND_NOT_FULFILLED and message_id == "msg_yes"
    assert PROPOSAL in detail and "0b91ee42" not in detail


def test_several_acts_nobody_called_go_out_in_one_message(relay_mod, told):  # noqa: F811
    mod, _d1, sent = relay_mod
    _record_origin(sender="greg@whitfield.example", message_id="msg_yes", session=SESSION)
    _agree()
    _agree("0b91ee42", OTHER_LINE)
    _end_turn(mod, "Both are deleted.")
    [reply] = sent
    assert LINE in reply["text"] and OTHER_LINE in reply["text"] and len(told) == 1


@pytest.mark.parametrize("level", ["HARD_STOP", "OK", None])
def test_an_agreed_act_a_paused_operator_could_not_do_says_it_is_paused(
    relay_mod,  # noqa: F811
    told,
    monkeypatch,
    level,
):
    mod, _d1, sent = relay_mod
    _record_origin(sender="greg@whitfield.example", message_id="msg_yes", session=SESSION)
    _agree()
    monkeypatch.setattr(mod.act_delivery.cost_breaker, "read_level", lambda: level)
    _end_turn(mod, "The old deadline is deleted.")
    [reply] = sent
    assert LINE in reply["text"] and len(told) == 1
    assert ("the operator is paused" in reply["text"].lower()) is (level == "HARD_STOP")


def test_no_recorded_origin_pages_instead_of_guessing(relay_mod):  # noqa: F811
    mod, d1, sent = relay_mod
    assert PENDING_ACTS.note_proposed(SESSION, PROPOSAL, TOOL, LINE)
    inbound.SESSION_INBOUND_ORIGIN._origins.clear()
    assert mod._deliver_owed_act(SESSION) == "failed"
    assert sent == []
    assert any(a == "REPLY_FAILED" for a, _ in d1.events())


def _ask_again(session=SESSION, message_id="msg_yes"):
    _record_origin(sender="greg@whitfield.example", message_id=message_id, session=session)
    PENDING_ACTS.ask_again(session, LINE, owed=True)


def test_a_line_put_to_the_person_again_is_delivered_when_the_reply_never_went(relay_mod):  # noqa: F811
    """FALSIFIER: cover only acts this session proposed, and the re-ask is lost."""
    mod, _d1, sent = relay_mod
    _ask_again()
    mod.on_turn_end(session_id=SESSION)
    mod.on_turn_end(session_id=SESSION)
    assert len(sent) == 1 and LINE in sent[0]["text"]
    assert PENDING_ACTS.owed(SESSION) == []


def test_a_reply_that_asked_again_is_not_repeated(relay_mod):  # noqa: F811
    mod, _d1, sent = relay_mod
    _ask_again()
    mod.on_post_tool_call(
        tool_name="mcp_agentmail_create_draft",
        args=_draft(["greg@whitfield.example"], text=LINE),
        session_id=SESSION,
    )
    assert PENDING_ACTS.owed(SESSION) == []
    mod.on_turn_end(session_id=SESSION)
    assert len(sent) == 1


def test_asked_again_in_the_session_that_first_asked_is_never_lost_quietly(relay_mod):  # noqa: F811
    """Two emails in one session: no one email is the turn's own, so nothing is sent on a guess, and SMD is paged."""
    mod, d1, sent = relay_mod
    _propose()
    mod.on_turn_end(session_id=SESSION)
    PENDING_ACTS.begin_turn(SESSION)
    _ask_again()
    assert mod._deliver_owed_act(SESSION) == "failed"
    assert len(sent) == 1 and any(a == "REPLY_FAILED" for a, _ in d1.events())
    assert PENDING_ACTS.owed(SESSION) == [LINE]


def test_a_line_escaped_in_an_html_reply_counts_as_carried(relay_mod):  # noqa: F811
    mod, _d1, _sent = relay_mod
    _ask_again()
    mod._ACT_BODIES.note(SESSION, "", f"<p>{html.escape(LINE)}</p>")
    assert PENDING_ACTS.owed(SESSION) == [] and mod._ACT_BODIES.carried(SESSION, LINE)


def test_the_readback_gate_leaves_the_line_owed_until_it_is_transmitted(relay_mod):  # noqa: F811
    """A draft the gate lets through can still be held by a later check."""
    _mod, _d1, _sent = relay_mod
    gate = load_plugin("hermes-smd-establishment")._readback_gate
    _ask_again()
    args = {"to": ["greg@whitfield.example"], "text": LINE}
    assert gate(SESSION, "mcp_agentmail_create_draft", args) is None
    assert PENDING_ACTS.owed(SESSION) == [LINE]
