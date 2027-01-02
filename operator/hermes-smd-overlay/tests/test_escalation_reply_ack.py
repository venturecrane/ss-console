"""Plain-word replies to a numbered deadline digest (``escalation_reply_ack``).

The contract sentence: a rostered staffer replies "got it on 1" to a digest,
and exactly item 1 gets an ``acked`` ledger row, with a confirmation rendered in
code. The properties pinned here:

* the model supplies NOTHING (empty schema; arguments are ignored);
* the digest is found by THREAD on the verified origin, and what was meant is read
  from the verified message (given here by a stub reader);
* a group number acks every row in its group;
* every refusal is its own status with its own plain statement (or silence);
* ``acked_by`` comes from the verified sender and the firm's authored users.
"""

from __future__ import annotations

import json

import pytest
from core.gatekeeper import inbound

from shared import escalation_ledger
from tests.conftest import load_plugin

SESSION = "sess-reply-1"
THREAD = "thread-digest-0925"
REF = "d" * 32
ADDRESS = "dana@firm.example"
NAME = "Dana Whitfield"


def _raise(
    key: str,
    n: int | None,
    *,
    event: str = "fired",
    thread: str = THREAD,
    ref=REF,
    token: str | None = "derived",
    ts: str = "2026-09-25T14:00:01Z",
    v: int = 2,
) -> dict:
    row = {
        "v": v,
        "ts": ts,
        "id": f"id-{key}-{ts}",
        "skill": "deadline-miss-escalator",
        "matter_id": f"matter-{key}",
        "item_key": key,
        "event": event,
        "attempt": 2 if event == "chased" else 1,
        "token": f"ACK-{key.upper()[:6]}" if token == "derived" else token,
        "session_id": "cron_deadline-miss-escalator_20260925_140000",
    }
    if thread is not None:
        row["thread_ref"] = thread
    if ref is not None:
        row["dispatch_ref"] = ref
    if n is not None:
        row["n"] = n
    return row


def _digest_rows() -> list[dict]:
    """Items 1 and 2 are single rows; item 3 is a per-matter group of two."""
    return [
        _raise("aaaaaa", 1),
        _raise("bbbbbb", 2, event="chased"),
        _raise("cccccc", 3),
        _raise("dddddd", 3, token=None),
    ]


@pytest.fixture
def env(monkeypatch, tmp_path, reader):
    plugin = load_plugin("hermes-smd-escalation")
    requests: list[dict] = []

    def fake_broker_request(payload):
        requests.append(payload)
        return {"ok": True, "id": f"evt-{len(requests)}"}

    monkeypatch.setattr(plugin, "_broker_request", fake_broker_request)
    monkeypatch.setattr(inbound, "SESSION_INBOUND_ORIGIN", inbound.SessionInboundOrigin())
    ledger = tmp_path / "escalation-ledger.jsonl"
    monkeypatch.setenv("SMD_ESCALATION_LEDGER_PATH", str(ledger))
    config = {"scope": {"inbound_allow_from": [ADDRESS]}, "users": []}
    real = plugin.CustomerConfig

    class _Config:
        @staticmethod
        def from_volume(*_a, **_k):
            return real(config)

    monkeypatch.setattr(plugin, "CustomerConfig", _Config)

    class Env:
        pass

    e = Env()
    e.plugin = plugin
    e.reader = reader
    e.requests = requests
    e.ledger = ledger
    e.config = config
    e.write_ledger = lambda rows: ledger.write_text(
        "".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8"
    )
    e.write_ledger(_digest_rows())
    return e


def _reply(
    env,
    *numbers: int,
    thread: str = THREAD,
    address: str = ADDRESS,
    auto_submitted: bool = False,
    session: str = SESSION,
) -> None:
    """A reply that says they have ``numbers``."""
    env.reader.says = dict.fromkeys(numbers, "in_hand")
    inbound.SESSION_INBOUND_ORIGIN.record(
        session,
        inbound.InboundOrigin(
            sender_address=address,
            message_id=f"msg-{session}",
            conversation_id=thread,
            reply_text="their words",
            auto_submitted=auto_submitted,
        ),
    )


def _call(env, args: dict | None = None, session: str = SESSION) -> dict:
    return json.loads(env.plugin._escalation_reply_ack(args or {}, session_id=session))


