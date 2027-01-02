"""The "set up our ..." tool (hermes-smd-tasks/library_setup.py): who asked comes
from the verified email, never the model; the model gives only the kind and an
attorney's name; a dark answer carries nothing to say; a live one carries the
broker's sentence as given. Made-up firm."""

from __future__ import annotations

import json

import pytest
from core.gatekeeper import inbound_bodies

from shared import reply_reader
from shared.action_classes import ActionClass, classify_tool
from tests.test_drafting_tools import ADMIN, IMID, _clear, _email

TASK = "01J0000000000000000000000Y"


class _Client:
    def __init__(self, answer: dict) -> None:
        self.answer = answer
        self.envelopes: list[dict] = []

    def library_setup_submit(self, envelope):
        self.envelopes.append(envelope)
        return self.answer


@pytest.fixture
def setup(monkeypatch):
    from tests.conftest import load_plugin

    mod = load_plugin("hermes-smd-tasks").library_setup
    holder: dict = {}

    def make(answer: dict) -> _Client:
        client = _Client(answer)
        holder["client"] = client
        return client

    monkeypatch.setattr(mod, "TasksBrokerClient", lambda: holder["client"])
    _clear()
    yield mod, make
    _clear()


def test_who_asked_comes_from_the_email_and_the_model_gives_only_kind_and_attorney(setup):
    mod, make = setup
    client = make({"ok": True, "accepted": True, "task_id": TASK, "live": False})
    _email("Admin here: set up our memos, please.")
    out = json.loads(
        mod.library_setup_submit(
            {"kind": "memo", "attorney": "  Blair   Sample ", "requested_by": "x@y.z"}
        )
    )
    assert out == {"accepted": True, "task_id": TASK, "live": False}
    env = client.envelopes[0]
    assert set(env) == {"kind", "attorney", "requested_by", "request_ref", "request_text"}
    assert (env["requested_by"], env["request_ref"], env["attorney"]) == (
        ADMIN,
        IMID,
        "Blair Sample",
    )
    assert env["request_text"].startswith("Admin here")


def test_the_document_library_and_a_pointer_travel_and_who_asked_still_comes_from_the_email(setup):
    mod, make = setup
    client = make({"ok": True, "accepted": True, "task_id": TASK, "live": False})
    _email("Set up our memos from matter 2024-0113.")
    mod.library_setup_submit({"kind": "memo", "matter": " 2024-0113 ", "requested_by": "x@y.z"})
    mod.library_setup_submit({"kind": "library"})
    pointed, whole = client.envelopes
    assert pointed["matter"] == "2024-0113" and pointed["requested_by"] == ADMIN
    assert whole["kind"] == "library" and "matter" not in whole and "document" not in whole


def test_live_the_broker_sentence_is_passed_as_given(setup):
    mod, make = setup
    make(
        {
            "ok": True,
            "accepted": True,
            "task_id": TASK,
            "live": True,
            "say": "the broker's own sentence",
        }
    )
    _email()
    out = json.loads(mod.library_setup_submit({"kind": "mediation_brief"}))
    assert out["live"] is True and out["say"] == "the broker's own sentence"


def test_dark_there_is_nothing_to_say_even_if_the_broker_sent_one(setup):
    mod, make = setup
    make({"ok": True, "accepted": True, "task_id": TASK, "live": False, "say": "never relayed"})
    _email()
    assert "say" not in json.loads(mod.library_setup_submit({"kind": "memo"}))


def test_a_refusal_is_relayed_as_the_broker_gave_it(setup):
    mod, make = setup
    make({"ok": True, "accepted": False, "reason": "the broker's refusal"})
    _email()
    assert json.loads(mod.library_setup_submit({"kind": "memo"})) == {
        "accepted": False,
        "reason": "the broker's refusal",
    }


def test_a_turn_no_email_opened_queues_nothing(setup):
    mod, make = setup
    client = make({"accepted": True})
    out = json.loads(mod.library_setup_submit({"kind": "memo"}))
    assert out["accepted"] is False and client.envelopes == []


def test_the_schema_has_no_requester_field_and_the_tool_is_an_internal_write(setup):
    mod, _ = setup
    schema = mod.TOOLS["library_setup_submit"][1]
    assert set(schema["properties"]) == {"kind", "attorney", "matter", "document"}
    assert schema["required"] == ["kind"]
    assert schema["properties"]["kind"]["enum"] == [
        "discovery_set",
        "discovery_response",
        "mediation_brief",
        "memo",
        "depo_outline",
        "library",
    ]
    assert classify_tool("library_setup_submit").action_class is ActionClass.INTERNAL_WRITE


def test_the_fake_clients_methods_are_the_real_clients():
    """The fakes below stand in for ``TasksBrokerClient``: a method they have and
    it lacks would pass here and raise on a seat (the 2026-11-07 lesson)."""
    import inspect

    from shared.tasks_client import TasksBrokerClient

    for name in ("library_setup_submit", "library_setup_choose"):
        real = inspect.signature(getattr(TasksBrokerClient, name))
        assert list(real.parameters) == ["self", "envelope"], (name, real)


MEMO = {
    "id": "memo",
    "kind": "library_kind",
    "text": "Memos: which should we use?",
    "allowed": ["1"],
}
OLD, NEW = "list-1", "list-2"


