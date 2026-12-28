"""A person says a deadline-digest line is done, and the task closes in Smokeball.

What each answer does, with the reading itself given by a stub (the meaning of the
words is measured by ``tests/reply_reader/cases.json``):

* done, on a line the digest raised as closable, writes ``approved`` under the
  replier's authored name, queues exactly that task's write, and the confirmation
  names what closed;
* in hand only quiets the item;
* done on a date, a group, or an unraised task quiets it and says why in words; a
  replier with no authored name closes nothing;
* hold, unclear and not an answer write nothing, and so does a reply nobody could read;
* the first call writes every ack and approval; the second call only renders;
* ``reply_verdicts`` sends a digest thread here even though it now also holds
  casework raises, so "got it" can never close.
"""

from __future__ import annotations

import json

import pytest

from shared import casework_acts, casework_ledger, inbound, sent_lines
from shared.casework_acts import CASEWORK_ACTS
from tests.conftest import load_plugin

SESSION = "sess-digest-reply-1"
THREAD = "thread-digest-1001"
REF = "e" * 32
ADDRESS = "scott@firm.example"
NAME = "Scott Durgan"
MATTER = "m-105"
TASK = "t-exhibits"
TASK2 = "t-letter"
EVENT = "ev-fsc"
CW_KEY = casework_ledger.item_key(matter_id=MATTER, kind="task", source_id=TASK)
CW_KEY2 = casework_ledger.item_key(matter_id=MATTER, kind="task", source_id=TASK2)

LABELS = {
    1: "2026-PI-105 Okafor: Update exhibit list with Grand Valley incident photos, due Sep 18, 2026",
    2: "2026-PI-105 Okafor: Final Status Conference, Fri Oct 2, 2026",
    3: "2026-PI-101 Chen: 2 more open items",
    4: "2026-PI-105 Okafor: Send preservation letter, due Sep 20, 2026",
}


def _fired(key: str, n: int, matter: str = MATTER, token: str | None = "derived") -> dict:
    return {
        "v": 2,
        "ts": "2026-10-01T14:00:01Z",
        "id": f"id-{key}-{n}",
        "skill": "deadline-miss-escalator",
        "matter_id": matter,
        "item_key": key,
        "event": "fired",
        "attempt": 1,
        "token": f"ACK-{key.upper()[:6]}" if token == "derived" else token,
        "session_id": "cron_deadline-miss-escalator_20261001_070000",
        "thread_ref": THREAD,
        "dispatch_ref": REF,
        "n": n,
        "snooze_days": 7,
    }


def _digest_rows() -> list[dict]:
    """1: a task with a raise; 2: a date; 3: a group of two; 4: a task with no raise."""
    return [
        _fired("aaaaaa", 1),
        _fired("bbbbbb", 2),
        _fired("cccccc", 3, matter="m-101"),
        _fired("dddddd", 3, matter="m-101", token=None),
        _fired("eeeeee", 4),
    ]


def _complete_raise(n: int = 1, key: str = CW_KEY, task: str = TASK, **payload) -> dict:
    return {
        "v": 1,
        "ts": "2026-10-01T14:00:02Z",
        "id": f"cw-{key}",
        "skill": "deadline-miss-escalator",
        "matter_id": MATTER,
        "kind": "task",
        "source_id": task,
        "item_key": key,
        "event": "proposed",
        "session_id": "cron_deadline-miss-escalator_20261001_070000",
        "n": n,
        "dispatch_ref": REF,
        "thread_ref": THREAD,
        "payload": {
            "action": "complete",
            "class": "at_stake",
            "staff_id": "st-scott",
            "to_staff_id": None,
            "reason": "deadline_digest; owner Scott Durgan",
            "evidence": [],
            **payload,
        },
    }