def _acked(env) -> list[dict]:
    return [
        r["event"]
        for r in env.requests
        if r.get("action") == "escalation_event_append" and r["event"]["event"] == "acked"
    ]


# ---------------------------------------------------------------------------
# The act
# ---------------------------------------------------------------------------


def test_got_it_on_1_acks_exactly_item_1(env):
    _reply(env, 1)
    out = _call(env)
    assert out == {"status": "done", "confirmation_text": "Got it. 1 is quiet for now."}
    [event] = _acked(env)
    # The identity is the raise row's, copied: key, token, matter, skill, attempt.
    assert event["item_key"] == "aaaaaa"
    assert event["token"] == "ACK-AAAAAA"
    assert event["matter_id"] == "matter-aaaaaa"
    assert event["skill"] == "deadline-miss-escalator"
    assert event["attempt"] == 1
    assert event["session_id"] == SESSION
    assert event["ts"] is None  # the broker stamps; nobody here can backdate
    assert "thread_ref" not in event and "n" not in event and "dispatch_ref" not in event


def test_several_numbers_ack_each(env):
    _reply(env, 1, 2)
    out = _call(env)
    assert out["confirmation_text"] == "Got it. 1 and 2 are quiet for now."
    assert {e["item_key"] for e in _acked(env)} == {"aaaaaa", "bbbbbb"}


def test_done_on_lines_the_digest_did_not_raise_quiets_them_and_says_why(env):
    """2026-10-01: "done" used to be a plain ack. On a digest whose send raised
    no closable line (no owner resolved, or an older send), it still quiets the
    items, and the reply says in words why nothing closed."""
    _reply(env)
    env.reader.says = {1: "done", 2: "done"}
    out = _call(env)
    assert out["status"] == "done"
    assert out["confirmation_text"] == (
        "Got it. I can't close 1 from here: nobody is set on the matter in Smokeball and I have "
        "no staff record for you. Quiet for now. I can't close 2 from here: nobody is set on the "
        "matter in Smokeball and I have no staff record for you. Quiet for now."
    )
    assert {e["item_key"] for e in _acked(env)} == {"aaaaaa", "bbbbbb"}


def test_a_group_number_acks_every_row_in_the_group(env):
    _reply(env, 3)
    _call(env)
    assert {e["item_key"] for e in _acked(env)} == {"cccccc", "dddddd"}
    # The idless row acks by item_key with no token, exactly as it was raised.
    idless = next(e for e in _acked(env) if e["item_key"] == "dddddd")
    assert idless["token"] is None


def test_the_acker_is_the_verified_sender_by_the_firms_authored_name(env):
    env.config["users"] = [{"email": ADDRESS, "full_name": NAME}]
    _reply(env, 1)
    _call(env)
    [event] = _acked(env)
    assert event["acked_by"]["name"] == NAME
    assert len(event["acked_by"]["key"]) == 64


def test_an_unauthored_rostered_sender_acks_unattributed(env):
    _reply(env, 1)
    _call(env)
    [event] = _acked(env)
    assert "acked_by" not in event


def _with_snooze(rows: list[dict], days) -> list[dict]:
    return [{**row, "snooze_days": days} for row in rows]


def test_the_snooze_period_comes_off_the_raise_rows(env):
    env.write_ledger(_with_snooze(_digest_rows(), 7))
    _reply(env, 1)
    out = _call(env)
    assert out["confirmation_text"] == "Got it. 1 is quiet for 7 days."


def test_a_one_day_snooze_is_singular(env):
    env.write_ledger(_with_snooze(_digest_rows(), 1))
    _reply(env, 1, 2, 3)
    assert _call(env)["confirmation_text"] == "Got it. 1, 2 and 3 are quiet for 1 day."


def test_disagreeing_or_missing_snooze_says_for_now(env):
    rows = _with_snooze(_digest_rows(), 7)
    rows[1]["snooze_days"] = 14
    env.write_ledger(rows)
    _reply(env, 1, 2)
    assert _call(env)["confirmation_text"] == "Got it. 1 and 2 are quiet for now."
    env.requests.clear()
    rows = _with_snooze(_digest_rows(), 7)
    del rows[3]["snooze_days"]  # one row of the group carries none
    env.write_ledger(rows)
    _reply(env, 3, session="sess-reply-2")
    out = _call(env, session="sess-reply-2")
    assert out["confirmation_text"] == "Got it. 3 is quiet for now."


