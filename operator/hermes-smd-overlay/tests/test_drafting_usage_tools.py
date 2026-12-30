"""What drafting has cost, and whether more may be spent (hermes-smd-lanes/drafting_usage.py).

The model reads the email; the broker works out every figure and sends the one reply about cost. Here: when the tools
are offered, what goes to the broker, what the turn is told, and what still answers the rest of a mixed email."""

from __future__ import annotations

import json
from datetime import timedelta

import pytest

from shared import answered_messages, whole_email
from shared.action_classes import ActionClass, classify_tool
from shared.reply_could_not import LOOK_INTO
from shared.tasks_client import JobsBrokerError
from tests.conftest import FakePluginContext, load_plugin, write_seat_yaml
from tests.test_litigation_tools import IMID, _clear, _email
from tests.test_reply import relay_mod  # noqa: F401 - fixture reuse
from tests.test_turn_over import TEXT, seat  # noqa: F401 - fixture reuse
from tests.test_whole_email import SUBMIT, _calls, _turn, broker  # noqa: F401

READ, APPROVE = "drafting_usage", "drafting_cost_approve"
GRAPH_ID = "AAMkGRAPH="
YES = {"said": "yes", "amount": 1300, "words": "take it to 1.3k", "asks_more": False}
LIMIT = {"per_cycle_usd": 900, "tell_at_usd": 700, "ask_step_usd": 300, "work_kinds": ["drafting"]}


class _Broker:
    def __init__(self) -> None:
        self.sent: list[dict] = []
        self.answer: dict | Exception = {"ok": True, "outcome": "answered", "sent": True}

    def drafting_usage(self, action, values):
        self.sent.append({"action": action, **values})
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


@pytest.fixture
def tools(monkeypatch):
    mod, client = load_plugin("hermes-smd-lanes").drafting_usage, _Broker()
    monkeypatch.setattr(mod, "JobsBrokerClient", lambda: client)
    _clear()
    answered_messages._reset_for_tests()
    yield mod, client
    _clear()
    answered_messages._reset_for_tests()


def _offered(monkeypatch, tmp_path, lanes, block) -> set[str]:
    path = write_seat_yaml(tmp_path / "customer.yaml", lanes=lanes)
    if block is not None:
        path.write_text(path.read_text() + f"drafting_cost_limit: {json.dumps(block)}\n")
    monkeypatch.setenv("SMD_CUSTOMER_YAML_PATH", str(path))
    ctx = FakePluginContext()
    load_plugin("hermes-smd-lanes").register(ctx)
    return set(ctx.tools)


def test_a_seat_with_no_limit_is_offered_neither_and_one_with_a_limit_both(monkeypatch, tmp_path):
    without = _offered(monkeypatch, tmp_path, ["drafting", "demand"], None)
    assert SUBMIT in without and not {READ, APPROVE} & without
    assert _offered(monkeypatch, tmp_path, ["drafting", "demand"], LIMIT) == without | {
        READ,
        APPROVE,
    }


def test_the_email_is_the_turns_own_whatever_the_model_passes(tools):
    mod, client = tools
    _email(text="take it to 1.3k")
    mod.drafting_cost_approve({**YES, "message_ref": "<another@x>", "requester": "x@else.example"})
    assert client.sent == [{"action": "drafting_usage_approve", "message_ref": IMID, **YES}]
    for _description, schema, _handler in mod.TOOLS.values():
        assert not {"message_ref", "requester", "sender"} & set(schema["properties"])
        assert schema["additionalProperties"] is False and "asks_more" in schema["required"]


def test_a_turn_no_email_opened_asks_the_broker_nothing(tools):
    mod, client = tools
    out = json.loads(mod.drafting_usage({"asks_more": False}))
    assert (out["reply_sent"], out["instruction"]) == (False, mod.NOT_SENT) and client.sent == []


