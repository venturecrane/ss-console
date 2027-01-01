"""A firm person still waiting two hours after the reply: the Captain hears of
it once (``bin/lib/work_health_waiting.py``, 2026-11-25). Driven through the
real ``work-health.py`` main with offline rows; only the Resend call is
replaced. Every value is invented."""

from __future__ import annotations

import ast
import json
from datetime import timedelta
from pathlib import Path

import pytest

from bin.lib import work_health_could_not as could_not
from bin.lib import work_health_owed as owed_wh
from bin.lib import work_health_waiting as waiting
from bin.lib import work_health as wh
from bin.tests.test_work_health import CFG, NOW, SEAT, VID, _inbound, _task, _offline, _row, cli

CAPTAIN = waiting.DEFAULT_CAPTAIN
#: Rule-task details as written since 2026-12-02 (``shared.rules_by_hand``).
NEW_DETAIL = "rule stated; record it by hand, send them nothing; from pat@firm.example"
NEW_NEEDS_PERSON = "rules 0a1b2c3d: two read-backs, no plain yes; record it by hand, send them nothing"


@pytest.fixture(autouse=True)
def _start_before_now(monkeypatch):
    """The invented clock predates the reminder's real start; move the start
    back so these tests see items as new. The start's own test resets it."""
    monkeypatch.setattr(waiting, "START", NOW - timedelta(days=30))


def _waiting_rows(minutes_after_reply: int) -> list[dict]:
    """A request, then a "Let me look into that" reply ``minutes_after_reply`` ago."""
    said = NOW - timedelta(minutes=minutes_after_reply)
    return [
        _inbound(said - timedelta(minutes=1)),
        _row("REPLY_SENT", said, in_reply_to=VID, could_not="looking_into", recipient="pat@firm.example"),
    ]


def _capture(monkeypatch) -> list[dict]:
    sent: list[dict] = []

    def send(subject, text, key, to=None):
        sent.append({"subject": subject, "text": text, "key": key, "to": to})
        return None

    monkeypatch.setattr(cli, "send", send)
    return sent


def _run(rows_path, state_in=None, state_out=None, now=NOW) -> int:
    argv = ["--rows", f"{SEAT}={rows_path}", "--now", now.isoformat(), "--pages-only"]
    if state_in:
        argv += ["--state-in", str(state_in)]
    if state_out:
        argv += ["--state-out", str(state_out)]
    return cli.main(argv)


def test_a_request_still_waiting_at_two_hours_emails_the_captain_once(monkeypatch, tmp_path):
    """FALSIFIER: drop the reminder from main and nothing reaches the Captain;
    drop the ``reminded`` state and the second run emails him again."""
    rows = _offline(monkeypatch, tmp_path, _waiting_rows(125))
    sent = _capture(monkeypatch)
    first, second = tmp_path / "s1.json", tmp_path / "s2.json"
    assert _run(rows, state_out=first) == 0
    to_captain = [s for s in sent if s["to"] == CAPTAIN]
    assert len(to_captain) == 1
    assert to_captain[0]["subject"].startswith(f"Still waiting 2h: {SEAT}: ")
    assert "pat@firm.example" not in to_captain[0]["subject"] + to_captain[0]["text"]
    assert "—" not in to_captain[0]["text"]
    assert json.loads(first.read_text())[waiting.REMINDED]
    later = NOW + timedelta(hours=1)
    assert _run(rows, state_in=first, state_out=second, now=later) == 0
    assert len([s for s in sent if s["to"] == CAPTAIN]) == 1
    assert json.loads(second.read_text())[waiting.REMINDED] == json.loads(first.read_text())[waiting.REMINDED]


def test_before_two_hours_nothing_goes_to_the_captain(monkeypatch, tmp_path):
    rows = _offline(monkeypatch, tmp_path, _waiting_rows(100))
    sent = _capture(monkeypatch)
    assert _run(rows) == 0
    assert [s for s in sent if s["to"] == CAPTAIN] == []


