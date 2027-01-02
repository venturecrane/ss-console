"""A drafting task's completion reply is sent by the seat, in the broker's words
(hermes-smd-reply/task_reply.py), and anything short of a sent reply alerts SMD.

THE INCIDENT (A&P, 2026-11-05, discovery_set). The task filed its documents. The
completion turn wrote its own reply instead of the broker's delivery wording;
the identifier check refused it twice, the content check held three drafts,
none reached the attorney's thread, and no alert fired. The attorney heard
nothing until SMD sent a reply by hand.

FALSIFIER: on the parent commit there is no ``task_reply`` module, the relay
sends the model's own words for a drafting binding, and a turn that drafted
nothing sends nothing and alerts nobody, so every test here fails.
"""

from __future__ import annotations

import json

import pytest

from shared.workspace_broker import BrokerError
from tests.conftest import load_plugin
from tests.test_reply_binding import (  # noqa: F401 - the autouse cleaner
    _SEAT_YAML,
    ADMIN,
    GRAPH_ID,
    TASK,
    WAKE,
    _bind,
    _clean,
    _draft,
    _drafting_wake,
    _FakeD1,
    _wake,
)

WORDS = (
    'The propounded discovery for matter 900201 is filed in the matter: "RFPD Set One.docx". '
    "Nothing has been sent to anyone outside the firm."
)
OWN = "Your discovery for matter 900201 is done and was served 11/04/2026."


class _Broker:
    def __init__(self) -> None:
        self.verdict: dict = {
            "ok": True,
            "bound": True,
            "sender": ADMIN,
            "graph_message_id": GRAPH_ID,
            "mode": "reply",
            "fixed_wording": [WORDS],
        }
        self.fail_send: Exception | None = None
        self.binds: list[dict] = []
        self.sends: list[dict] = []

    def bind_reply(self, req):
        self.binds.append(req)
        return dict(self.verdict)

    def send_bound_reply(self, req, comment, *, html="", session_id="", matter_ref=None):
        if self.fail_send is not None:
            raise self.fail_send
        self.sends.append({"binding": req, "comment": comment, "session_id": session_id})
        # After one send the broker's claim refuses any other.
        self.verdict = {
            "ok": True,
            "bound": False,
            "code": "already_replied",
            "reason": "drafting job has already had its reply for this outcome",
        }
        return "<sent@firm.example>"


@pytest.fixture
def seat(monkeypatch, tmp_path):
    mod = load_plugin("hermes-smd-reply")
    d1, broker = _FakeD1(), _Broker()
    yaml_path = tmp_path / "customer.yaml"
    yaml_path.write_text(_SEAT_YAML.format(adapter="msgraph"))
    monkeypatch.setattr(mod, "_INFRA_READY", True, raising=False)
    monkeypatch.setattr(mod, "_CUSTOMER_SLUG", "acme", raising=False)
    monkeypatch.setattr(mod, "_D1_CLIENT", d1, raising=False)
    monkeypatch.setattr(mod, "_LIMITER", mod.relay.RateLimiter(), raising=False)
    monkeypatch.setattr(mod, "_REPLIED", mod.relay.RepliedOnce(), raising=False)
    monkeypatch.setattr(mod, "_DECIDED", mod.relay.DecidedOnce(), raising=False)
    monkeypatch.setattr(mod, "_YAML_PATH", yaml_path, raising=False)
    monkeypatch.setattr(mod, "_JOB_REPLIES", mod.task_reply.TaskReplies(), raising=False)
    monkeypatch.setattr(mod.msgraph_broker, "bind_reply", broker.bind_reply)
    monkeypatch.setattr(mod.msgraph_broker, "send_bound_reply", broker.send_bound_reply)
    return mod, d1, broker


def _rows(d1, action: str) -> list[dict]:
    return [m for a, m in d1.events() if a == action]


def _alerts(d1) -> list[dict]:
    return [
        m
        for m in _rows(d1, "REPLY_FAILED")
        if str(m.get("reason", "")).startswith("job_reply_undelivered")
    ]


def test_the_models_own_words_are_never_sent_the_brokers_are(seat) -> None:
    mod, d1, broker = seat
    _drafting_wake(mod)
    assert _bind(mod, {"task_id": TASK})["bound"] is True
    _draft(mod, [ADMIN], body=OWN)
    assert [s["comment"] for s in broker.sends] == [WORDS]
    assert broker.sends[0]["binding"] == {"kind": "drafting_task", "task_id": TASK}
    sent = _rows(d1, "REPLY_SENT")
    assert (
        len(sent) == 1
        and sent[0]["seat_delivered_task"] == TASK
        and sent[0]["in_reply_to"] == GRAPH_ID
    )
    # The end of the turn finds the reply sent and sends nothing more.
    mod.on_turn_end(session_id=WAKE)
    assert len(broker.sends) == 1 and not _alerts(d1)