@pytest.mark.parametrize("bad", [0, 366, "7", True, 7.0])
def test_a_malformed_snooze_on_a_row_says_for_now(env, bad):
    env.write_ledger(_with_snooze(_digest_rows(), bad))
    _reply(env, 1)
    assert "quiet for now" in _call(env)["confirmation_text"]


# ---------------------------------------------------------------------------
# The model supplies nothing
# ---------------------------------------------------------------------------


def test_the_schema_takes_no_arguments(env):
    schema = env.plugin.TOOLS["escalation_reply_ack"][1]
    assert schema["properties"] == {}
    assert schema["additionalProperties"] is False
    assert schema["required"] == []


def test_model_supplied_arguments_change_nothing(env):
    _reply(env, 1)
    _call(
        env,
        {
            "numbers": [2, 3],
            "all": True,
            "item_key": "bbbbbb",
            "token": "ACK-BBBBBB",
            "session_id": "some-other-session",
            "thread_ref": "some-other-thread",
            "reply_text": "all",
        },
    )
    assert [e["item_key"] for e in _acked(env)] == ["aaaaaa"]
    assert _acked(env)[0]["session_id"] == SESSION


# ---------------------------------------------------------------------------
# Refusals: each writes nothing
# ---------------------------------------------------------------------------


def test_no_verified_reply(env):
    out = _call(env)
    assert out["status"] == "no_verified_reply"
    assert out["confirmation_text"] == ""
    assert env.requests == []


def test_a_verified_origin_on_another_session_is_not_this_reply(env):
    _reply(env, 1, session="another-session")
    assert _call(env)["status"] == "no_verified_reply"
    assert env.requests == []


def test_auto_reply(env):
    _reply(env, 1, auto_submitted=True)
    out = _call(env)
    assert out["status"] == "auto_reply"
    assert out["confirmation_text"] == ""  # never answer a machine: that is a loop
    assert env.requests == []


def test_not_rostered(env):
    _reply(env, 1, address="stranger@elsewhere.example")
    out = _call(env)
    assert out["status"] == "not_rostered"
    assert out["confirmation_text"] == ""
    assert env.requests == []


def test_an_unreadable_roster_authorizes_nobody(env, monkeypatch):
    class _Broken:
        @staticmethod
        def from_volume(*_a, **_k):
            raise OSError("volume unreadable")

    monkeypatch.setattr(env.plugin, "CustomerConfig", _Broken)
    _reply(env, 1)
    assert _call(env)["status"] == "not_rostered"
    assert env.requests == []


def test_not_a_digest_reply_when_the_thread_carries_no_numbered_raise(env):
    _reply(env, 1, thread="some-unrelated-thread")
    out = _call(env)
    assert out["status"] == "not_a_digest_reply"
    assert out["confirmation_text"] == ""
    assert env.requests == []


def test_not_a_digest_reply_without_a_thread_id(env):
    _reply(env, 1, thread="")
    assert _call(env)["status"] == "not_a_digest_reply"


def test_unnumbered_raises_on_the_thread_are_not_a_digest(env):
    """A digest sent before numbering (no n) cannot be answered by number; its
    ACK codes still work through escalation_append."""
    env.write_ledger([_raise("aaaaaa", None)])
    _reply(env, 1)
    assert _call(env)["status"] == "not_a_digest_reply"


def test_pre_identity_epoch_raises_name_nothing(env):
    env.write_ledger([_raise("aaaaaa", 1, v=1)])
    _reply(env, 1)
    assert _call(env)["status"] == "not_a_digest_reply"


def _two_lists(env, number: int) -> None:
    """The thread's first list (lines 1 to 3), and a second whose one line is ``number``."""
    second = _raise("eeeeee", number, ref="e" * 32, ts="2026-09-26T14:00:01Z")
    env.write_ledger([*_digest_rows(), second])


def test_two_lists_and_a_reply_that_answers_neither_is_told_nothing(env):
    """FALSIFIER: count the lists on the thread and "thanks" is told we couldn't tell which."""
    _two_lists(env, 1)
    _reply(env)
    out = _call(env)
    assert (out["status"], out["confirmation_text"]) == ("not_an_answer", "")
    assert len(env.reader.asked) == 2 and env.requests == []


def test_two_lists_and_a_reply_to_one_acts_on_that_one(env):
    _two_lists(env, 9)
    _reply(env, 9)
    assert _call(env)["confirmation_text"].startswith("Got it. 9 is quiet")
    assert [r["event"]["item_key"] for r in env.requests] == ["eeeeee"]