@pytest.fixture
def env(monkeypatch, tmp_path, reader):
    plugin = load_plugin("hermes-smd-escalation")
    requests: list[dict] = []

    def fake_broker_request(payload):
        requests.append(payload)
        return {"ok": True, "id": f"evt-{len(requests)}"}

    monkeypatch.setattr(plugin, "_broker_request", fake_broker_request)
    monkeypatch.setattr(inbound, "SESSION_INBOUND_ORIGIN", inbound.SessionInboundOrigin())
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    monkeypatch.setenv("SMD_SENT_LINES_DIR", str(tmp_path / "sent_lines"))
    esc = tmp_path / "escalation-ledger.jsonl"
    cw = tmp_path / "casework-ledger.jsonl"
    monkeypatch.setenv("SMD_ESCALATION_LEDGER_PATH", str(esc))
    monkeypatch.setenv("SMD_CASEWORK_LEDGER_PATH", str(cw))
    config = {
        "scope": {"inbound_allow_from": [ADDRESS]},
        "users": [{"email": ADDRESS, "full_name": NAME}],
    }
    real = plugin.CustomerConfig

    class _Config:
        @staticmethod
        def from_volume(*_a, **_k):
            return real(config)

    monkeypatch.setattr(plugin, "CustomerConfig", _Config)
    CASEWORK_ACTS.clear(SESSION)
    outcomes: list[dict] = []
    CASEWORK_ACTS.set_writer(lambda event: outcomes.append(event) or {"ok": True})
    from plugin_hermes_smd_escalation import casework_rules

    casework_rules._REPLIES.pop(SESSION)

    class Env:
        pass

    e = Env()
    e.reader = reader
    e.plugin = plugin
    e.requests = requests
    e.outcomes = outcomes
    e.config = config
    e.write_esc = lambda rows: esc.write_text(
        "".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8"
    )
    e.write_cw = lambda rows: cw.write_text(
        "".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8"
    )
    e.write_esc(_digest_rows())
    e.write_cw([_complete_raise()])
    sent_lines.record(REF, LABELS, {1: "task", 2: "date", 4: "task"})
    yield e
    CASEWORK_ACTS.set_writer(None)
    CASEWORK_ACTS.clear(SESSION)
    casework_rules._REPLIES.pop(SESSION)


def _reply(env, says: dict[int, str] | None, text: str = "their words") -> None:
    env.reader.says = says
    inbound.SESSION_INBOUND_ORIGIN.record(
        SESSION,
        inbound.InboundOrigin(
            sender_address=ADDRESS,
            message_id=f"msg-{SESSION}",
            conversation_id=THREAD,
            reply_text=text,
        ),
    )


def _ack_call(env) -> dict:
    return json.loads(env.plugin._escalation_reply_ack({}, session_id=SESSION))


def _verdicts_call(env) -> dict:
    return json.loads(env.plugin._reply_verdicts({}, session_id=SESSION))


def _rows(env, action: str, event: str | None = None) -> list[dict]:
    return [
        r["event"]
        for r in env.requests
        if r["action"] == action and (event is None or r["event"]["event"] == event)
    ]


def _acked(env) -> list[str]:
    return [e["item_key"] for e in _rows(env, "escalation_event_append", "acked")]


def _land(env) -> None:
    """The queued write runs: the gate replays it and the post-tool hook records it."""
    CASEWORK_ACTS.replay(SESSION, casework_acts.UPDATE_TASK_TOOL, {})
    CASEWORK_ACTS.on_post_tool(casework_acts.UPDATE_TASK_TOOL, SESSION, {"tool_call_id": "t-1"})


# ---------------------------------------------------------------------------
# The close
# ---------------------------------------------------------------------------