@pytest.mark.parametrize(
    "outcome", ["answered", "approved", "nothing_changes", "not_a_yes", "not_an_administrator"]
)
@pytest.mark.parametrize("more", [False, True])
def test_a_sent_reply_ends_the_email_only_when_it_asks_nothing_else(tools, outcome, more):
    mod, client = tools
    _email()
    client.answer = {"ok": True, "outcome": outcome, "sent": True}
    out = json.loads(mod.drafting_cost_approve({**YES, "asks_more": more}))
    assert out["reply_sent"] is True
    assert out["instruction"] == (mod.ANSWERED_IN_PART if more else mod.ANSWERED)
    assert answered_messages.answered(GRAPH_ID) is not more


@pytest.mark.parametrize(
    "answer",
    [
        {"ok": True, "outcome": "limit_unread", "sent": False},
        {"ok": True, "outcome": "no_limit", "sent": False},
        {"ok": True, "outcome": "email_not_found", "sent": False},
        # Approved, and the mailbox refused the reply: the person has been told nothing.
        {"ok": True, "outcome": "approved", "sent": False, "reason": "$1,300 could not be sent"},
        JobsBrokerError("broker socket error: timed out"),
    ],
)
def test_an_unsent_answer_gives_no_figure_and_hands_the_question_on(tools, answer):
    mod, client = tools
    _email()
    client.answer = answer
    raw = mod.drafting_cost_approve(YES)
    assert json.loads(raw)["instruction"] == mod.NOT_SENT and LOOK_INTO in mod.NOT_SENT
    assert "1,300" not in raw and not answered_messages.answered(GRAPH_ID)


def test_words_that_are_not_theirs_may_be_copied_again(tools):
    mod, client = tools
    _email()
    client.answer = {"ok": True, "outcome": "not_their_words", "sent": False, "reason": "x"}
    assert json.loads(mod.drafting_cost_approve(YES))["instruction"] == mod.COPY_AGAIN


def test_the_read_is_a_read_and_the_approval_a_write_for_the_firm():
    from shared.own_state_writes import acts_for_the_firm

    assert classify_tool(READ).action_class is ActionClass.READ
    assert classify_tool(APPROVE).action_class is ActionClass.INTERNAL_WRITE
    assert acts_for_the_firm(APPROVE) and not acts_for_the_firm(READ)


# --- the email that asks about cost and for something else -----------------------------------------------------------


@pytest.mark.parametrize("cost_first", [True, False], ids=["cost_first", "work_first"])
def test_a_document_asked_for_in_the_same_email_still_goes(relay_mod, broker, tools, cost_first):  # noqa: F811
    """The seat refuses neither call, in either order, whether or not the workspace already has the email."""
    hooks, (mod, _client) = relay_mod[0], tools
    origin = _turn("s-mixed")

    def cost():
        assert _calls(hooks, "s-mixed", READ, args={"asks_more": True}) == [None]
        mod._ask("drafting_usage_read", {"asks_more": True}, "s-mixed")

    def work():
        assert _calls(hooks, "s-mixed", SUBMIT) == [None]
        whole_email.note_handed(origin)

    for step in (cost, work) if cost_first else (work, cost):
        step()
    assert whole_email.with_workspace(origin.message_id)


@pytest.mark.parametrize(
    ("binding", "handed"),
    [
        ("message:<m1@firm.example>", []),
        ("drafting_usage:<m1@firm.example>", ["<m1@firm.example>"]),
    ],
    ids=["asks_nothing_else", "asks_more"],
)
def test_the_no_reply_check_hands_on_only_what_is_still_owed(seat, binding, handed):  # noqa: F811
    """The turn ends with nothing else said. FALSIFIER: count the reply about cost as the email's answer, and the
    rest of a mixed email reaches nobody."""
    seat.mail("m1")
    seat.audit(
        "CONFIRM_SEND_DISPATCHED",
        verb="msgraph_reply_bound",
        outcome="sent",
        in_reply_to="m1",
        reply_binding=binding,
    )
    seat.end_turn("m1", TEXT)
    assert seat.check(timedelta(minutes=31)) == handed