def test_a_turn_that_drafted_nothing_still_gets_the_reply_out(seat) -> None:
    """The 11-05 shape: every draft the model made was refused before the relay."""
    mod, d1, broker = seat
    _drafting_wake(mod)
    mod.on_turn_end(session_id=WAKE)
    assert broker.binds == [{"kind": "drafting_task", "task_id": TASK}]
    assert [s["comment"] for s in broker.sends] == [WORDS]
    assert not _alerts(d1)


def test_both_end_of_turn_hooks_send_it_once(seat) -> None:
    mod, _d1, broker = seat
    _drafting_wake(mod)
    mod.on_post_llm_call(session_id=WAKE, assistant_response="Done.")
    mod.on_turn_end(session_id=WAKE)
    assert len(broker.sends) == 1


def test_a_tasks_later_wake_sends_its_own_reply(seat) -> None:
    """A&P 299003 (November): the task's failure wake settled the in-process
    guard on the task id, so its delivery wake an hour later (a new session, in
    the same gateway process) sent nothing until a restart. The guard is per
    turn; the broker's durable claim is the once-only rule across wakes."""
    mod, _d1, broker = seat
    _drafting_wake(mod)
    mod.on_turn_end(session_id=WAKE)
    assert len(broker.sends) == 1
    # The broker owes this task a new reply (its next outcome).
    broker.verdict = {**broker.verdict, "bound": True, "fixed_wording": [WORDS], "code": None}
    broker.verdict.pop("reason", None)
    _drafting_wake(mod, session="wake-2")
    mod.on_turn_end(session_id="wake-2")
    assert len(broker.sends) == 2 and broker.sends[1]["session_id"] == "wake-2"


def test_a_failed_send_alerts_smd_with_the_task(seat) -> None:
    mod, d1, broker = seat
    broker.fail_send = BrokerError("fixed_wording: nothing was sent", code="FixedWordingRefused")
    _drafting_wake(mod)
    mod.on_turn_end(session_id=WAKE)
    assert broker.sends == []
    (alert,) = _alerts(d1)
    assert alert["wake_kind"] == "drafting_task" and alert["wake_task_id"] == TASK
    assert alert["message_id"] == GRAPH_ID


@pytest.mark.parametrize(
    "verdict",
    [
        {"ok": True, "bound": False, "reason": "the sender is no longer on the reply roster"},
        {"ok": True, "bound": True, "sender": ADMIN, "graph_message_id": GRAPH_ID},
        {
            "ok": True,
            "bound": True,
            "sender": ADMIN,
            "graph_message_id": GRAPH_ID,
            "fixed_wording": ["a", "b"],
        },
    ],
    ids=["bind_refused", "no_words", "two_words"],
)
def test_no_reply_the_seat_can_send_alerts_smd(seat, verdict) -> None:
    mod, d1, broker = seat
    broker.verdict = verdict
    _drafting_wake(mod)
    mod.on_turn_end(session_id=WAKE)
    assert broker.sends == []
    (alert,) = _alerts(d1)
    assert alert["wake_task_id"] == TASK


def test_a_broker_that_cannot_be_reached_alerts_smd(seat, monkeypatch) -> None:
    mod, d1, broker = seat

    def down(_req):
        raise mod.msgraph_broker.MsGraphBrokerUnavailable("broker unreachable")

    monkeypatch.setattr(mod.msgraph_broker, "bind_reply", down)
    _drafting_wake(mod)
    mod.on_turn_end(session_id=WAKE)
    assert broker.sends == [] and len(_alerts(d1)) == 1


@pytest.mark.parametrize("code", ["already_replied", "job_failed", "job_held"])
def test_a_reply_already_sent_or_a_failed_task_is_not_a_new_alert(seat, code) -> None:
    """Already sent is the success; a failed or held task is SMD's through its
    own ``job_stopped`` alert, and the firm is told nothing (2026-11-06).
    FALSIFIER for ``job_held``: on the parent commit it writes a REPLY_FAILED row."""
    mod, d1, broker = seat
    broker.verdict = {"ok": True, "bound": False, "code": code, "reason": "refused"}
    _drafting_wake(mod)
    mod.on_turn_end(session_id=WAKE)
    assert broker.sends == [] and not _alerts(d1)