def test_done_with_1_approves_the_raised_line_and_queues_exactly_its_write(env):
    _reply(env, {1: "done", 2: "in_hand"})
    out = _ack_call(env)
    assert out["status"] == "writes_queued" and out["writes"] == 1
    [approved] = _rows(env, "casework_event_append", "approved")
    assert approved["item_key"] == CW_KEY and approved["n"] == 1
    assert approved["thread_ref"] == THREAD
    assert approved["decided_by"] == {"name": NAME, "key": approved["decided_by"]["key"]}
    assert approved["source_id"] == TASK and approved["kind"] == "task"
    # The ack for 2 was written on the FIRST call, before any write ran.
    [acked] = _rows(env, "escalation_event_append", "acked")
    assert acked["item_key"] == "bbbbbb" and acked["acked_by"]["name"] == NAME
    # The queued write is the raise's task under the raise's owner; the model's
    # own arguments are replaced.
    replay = CASEWORK_ACTS.replay(SESSION, casework_acts.UPDATE_TASK_TOOL, {"task_id": "whatever"})
    assert replay.refusal is None
    assert replay.act.tool_arguments() == {
        "task_id": TASK,
        "staff_id": "st-scott",
        "is_completed": True,
    }
    CASEWORK_ACTS.on_post_tool(casework_acts.UPDATE_TASK_TOOL, SESSION, {"tool_call_id": "t-1"})
    [completed] = env.outcomes
    assert completed["event"] == "completed" and completed["item_key"] == CW_KEY
    final = _ack_call(env)
    assert final["status"] == "done"
    assert final["confirmation_text"] == (
        "Got it. Closed 1 (2026-PI-105 Okafor: Update exhibit list with Grand Valley incident "
        "photos, due Sep 18, 2026). 2 (2026-PI-105 Okafor: Final Status Conference, Fri Oct 2, "
        "2026) is quiet for 7 days."
    )


def test_the_confirmation_says_whom_the_close_was_recorded_under_when_it_is_not_the_replier(env):
    env.write_cw([_complete_raise(reason="deadline_digest; owner Amy Ng")])
    _reply(env, {1: "done"})
    assert _ack_call(env)["status"] == "writes_queued"
    _land(env)
    text = _ack_call(env)["confirmation_text"]
    assert text.startswith("Got it. Closed 1 (")
    assert "Recorded in Smokeball under Amy Ng." in text


def test_reply_verdicts_sends_a_digest_thread_here_even_with_casework_raises_on_it(env):
    """The routing hole: once digest raises are casework rows, the casework
    path would read "got it" as an approval and close the task."""
    _reply(env, {1: "in_hand"})
    out = _verdicts_call(env)
    assert out["status"] == "done"
    assert _rows(env, "casework_event_append") == []
    [acked] = _rows(env, "escalation_event_append", "acked")
    assert acked["item_key"] == "aaaaaa"


def test_reply_verdicts_runs_the_close_and_its_second_call_renders(env):
    _reply(env, {1: "done"})
    assert _verdicts_call(env)["status"] == "writes_queued"
    _land(env)
    final = _verdicts_call(env)
    assert final["status"] == "done"
    assert final["confirmation_text"].startswith("Got it. Closed 1 (")


def test_a_failed_write_nobody_can_place_is_not_called_unchanged(env):
    """FALSIFIER: call it unchanged and a close that did land is reported as still open."""
    _reply(env, {1: "done"})
    assert _ack_call(env)["status"] == "writes_queued"
    CASEWORK_ACTS.replay(SESSION, casework_acts.UPDATE_TASK_TOOL, {})
    CASEWORK_ACTS.on_post_tool(
        casework_acts.UPDATE_TASK_TOOL, SESSION, {"error": "Smokeball said no"}
    )
    text = _ack_call(env)["confirmation_text"]
    assert text.startswith("Got it. Smokeball did not confirm the change to 1 (")
    assert text.endswith("), so it may still be open.")
    assert "unchanged" not in text


REFUSED = {"result": json.dumps({"error": "Smokeball PUT /tasks/t -> HTTP 400: bad"})}
TIMED_OUT = {"result": json.dumps({"error": "ReadTimeout: timed out"})}