def test_a_failed_send_is_not_recorded_and_is_tried_next_run(monkeypatch, tmp_path):
    rows = _offline(monkeypatch, tmp_path, _waiting_rows(130))
    monkeypatch.setattr(cli, "send", lambda subject, text, key, to=None: "resend HTTP 500" if to else None)
    out = tmp_path / "s.json"
    # A reminder that failed to send never fails the run (it hid the hourly
    # report, 2026-11-26); it is not recorded, so the next run tries again.
    assert _run(rows, state_out=out) == 0
    assert json.loads(out.read_text())[waiting.REMINDED] == {}


def test_a_repeat_the_sender_refuses_is_recorded_as_sent(monkeypatch, tmp_path):
    """FALSIFIER: treat 409 as a failure and the reminder is retried forever."""
    rows = _offline(monkeypatch, tmp_path, _waiting_rows(130))
    monkeypatch.setattr(cli, "send", lambda subject, text, key, to=None: "resend HTTP 409" if to else None)
    out = tmp_path / "s.json"
    assert _run(rows, state_out=out) == 0
    assert len(json.loads(out.read_text())[waiting.REMINDED]) == 1


def test_an_item_from_before_the_reminder_started_is_never_reminded(monkeypatch, tmp_path):
    """FALSIFIER: drop the START condition and the backlog is mailed (2026-11-26)."""
    monkeypatch.setattr(waiting, "START", NOW)
    rows = _offline(monkeypatch, tmp_path, _waiting_rows(130))
    sent = _capture(monkeypatch)
    assert _run(rows) == 0
    assert [s for s in sent if s["key"].startswith("work-health-waiting:")] == []


def test_a_run_sends_at_most_its_cap_and_stops_at_a_rate_limit():
    from bin.lib.work_health import Item

    items = [
        Item(seat=SEAT, kind="could_not", key=f"k{i}", onset=NOW - timedelta(hours=3), what="w", todo="t", rank=1)
        for i in range(5)
    ]
    calls: list[str] = []
    reminded, _ = waiting.remind(items, {}, NOW, frozenset(), lambda s, t, k: calls.append(k))
    assert len(calls) == waiting.PER_RUN and len(reminded) == waiting.PER_RUN
    calls.clear()
    reminded, err = waiting.remind(items, {}, NOW, frozenset(), lambda s, t, k: calls.append(k) or "resend HTTP 429")
    assert len(calls) == 1 and reminded == {} and "429" in err


def test_a_dry_run_sends_nothing(monkeypatch, tmp_path):
    rows = _offline(monkeypatch, tmp_path, _waiting_rows(130))
    sent = _capture(monkeypatch)
    argv = ["--rows", f"{SEAT}={rows}", "--now", NOW.isoformat(), "--dry-run"]
    assert cli.main(argv) == 0
    assert [s for s in sent if s["to"] == CAPTAIN] == []


def test_the_captain_address_honours_its_override(monkeypatch, tmp_path):
    monkeypatch.setenv("CAPTAIN_ALERT_EMAIL", "ops-lead@smd.services")
    rows = _offline(monkeypatch, tmp_path, _waiting_rows(130))
    sent = _capture(monkeypatch)
    assert _run(rows) == 0
    assert [s["to"] for s in sent if s["key"].startswith("work-health-waiting:")] == ["ops-lead@smd.services"]


def test_a_test_seat_and_an_old_backlog_are_not_reminded():
    items = could_not.could_not_items(SEAT, _waiting_rows(130), CFG, NOW)
    assert waiting.due(items, {}, NOW, frozenset({SEAT})) == []
    assert waiting.due(items, {}, NOW + timedelta(hours=80), frozenset()) == []
    assert len(waiting.due(items, {}, NOW, frozenset())) == 1