class _ChooseClient:
    """The broker's two answers: the open lists, then what was recorded."""

    def __init__(self, first: dict, then: dict) -> None:
        self.answers = [first, then]
        self.envelopes: list[dict] = []

    def library_setup_choose(self, envelope):
        self.envelopes.append(envelope)
        return self.answers[len(self.envelopes) - 1]


@pytest.fixture
def choose(monkeypatch):
    """``run(first, then, answers)``: the tool's answer and the client. The reader is a stub: ``answers`` is
    ``{kind: answer}``, resting on the email's first line (None: unread), and what it was asked is kept."""
    from tests.conftest import load_plugin

    mod = load_plugin("hermes-smd-tasks").library_setup

    def run(first: dict, then: dict | None = None, answers: dict | None = None):
        client = _ChooseClient(first, then or {})
        client.read = []

        def read(items, body, *, message_id=""):
            client.read.append((items, body, message_id))
            own = tuple(body.splitlines())
            if answers is None:
                return reply_reader.Reading(own=own, unread=True)
            return reply_reader.Reading({k: (a, (1,)) for k, a in answers.items()}, own)

        monkeypatch.setattr(mod, "TasksBrokerClient", lambda: client)
        monkeypatch.setattr(mod.reply_reader, "read", read)
        return json.loads(mod.library_setup_choose({"kind": "memo", "choice": 1})), client

    _clear()
    yield run
    _clear()


def _open(**lists: str) -> dict:
    asked = [{**MEMO, "id": kind, "list": ref} for kind, ref in lists.items()]
    return {"ok": True, "accepted": False, "asked": asked}


def test_the_email_is_read_against_the_open_lists_and_never_the_agents_word(choose):
    _email("2 please\nDana")
    then = {
        "ok": True,
        "accepted": True,
        "task_id": TASK,
        "live": True,
        "say": "the broker's words",
    }
    out, client = choose(_open(memo=NEW), then, {"memo": "2"})
    assert out == {"accepted": True, "task_id": TASK, "live": True, "say": "the broker's words"}
    who = {"requested_by": ADMIN, "request_ref": IMID}
    answers = {"memo": {"answer": "2", "said": ["2 please"], "list": NEW}}
    assert client.envelopes == [who, {**who, "reply_text": "2 please\nDana", "answers": answers}]
    assert client.read == [([MEMO], "2 please\nDana", "AAMkGRAPH=")]


def test_the_whole_email_is_read_when_it_is_at_hand(choose):
    _email("See below")
    inbound_bodies.note("AAMkGRAPH=", "See below\n> Memos\nuse 1")
    try:
        _, client = choose(_open(memo=NEW), {}, {"memo": "1"})
    finally:
        inbound_bodies._reset_for_tests()
    assert client.read[0][1] == "See below\n> Memos\nuse 1"


def test_every_open_list_is_read_in_one_call_and_each_answer_names_its_own_list(choose):
    _email("a line")
    readings = {"memo": "1", "brief": "unclear"}
    _, client = choose(_open(brief=OLD, memo=NEW), {}, readings)
    assert [[i["id"] for i in items] for items, _, _ in client.read] == [["brief", "memo"]]
    sent = client.envelopes[1]["answers"]
    assert {k: (a["answer"], a["list"]) for k, a in sent.items()} == {
        "brief": ("unclear", OLD),
        "memo": ("1", NEW),
    }


def test_an_email_that_could_not_be_read_is_sent_on_as_unread_for_every_list(choose):
    _email("a line")
    _, client = choose(_open(brief=OLD, memo=NEW), {}, None)
    assert {a["answer"] for a in client.envelopes[1]["answers"].values()} == {"unread"}


@pytest.mark.parametrize(
    "resp,told",
    [
        ({"accepted": False, "live": False}, {"accepted": False, "live": False}),
        ({"accepted": False}, {"accepted": False, "live": True}),
        (
            {"accepted": False, "reason": "the broker's refusal", "reason_key": "refused_chosen"},
            {"accepted": False, "live": True, "reason": "the broker's refusal"},
        ),
    ],
)
def test_with_no_open_list_nothing_is_read_and_the_brokers_answer_is_relayed(choose, resp, told):
    _email("1 and 2")
    out, client = choose({"ok": True, **resp})
    assert out == told and client.read == [] and len(client.envelopes) == 1
    assert classify_tool("library_setup_choose").action_class is ActionClass.INTERNAL_WRITE


def test_a_document_they_named_goes_back_to_the_turn_with_their_words(choose):
    _email("the one on 2023-0777")
    point = [{"kind": "memo", "attorney": None, "said": ["the one on 2023-0777"]}]
    then = {"accepted": False, "live": True, "job_ids": [], "point": point}
    out, _ = choose(_open(memo=NEW), then, {"memo": "point"})
    assert out == {"accepted": False, "live": True, "point": point}


def test_a_turn_no_email_opened_chooses_nothing(choose):
    out, client = choose(_open(memo=NEW))
    assert out["accepted"] is False and client.envelopes == []


def test_the_agent_is_never_told_to_ask_the_firm_a_question():
    from tests.conftest import load_plugin

    told, *_ = load_plugin("hermes-smd-tasks").library_setup.TOOLS["library_setup_choose"]
    assert "ask which" not in told and "could not tell which document they mean" in told