@pytest.fixture
def ledgered(env, monkeypatch, tmp_path):
    """The reply tool and the replay register writing the real ledger, under its own rules."""
    from plugin_hermes_smd_escalation import casework_rules

    path = str(tmp_path / "casework-ledger.jsonl")

    def write(event):
        yes = {"send_witness": lambda _e: True, "audit_witness": lambda _e: True}
        try:
            casework_ledger.validate_append(casework_ledger.read_ledger(path), event, **yes)
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
        casework_ledger.append_line(path, casework_ledger.stamp_event(event))
        return {"ok": True}

    def broker(payload):
        return write(payload["event"]) if payload["action"].startswith("casework") else {"ok": True}

    monkeypatch.setattr(env.plugin, "_broker_request", broker)
    CASEWORK_ACTS.set_writer(write)

    def turn(message: str, outcome: dict | None = None) -> dict:
        """``message`` says line 1 is done; its write, if one is queued, ends in ``outcome``."""
        CASEWORK_ACTS.clear(SESSION)
        env.reader.says = {1: "done"}
        monkeypatch.setattr(inbound, "SESSION_INBOUND_ORIGIN", inbound.SessionInboundOrigin())
        casework_rules._REPLIES.pop(SESSION)
        inbound.SESSION_INBOUND_ORIGIN.record(
            SESSION,
            inbound.InboundOrigin(
                sender_address=ADDRESS,
                message_id=message,
                conversation_id=THREAD,
                reply_text="their words",
            ),
        )
        out = _ack_call(env)
        if out["status"] != "writes_queued" or outcome is None:
            return out
        CASEWORK_ACTS.replay(SESSION, casework_acts.UPDATE_TASK_TOOL, {})
        CASEWORK_ACTS.on_post_tool(casework_acts.UPDATE_TASK_TOOL, SESSION, outcome)
        return _ack_call(env)

    turn.events = lambda: [r["event"] for r in casework_ledger.read_ledger(path)]
    return turn


def test_done_again_after_a_refused_write_writes_again(ledgered):
    """FALSIFIER: take the first yes as the last word and the open task is never closed."""
    first = ledgered("m-1", REFUSED)["confirmation_text"]
    assert first.startswith("Got it. I couldn't update 1 (")
    assert first.endswith("in Smokeball just now, so it is unchanged.")
    text = ledgered("m-2", {"tool_call_id": "t-1"})["confirmation_text"]
    assert text.startswith("Got it. Closed 1 (")
    assert ledgered.events() == ["proposed", "approved", "write_failed", "approved", "completed"]


@pytest.mark.parametrize(
    ("outcome", "says"),
    [
        (TIMED_OUT, "Smokeball did not confirm the change to 1 ("),
        ({"tool_call_id": "t-1"}, "I already had your answer on 1 ("),
    ],
    ids=["unknown", "made"],
)
def test_done_again_never_repeats_a_write_that_landed_or_may_have(ledgered, outcome, says):
    """FALSIFIER: answer both "I already had your answer" and a task that may be open is let go."""
    ledgered("m-1", outcome)
    before = ledgered.events()
    text = ledgered("m-2", outcome)["confirmation_text"]
    assert text.startswith(f"Got it. {says}")
    assert text.endswith("so it may still be open.") == (outcome is TIMED_OUT)
    assert ledgered.events() == before


@pytest.mark.parametrize("outcome", [REFUSED, {"tool_call_id": "t-1"}, None])
def test_the_same_message_twice_writes_once(ledgered, outcome):
    """None: the first copy's write is still open when the second one is read."""
    ledgered("m-1", outcome)
    before = ledgered.events()
    assert ledgered("m-1", {"tool_call_id": "t-2"})["status"] == "done"
    assert ledgered.events() == before


def _approved(raise_row: dict) -> dict:
    return {
        **{k: raise_row[k] for k in ("v", "skill", "matter_id", "kind", "source_id", "item_key")},
        "ts": "2026-10-01T15:00:00Z",
        "id": "cw-approved",
        "event": "approved",
        "n": 1,
        "thread_ref": THREAD,
        "session_id": "sess-earlier",
        "decided_by": {"name": NAME, "key": "k" * 64},
    }