def test_a_number_both_lists_carry_is_only_read_in_its_own_list(env):
    """The same number is another item in the other send, so it is never quieted with it."""
    _two_lists(env, 1)
    read, first = env.reader.read, []

    def only_the_second(asked, body, *, message_id=""):
        env.reader.says = {1: "in_hand"} if len(asked) == 1 else {}
        first.append(len(asked))
        return read(asked, body, message_id=message_id)

    from shared import reply_reader

    _reply(env, 1)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(reply_reader, "read", only_the_second)
        _call(env)
    assert sorted(first) == [1, 3]
    assert [r["event"]["item_key"] for r in env.requests] == ["eeeeee"]


@pytest.mark.parametrize(("named", "asked"), [("e" * 32, 1), ("9" * 32, 2), ("", 2)])
def test_only_the_list_whose_message_the_reply_names_is_read(env, monkeypatch, named, asked):
    """A message of ours that carried no list, or none at all, leaves both to be read."""
    from plugin_hermes_smd_escalation import casework_rules

    class Client:
        def __init__(self, **_kwargs):
            pass

        def thread_answered_ref(self, _message):
            return named

    monkeypatch.setattr(casework_rules, "TasksBrokerClient", Client)
    _two_lists(env, 1)
    _reply(env, 1)
    out = _call(env)
    assert len(env.reader.asked) == asked
    quieted = [r["event"]["item_key"] for r in env.requests]
    assert quieted == (["eeeeee"] if asked == 1 else [])
    assert out["status"] == ("done" if asked == 1 else "ambiguous_thread")


def test_a_reply_read_as_answering_both_lists_changes_nothing(env):
    _two_lists(env, 1)
    _reply(env, 1)
    out = _call(env)
    assert out["status"] == "ambiguous_thread"
    assert out["confirmation_text"].endswith("so nothing has changed.")
    assert env.requests == []


def test_a_reply_that_may_not_answer_is_never_read(env):
    """No model call is spent on a machine, a stranger or a thread with no list."""
    _reply(env, 1, auto_submitted=True)
    _call(env)
    _reply(env, 1, address="stranger@elsewhere.example", session="s2")
    _call(env, session="s2")
    _reply(env, 1, thread="some-unrelated-thread", session="s3")
    _call(env, session="s3")
    assert env.reader.asked == []


def test_a_broker_refusal_is_reported_not_claimed(env, monkeypatch):
    def refuse(payload):
        env.requests.append(payload)
        if payload["event"]["item_key"] == "bbbbbb":
            return {"ok": False, "error": "no prior raise"}
        return {"ok": True}

    monkeypatch.setattr(env.plugin, "_broker_request", refuse)
    _reply(env, 1, 2)
    out = _call(env)
    assert out["confirmation_text"] == (
        "Got it. 1 is quiet for now. I couldn't record your answer on 2 just now, so it is unchanged."
    )


def test_nothing_recorded_when_every_write_fails(env, monkeypatch):
    def down(payload):
        raise ConnectionRefusedError("broker down")

    monkeypatch.setattr(env.plugin, "_broker_request", down)
    _reply(env, 1)
    text = _call(env)["confirmation_text"]
    assert text == "Got it. I couldn't record your answer on 1 just now, so it is unchanged."


def test_the_legacy_ack_token_path_is_unchanged(env):
    """Codes already in inboxes keep working through escalation_append."""
    out = json.loads(
        env.plugin._escalation_append(
            {
                "skill": "deadline-miss-escalator",
                "event": "acked",
                "attempt": 0,
                "ack_token": "ACK-AAAAAA",
            },
            session_id=SESSION,
        )
    )
    assert out["ok"] is True
    assert out["item_key"] == "aaaaaa"


def test_the_ledger_twin_is_not_edited_for_this_feature():
    """The broker's validate_append accepts an acked row as written above; the
    twin gained no field (tests/test_escalation_ledger_sync.py guards bytes)."""
    event = escalation_ledger.make_event(
        skill="deadline-miss-escalator",
        matter_id="m",
        item_key="aaaaaa",
        event="acked",
        attempt=1,
        token=escalation_ledger.token_for("aaaaaa"),
    )
    escalation_ledger.validate_append([_raise("aaaaaa", 1)], event, send_witness=lambda _e: True)