def test_a_request_owed_by_the_broker_is_listed_once_not_twice():
    """The reply plugin now records the could-not reply as an owed item; the
    could-not line for the same request steps aside. FALSIFIER: drop
    ``owed_refs`` and the request is listed (and reminded) twice."""
    owed = {"owed": [{"id": "01OWED", "kind": "reply_not_fulfilled", "request_ref": VID}], "owed_tasks": []}
    assert could_not.could_not_items(SEAT, _waiting_rows(130), CFG, NOW, owed=owed_wh.owed_refs(owed)) == []
    # The item is keyed on the email's RFC id, with the mailbox's beside it (2026-12-30).
    owed["owed"][0] |= {"request_ref": "<ask@mail.firm.example>", "request_graph_id": VID}
    assert could_not.could_not_items(SEAT, _waiting_rows(130), CFG, NOW, owed=owed_wh.owed_refs(owed)) == []
    assert len(could_not.could_not_items(SEAT, _waiting_rows(130), CFG, NOW)) == 1
    (line,) = owed_wh.smd_owed_items(
        SEAT,
        [],
        CFG,
        NOW,
        open_owed={
            "owed": [{**owed["owed"][0], "created_at": (NOW - timedelta(hours=3)).isoformat(), "detail": "x"}],
            "owed_tasks": [],
        },
    )
    assert "look into it" in line.what and "01OWED" in line.todo
    assert len(waiting.due([line], {}, NOW, frozenset())) == 1


@pytest.mark.parametrize("kind", ["rule_stated", "rule_needs_person"])
def test_a_rule_to_record_is_ours_and_never_a_firm_person_waiting(kind):
    """A firm person who stated a rule was told once "we'll do it that way from
    now on" and waits on nothing (Captain, 2026-12-02). Recording it is SMD's
    own task: still listed so the rule is never lost, but never a "still
    waiting" reminder, never worded as owed to the firm, and never hiding a
    could-not reply to the same email. FALSIFIER: list it as ``job_hand_step``
    (or count it in ``owed_refs``) and these fail."""
    row = {
        "id": "01RULETASK",
        "kind": kind,
        "request_ref": VID,
        "created_at": (NOW - timedelta(hours=3)).isoformat(),
        "detail": NEW_DETAIL,
    }
    open_owed = {"owed": [row], "owed_tasks": []}
    (line,) = owed_wh.smd_owed_items(SEAT, [], CFG, NOW, open_owed=open_owed)
    assert line.kind == owed_wh.KIND_RULE_TASK and line.task == "01RULETASK"
    assert line.what.startswith("Ours to record") and "waiting on nothing" in line.what
    assert "confirm" not in line.what.lower() and "once in place" not in line.what
    assert "Send the firm nothing" in line.todo and "reply in the thread" not in line.todo
    assert "confirm the rule with them" not in line.todo
    assert waiting.due([line], {}, NOW, frozenset()) == []
    assert owed_wh.owed_refs(open_owed) == frozenset()
    assert len(could_not.could_not_items(SEAT, _waiting_rows(130), CFG, NOW, owed=owed_wh.owed_refs(open_owed))) == 1


def test_the_internal_kinds_have_one_home():
    """Review 2026-12-02: the broker's ``smd_owed.INTERNAL_KINDS`` is the one
    list of SMD's own rule tasks. Work-health imports it, and the seat's
    heartbeat (which cannot import the broker) restates it: read off its source
    here, so the two cannot drift. FALSIFIER: add a kind to either side and
    this fails."""
    from workspace_broker import smd_owed

    assert owed_wh.INTERNAL_KINDS is smd_owed.INTERNAL_KINDS
    source = Path(__file__).resolve().parents[2] / "hermes-smd-overlay" / "shared" / "heartbeat.py"
    (node,) = [
        n
        for n in ast.parse(source.read_text("utf-8")).body
        if isinstance(n, ast.Assign) and any(getattr(t, "id", "") == "SMD_TASK_KINDS" for t in n.targets)
    ]
    assert frozenset(ast.literal_eval(node.value.args[0])) == smd_owed.INTERNAL_KINDS


def _rule_line(hours: float, kind: str = "rule_stated", detail: str = NEW_DETAIL, ref: str = VID):
    row = {
        "id": "01RULETASK",
        "kind": kind,
        "request_ref": ref,
        "created_at": (NOW - timedelta(hours=hours)).isoformat(),
        "detail": detail,
    }
    (line,) = owed_wh.smd_owed_items(SEAT, [], CFG, NOW, open_owed={"owed": [row], "owed_tasks": []})
    return line


def test_a_rule_said_in_a_chat_sends_nobody_to_look_for_an_email():
    line = _rule_line(3, ref="session:agent:main:dm:7001")
    assert "they said it in a chat, session:agent:main:dm:7001" in line.what and "email" not in line.todo
    assert "in a chat" not in _rule_line(3).what