def test_an_already_closed_line_is_not_closed_twice(env):
    raise_row = _complete_raise()
    approved = _approved(raise_row)
    completed = {
        **{k: raise_row[k] for k in ("v", "skill", "matter_id", "kind", "source_id", "item_key")},
        "ts": "2026-10-01T15:00:05Z",
        "id": "cw-completed",
        "event": "completed",
        "session_id": "sess-earlier",
        "tool_call_id": "toolu_earlier",
    }
    env.write_cw([raise_row, approved, completed])
    _reply(env, {1: "done"})
    out = _ack_call(env)
    assert out["status"] == "done"
    assert _rows(env, "casework_event_append") == []
    assert "I already had your answer on 1 (" in out["confirmation_text"]


def test_an_approval_whose_write_never_ran_is_written_on_the_next_done(env):
    """Pilot, 2026-10-01: the Smokeball connector did not come back after a
    restart, so the reply turn that approved line 1 had no update_task to call
    and the authorization stayed open. A second "done with 1" must run that
    write, not answer "I already had your answer" over an open task."""
    raise_row = _complete_raise()
    env.write_cw([raise_row, _approved(raise_row)])
    _reply(env, {1: "done"})
    out = _ack_call(env)
    assert out["status"] == "writes_queued" and out["writes"] == 1
    # No second approval: the open one authorizes this write.
    assert _rows(env, "casework_event_append") == []
    _land(env)
    assert _ack_call(env)["confirmation_text"].startswith("Got it. Closed 1 (")


# ---------------------------------------------------------------------------
# What cannot close, said in words
# ---------------------------------------------------------------------------


def test_a_completion_on_a_date_quiets_it_and_says_it_clears_when_it_passes(env):
    _reply(env, {2: "done"})
    out = _ack_call(env)
    assert out["status"] == "done" and _acked(env) == ["bbbbbb"]
    assert _rows(env, "casework_event_append") == []
    assert out["confirmation_text"] == (
        "Got it. 2 (2026-PI-105 Okafor: Final Status Conference, Fri Oct 2, 2026) is a date; it "
        "clears when it passes. Quiet for 7 days."
    )


def test_a_completion_on_a_group_quiets_the_group_and_says_a_group_cannot_close(env):
    _reply(env, {3: "done"})
    out = _ack_call(env)
    assert _acked(env) == ["cccccc", "dddddd"]
    assert out["confirmation_text"].startswith(
        "Got it. 3 (2026-PI-101 Chen: 2 more open items) covers several items; I can't close a "
        "group from a reply. Quiet for 7 days; close the finished ones in Smokeball."
    )


def test_a_completion_on_a_task_the_send_did_not_raise_quiets_it_and_says_why(env):
    _reply(env, {4: "done"})
    out = _ack_call(env)
    assert _acked(env) == ["eeeeee"]
    assert _rows(env, "casework_event_append") == []
    assert out["confirmation_text"].startswith(
        "Got it. I can't close 4 (2026-PI-105 Okafor: Send preservation letter, due Sep 20, "
        "2026) from here: nobody is set on the matter in Smokeball and I have no staff record "
        "for you. Quiet for 7 days."
    )


def test_a_replier_with_no_authored_name_closes_nothing(env):
    env.config["users"] = []
    _reply(env, {1: "done"})
    out = _ack_call(env)
    assert out["status"] == "done" and _acked(env) == ["aaaaaa"]
    assert _rows(env, "casework_event_append") == []
    assert out["confirmation_text"].startswith(
        "Got it. I have no authored name for you on this seat, so I can't close 1 (2026-PI-105 "
        "Okafor: Update exhibit list with Grand Valley incident photos, due Sep 18, 2026) from a "
        "reply; it is quiet for 7 days."
    )


# ---------------------------------------------------------------------------
# The answers that write nothing
# ---------------------------------------------------------------------------