def test_a_demand_wake_is_untouched(seat) -> None:
    mod, d1, broker = seat
    _wake(mod)
    mod.on_turn_end(session_id=WAKE)
    assert broker.binds == [] and broker.sends == [] and not _alerts(d1)


def test_the_heartbeat_names_the_undelivered_task_reply() -> None:
    from core.caretaker import heartbeat

    assert heartbeat._reply_code("REPLY_FAILED", "job_reply_undelivered: the send failed") == (
        "reply_failed:job_reply_undelivered"
    )


def test_the_alert_row_carries_no_body(seat) -> None:
    mod, d1, broker = seat
    broker.fail_send = BrokerError("refused", code="FixedWordingRefused")
    _drafting_wake(mod)
    mod.on_turn_end(session_id=WAKE)
    assert WORDS not in json.dumps(_alerts(d1))


def test_a_chronology_redo_is_sent_by_the_seat_and_an_ordinary_chronology_is_not() -> None:
    """A chronology REDO's reply is one fixed sentence the seat
    sends in code (ss-console ``reply_text.code_sent``); any other chronology
    task's reply stays the model's. A row read that fails counts as owed only
    for a wake that said it is a redo.
    FALSIFIER: without the row check ``owed`` returns None for every medchron wake."""
    mod = load_plugin("hermes-smd-reply")
    owed = mod.task_reply.owed
    wake = ("medchron_task", "01M8TBR8000000000000000000")
    assert owed(wake, False, lambda _w: True) == wake
    assert owed(wake, False, lambda _w: False) is None
    assert owed(wake, True, lambda _w: True) is None
    assert owed(wake, False) is None

    def unreadable(_w):
        raise BrokerError("down", code="x")

    # An ordinary chronology's reply stays the model's when the row cannot be
    # read (the failure is paged); a wake that said "Redo: yes." is still owed.
    assert owed(wake, False, unreadable) is None
    assert owed(wake, False, unreadable, True) == wake
    assert owed(("drafting_task", wake[1]), False) == ("drafting_task", wake[1])


def test_a_failed_row_read_is_paged(monkeypatch) -> None:
    import sys
    import types

    mod = load_plugin("hermes-smd-reply")
    pages: list[tuple[str, str]] = []

    class _Scope:
        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def set_tag(self, *_a):
            return None

        def set_extra(self, *_a):
            return None

    fake = types.SimpleNamespace(
        new_scope=_Scope, capture_message=lambda msg, level="": pages.append((msg, level))
    )
    monkeypatch.setitem(sys.modules, "sentry_sdk", fake)

    def unreadable(_w):
        raise BrokerError("down", code="x")

    mod.task_reply.owed(("medchron_task", "01M8TBR8000000000000000000"), False, unreadable)
    assert pages == [(mod.task_reply.ROW_UNREAD, "error")]


def test_a_chronology_wake_says_whether_it_is_a_redo() -> None:
    from shared.turn_sources import HANDOFF_SENDER, TurnSources

    src = TurnSources()
    jid = "01M8TBR8000000000000000000"
    src.note(
        "s1",
        HANDOFF_SENDER,
        f"Run the skill's DELIVER mode for chronology task {jid}.\nRedo: yes.\n",
    )
    src.note("s2", HANDOFF_SENDER, f"Run the skill's DELIVER mode for chronology task {jid}.\n")
    assert src.redo("s1") is True
    assert src.redo("s2") is False


def test_the_seat_reads_whether_a_chronology_task_is_a_redo(monkeypatch) -> None:
    from shared import workspace_broker

    mod = load_plugin("hermes-smd-reply")
    asked: list[dict] = []
    rows = {"R": {"redo_of": "OLD"}, "P": {}}

    def request(payload, **_kw):
        asked.append(payload)
        return {"ok": True, "job": rows[payload["task_id"]]}

    monkeypatch.setattr(workspace_broker, "request", request)
    assert mod.task_reply.redo_row(("medchron_task", "R")) is True
    assert mod.task_reply.redo_row(("medchron_task", "P")) is False
    assert asked[0] == {"action": "medchron_task_status", "task_id": "R"}