def test_a_rule_still_unrecorded_after_four_hours_is_one_email_line_worded_as_ours(monkeypatch, tmp_path):
    """Review 2026-12-02: with the heartbeat no longer paging, a rule left
    unrecorded could sit all weekend with nobody told. After four hours it is
    one email, once, worded as ours: the firm waits on nothing. Before four
    hours, nothing. FALSIFIER: drop ``RULE_AFTER`` from ``due`` and the five
    hour item is not sent."""
    sentence = f"A rule a firm person stated is not yet recorded on {SEAT}; the firm is waiting on nothing."
    assert waiting.due([_rule_line(1)], {}, NOW, frozenset()) == []
    assert waiting.due([_rule_line(3)], {}, NOW, frozenset()) == []
    (late,) = waiting.due([_rule_line(5)], {}, NOW, frozenset())
    assert sentence in waiting.text(late, NOW)
    assert "Still waiting" not in waiting.subject(late, NOW)
    assert "answered" not in waiting.text(late, NOW) and "answer them" not in waiting.text(late, NOW)
    sent: list[tuple[str, str]] = []
    out, error = waiting.remind([_rule_line(5)], {}, NOW, frozenset(), lambda s, t, k: sent.append((s, t)))
    assert error is None and len(sent) == 1 and sentence in sent[0][1]
    again, _ = waiting.remind([_rule_line(5)], out, NOW, frozenset(), lambda s, t, k: sent.append((s, t)))
    assert len(sent) == 1 and again == out
    assert waiting.due([_rule_line(5)], {}, NOW, frozenset({SEAT})) == []


@pytest.mark.parametrize(
    ("kind", "detail", "promise"),
    [
        ("rule_stated", "rule stated; record it by hand; from pat@firm.example", "confirmed in the thread"),
        (
            "rule_needs_person",
            "rules 0a1b2c3d: two read-backs, no plain yes; confirm with the person by hand",
            "confirm the rule with them",
        ),
    ],
)
def test_a_rule_row_opened_before_the_change_keeps_the_promise_it_was_given(kind, detail, promise):
    """Review 2026-12-02: a person whose rule row was opened before this change
    was told it would be confirmed in the thread. Decided from the row's own
    detail (new rows say "send them nothing"), never from a date: that row
    keeps its old wording and stays a person waiting. A new row of the same
    kind gets the new wording. FALSIFIER: drop the detail check in ``_line`` and
    the old row reads "waiting on nothing"."""
    old = _rule_line(3, kind, detail)
    assert old.kind == owed_wh.KIND
    assert promise in f"{old.what} {old.todo}" and "waiting on nothing" not in old.what
    assert len(waiting.due([old], {}, NOW, frozenset())) == 1
    new = _rule_line(3, kind, NEW_DETAIL if kind == "rule_stated" else NEW_NEEDS_PERSON)
    assert new.kind == owed_wh.KIND_RULE_TASK and "waiting on nothing" in new.what
    assert "Send the firm nothing" in new.todo


def test_a_task_delivered_after_a_hand_step_is_never_a_firm_person_waiting():
    """A drafting task that failed, was finished by a person and recorded
    delivered: the firm has the work and waits on nothing. It stays listed as
    SMD's to make code, but the two-hour reminder never says a firm person was
    told we would get back to them (2026-12-05: two such lines reached the
    Captain worded as owed). FALSIFIER: give the line the owed kind
    ``job_hand_step`` and the reminder is due."""
    rows = [
        _task("DRAFTING", "SUBMITTED", NOW - timedelta(hours=8), task_id="D1"),
        _task("DRAFTING", "FAILED", NOW - timedelta(hours=7), task_id="D1", reason="rule_uncoded"),
        _task("DRAFTING", "DELIVERED", NOW - timedelta(hours=3), task_id="D1"),
    ]
    (line,) = wh.task_items(SEAT, rows, CFG, NOW)
    assert line.kind == wh.HAND_HELPED and "only after a person stepped in" in line.what
    assert waiting.due([line], {}, NOW, frozenset()) == []