LINE1 = f"1 ({LABELS[1]})"


@pytest.mark.parametrize(
    ("says", "status", "text"),
    [
        ({1: "hold"}, "done", f"Got it. Leaving {LINE1} as it is."),
        (
            {1: "unclear"},
            "done",
            f"I couldn't tell whether {LINE1} is done, so it is unchanged.",
        ),
        ({}, "not_an_answer", ""),
        (
            None,
            "unread",
            "I couldn't read your answer, so nothing has changed and the list is still open.",
        ),
    ],
)
def test_an_answer_that_is_not_done_or_in_hand_writes_nothing(env, says, status, text):
    _reply(env, says)
    out = _ack_call(env)
    assert (out["status"], out["confirmation_text"]) == (status, text)
    assert env.requests == [] and CASEWORK_ACTS.pending(SESSION) == 0


def test_each_line_is_handled_on_its_own(env):
    """FALSIFIER: hold the whole reply for one unclear line and nothing here is written."""
    _reply(env, {1: "done", 2: "hold", 3: "unclear"})
    assert _ack_call(env)["writes"] == 1
    assert _acked(env) == []
    assert [r["event"] for r in _rows(env, "casework_event_append")] == ["approved"]
    _land(env)
    text = _ack_call(env)["confirmation_text"]
    assert text == (
        f"Got it. Closed {LINE1}. Leaving 2 ({LABELS[2]}) as it is. I couldn't tell whether 3 "
        f"({LABELS[3]}) is done, so it is unchanged."
    )


def test_every_line_done_closes_the_raised_one_and_quiets_the_rest(env):
    _reply(env, dict.fromkeys(LABELS, "done"))
    out = _ack_call(env)
    assert out["status"] == "writes_queued" and out["writes"] == 1
    assert _acked(env) == ["bbbbbb", "cccccc", "dddddd", "eeeeee"]


def test_the_confirmation_seeds_provenance_for_the_labels_it_names(env, monkeypatch):
    from shared import provenance

    seeded: list[str] = []
    monkeypatch.setattr(provenance, "record_read", lambda _s, text: seeded.append(text))
    _reply(env, {2: "done"})
    _ack_call(env)
    assert seeded and LABELS[2] in seeded[0]


def test_no_answer_to_a_list_asks_the_firm_anything(env):
    """FALSIFIER: word one as a question and the turn may not send it: the page that routes the email puts the
    look-into sentence in its place, and SMD is paged for a reply the person could have answered."""
    from shared.firm_question import question_in

    for says in ({1: "in_hand"}, {1: "hold"}, {1: "unclear"}, {1: "unclear", 2: "unclear"}, None):
        _reply(env, says)
        said = _ack_call(env)["confirmation_text"]
        assert said and "?" not in said and question_in(said) == "", (says, said)


# ---------------------------------------------------------------------------
# What the reader is asked
# ---------------------------------------------------------------------------


def test_the_reader_is_asked_about_each_line_as_it_was_sent(env):
    _reply(env, {1: "in_hand"}, "got it on 1")
    _ack_call(env)
    [asked] = env.reader.asked
    assert [a["text"] for a in asked] == [f"{n}. {label}" for n, label in LABELS.items()]
    assert asked[0]["allowed"] == ["done", "hold", "in_hand", "unclear", "not_an_answer"]
    assert env.reader.bodies == ["got it on 1"]  # no kept body: their own words


def test_the_whole_message_is_read_when_it_is_still_held(env, monkeypatch):
    """FALSIFIER: read only their own words and an answer typed among our quoted lines loses its line."""
    from shared import inbound_bodies

    monkeypatch.setattr(inbound_bodies, "_BODIES", type(inbound_bodies._BODIES)())
    inbound_bodies.note(f"msg-{SESSION}", "got it\n\n> 1. the line")
    _reply(env, {1: "in_hand"}, "got it")
    _ack_call(env)
    assert env.reader.bodies == ["got it\n\n> 1. the line"]