def test_a_chronology_the_work_runner_delivered_is_code_sent(monkeypatch) -> None:
    """The broker marks the workspace's delivery ``reply_in_code``
    (ss-console ``medchron_take.reply_in_code``); its reply is the broker's
    words, new or update. FALSIFIER: reading ``redo_of`` alone sends the
    model's words for it. A truthy non-True value is not the broker's mark."""
    from shared import workspace_broker

    mod = load_plugin("hermes-smd-reply")
    rows = {"W": {"reply_in_code": True}, "O": {}, "X": {"reply_in_code": "yes"}}
    monkeypatch.setattr(
        workspace_broker,
        "request",
        lambda payload, **_kw: {"ok": True, "job": rows[payload["task_id"]]},
    )
    assert mod.task_reply.redo_row(("medchron_task", "W")) is True
    assert mod.task_reply.redo_row(("medchron_task", "O")) is False
    assert mod.task_reply.redo_row(("medchron_task", "X")) is False


def _redo_wake(mod, redo_line: bool = True) -> None:
    mod.on_pre_llm_call(
        session_id=WAKE,
        sender_id="webhook:handoff",
        user_message=(
            f"Run the medical-chronology skill's DELIVER mode for chronology task {TASK}.\n"
            + ("Redo: yes.\n" if redo_line else "")
        ),
    )


def test_a_redo_wakes_draft_is_replaced_by_the_brokers_words(seat, monkeypatch) -> None:
    """Step (0c) decides with ``task_reply.owed``: a chronology redo's own
    draft is never sent, the broker's words go instead.
    FALSIFIER: checking CODE_SENT_KINDS only lets the redo's draft through."""
    mod, d1, broker = seat
    monkeypatch.setattr(mod.task_reply, "redo_row", lambda _w: True)
    _redo_wake(mod)
    assert _bind(mod, {"task_id": TASK})["bound"] is True
    _draft(mod, [ADMIN], body=OWN)
    assert [s["comment"] for s in broker.sends] == [WORDS]
    assert broker.sends[0]["binding"] == {"kind": "medchron_task", "task_id": TASK}
    mod.on_turn_end(session_id=WAKE)
    assert len(broker.sends) == 1 and not _alerts(d1)


def test_the_work_runners_chronology_wake_sends_the_brokers_words_once_never_the_models(
    seat, monkeypatch
) -> None:
    """A chronology delivered from the firm's workspace, read through
    the broker's own status answer (``reply_in_code``), not a patched
    ``redo_row``. The model's draft is replaced by the broker's words, the
    turn's end sends nothing more, and a second wake for the same delivery
    sends nothing (the broker's claim refuses it). FALSIFIER: drop the
    ``reply_in_code`` read in ``redo_row`` and the model's words go out."""
    from shared import workspace_broker

    mod, d1, broker = seat
    monkeypatch.setattr(
        workspace_broker,
        "request",
        lambda payload, **_kw: {"ok": True, "job": {"state": "delivered", "reply_in_code": True}},
    )
    _redo_wake(mod, redo_line=False)
    assert _bind(mod, {"task_id": TASK})["bound"] is True
    _draft(mod, [ADMIN], body=OWN)
    assert [s["comment"] for s in broker.sends] == [WORDS]
    mod.on_turn_end(session_id=WAKE)
    mod.binding.TURN_SOURCES._reset_for_tests()
    _redo_wake(mod, redo_line=False)
    mod.on_turn_end(session_id=WAKE)
    assert [s["comment"] for s in broker.sends] == [WORDS] and not _alerts(d1)


def test_an_old_route_chronology_wake_keeps_the_models_reply(seat, monkeypatch) -> None:
    from shared import workspace_broker

    mod, _d1, broker = seat
    monkeypatch.setattr(
        workspace_broker,
        "request",
        lambda payload, **_kw: {"ok": True, "job": {"state": "delivered"}},
    )
    _redo_wake(mod, redo_line=False)
    mod.on_turn_end(session_id=WAKE)
    assert broker.sends == []  # nothing in code: the model's own turn answers, as today


def test_an_ordinary_chronology_is_the_models_when_the_row_cannot_be_read(
    seat, monkeypatch
) -> None:
    mod, _d1, broker = seat

    def unreadable(_w):
        raise BrokerError("down", code="x")

    monkeypatch.setattr(mod.task_reply, "redo_row", unreadable)
    _redo_wake(mod, redo_line=False)
    mod.on_turn_end(session_id=WAKE)
    assert broker.sends == []
    # The same wake that said it is a redo is still owed its reply.
    mod.binding.TURN_SOURCES._reset_for_tests()
    _redo_wake(mod)
    mod.on_turn_end(session_id=WAKE)
    assert [s["comment"] for s in broker.sends] == [WORDS]
