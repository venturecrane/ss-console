"""However an email's turn ends with nothing said, the NO REPLY check takes the
email at once, by the rule it applies at half an hour (hermes-smd-reply ``turn_over``)."""

from __future__ import annotations

import json
import logging
import sqlite3
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from shared import answered_messages, inbound, silence, smd_owed, whole_email
from shared import request_cards as rc
from shared import request_index as ri
from shared.audit_contract import CREATE_TABLE_SQL
from tests.test_reply import _record_origin, relay_mod  # noqa: F401 - fixture reuse

SENDER = "greg@whitfield.example"
TEXT = "Understood. From here on I will write each of these the way your samples do."
GRAPH_SEAT = (
    "customer_id: acme\nvertical: law-firm\n"
    "connectors:\n  Email:\n    adapter: msgraph\n    enabled: true\n"
    f"scope:\n  inbound_allow_from:\n    - {SENDER}\n"
)


class _Seat:
    def __init__(self, mod, tmp_path: Path, rows: list[str]) -> None:
        self.mod, self.rows, self.ledger = mod, rows, tmp_path / "audit.db"
        conn = sqlite3.connect(self.ledger)
        conn.execute(CREATE_TABLE_SQL)
        conn.commit()
        conn.close()

    def mail(self, mid: str) -> None:
        assert ri.record_inbound(
            vendor_message_id=mid, internet_message_id=f"<{mid}@firm.example>", sender=SENDER
        )
        _record_origin(sender=SENDER, message_id=mid, session=f"s-{mid}")

    def acts(self, mid: str, minutes_in: float, monkeypatch, tool: str = "terminal") -> None:
        """The turn on ``mid`` finishes a tool call that many minutes from now."""
        at = datetime.now(timezone.utc).timestamp() + minutes_in * 60
        with monkeypatch.context() as clock:
            clock.setattr(ri.time, "time", lambda: at)
            clock.setattr(self.mod.turn_over.time, "monotonic", lambda: minutes_in * 60)
            self.mod.on_post_tool_call(session_id=f"s-{mid}", tool_name=tool, args={}, status="ok")

    def end_turn(self, mid: str, text: str | None) -> None:
        """The two hooks Hermes calls; the first only on a completed turn."""
        sid = f"s-{mid}"
        if text is not None:
            self.mod.on_post_llm_call(session_id=sid, assistant_response=text, user_message="")
        self.mod.on_turn_end(session_id=sid, completed=text is not None, failed=text is None)

    def audit(self, action: str, **metadata: object) -> None:
        conn = sqlite3.connect(self.ledger)
        conn.execute(
            "INSERT INTO audit_log (id, ts, action_type, actor, metadata) VALUES (?,?,?,?,?)",
            (f"{action}-1", rc._iso(datetime.now(timezone.utc)), action, "x", json.dumps(metadata)),
        )
        conn.commit()
        conn.close()

    def check(self, after: timedelta) -> list[str]:
        """The gate's tick, ``after`` from now: the emails handed over by then."""
        rc.send_due_cards(
            slug="acme",
            key="k",
            url="https://console.example/card",
            audit_db_path=str(self.ledger),
            post_fn=lambda *_a: 200,
            now_fn=lambda: (datetime.now(timezone.utc) + after).timestamp(),
        )
        return self.rows


@pytest.fixture
def seat(relay_mod, tmp_path, monkeypatch) -> Iterator[_Seat]:  # noqa: F811
    mod, _d1, _sent = relay_mod
    mod._YAML_PATH.write_text(GRAPH_SEAT)
    rows: list[str] = []
    monkeypatch.setattr(smd_owed, "hand_over_no_reply", lambda ref, **_kw: rows.append(ref) is None)
    answered_messages._reset_for_tests()
    mod.turn_over._ACTED.clear()
    yield _Seat(mod, tmp_path, rows)
    answered_messages._reset_for_tests()


@pytest.mark.parametrize(
    "text", [TEXT, "", "[SILENT]", None], ids=["plain text", "nothing", "silence", "failed"]
)
def test_a_turn_that_ends_with_nothing_said_is_handed_over_in_a_minute_or_two(seat, text) -> None:
    seat.mail("m1")
    seat.mail("running")  # its turn has not ended
    seat.end_turn("m1", text)
    assert seat.check(timedelta(seconds=30)) == []  # what the turn set going may still land
    assert seat.check(timedelta(seconds=61)) == ["<m1@firm.example>"]
    assert seat.check(timedelta(minutes=31)) == ["<m1@firm.example>", "<running@firm.example>"]


@pytest.mark.parametrize("tool", ["terminal", "smokeball_upload_file", "read_file"])
def test_a_turn_still_at_work_is_never_handed_over_however_long(seat, monkeypatch, tool) -> None:
    """2026-12-29: a turn filing papers for 56 minutes was handed over at 30, and the same filing begun twice."""
    seat.mail("m1")
    for minute in range(0, 75, 5):
        seat.acts("m1", minute, monkeypatch, tool)
        assert seat.check(timedelta(minutes=minute + 4)) == []
    with monkeypatch.context() as clock:  # it ends at minute 76 with nothing said
        at = (datetime.now(timezone.utc) + timedelta(minutes=76)).timestamp()
        clock.setattr(ri.time, "time", lambda: at)
        seat.end_turn("m1", "")
    assert seat.check(timedelta(minutes=76, seconds=30)) == []
    assert seat.check(timedelta(minutes=77, seconds=5)) == ["<m1@firm.example>"]


def test_a_turn_that_went_quiet_is_handed_over_half_an_hour_after_its_last_act(
    seat, monkeypatch
) -> None:
    seat.mail("m1")
    seat.mail("other")
    seat.acts("m1", 20, monkeypatch)  # one email's work says nothing about another's
    assert seat.check(timedelta(minutes=31)) == ["<other@firm.example>"]
    assert seat.check(timedelta(minutes=49)) == ["<other@firm.example>"]
    assert seat.check(timedelta(minutes=51)) == ["<other@firm.example>", "<m1@firm.example>"]


def test_a_second_turn_at_work_on_an_email_outweighs_the_end_of_its_first(
    seat, monkeypatch
) -> None:
    seat.mail("m1")
    seat.end_turn("m1", "")
    _record_origin(sender=SENDER, message_id="m1", session="s-m1")
    seat.acts("m1", 0.5, monkeypatch)
    assert seat.check(timedelta(minutes=5)) == []


def test_a_turn_at_work_is_written_down_once_a_minute_not_at_every_call(seat, monkeypatch) -> None:
    seat.mail("m1")
    marks: list[str] = []
    monkeypatch.setattr(ri, "mark_turn_acted", marks.append)
    for second in range(0, 125, 5):
        seat.acts("m1", second / 60, monkeypatch)
    assert marks == ["m1"] * 3


def test_a_request_file_that_cannot_be_written_never_stops_the_turn(seat, monkeypatch) -> None:
    seat.mail("m1")

    def broken(*_a: object) -> None:
        raise sqlite3.OperationalError("disk full")

    monkeypatch.setattr(ri, "mark_turn_acted", broken)
    seat.acts("m1", 1, monkeypatch)
    assert seat.check(timedelta(minutes=31)) == ["<m1@firm.example>"]


def test_the_settling_of_a_turn_that_raises_still_ends_it(seat, monkeypatch) -> None:
    def broken(*_a) -> str:
        raise RuntimeError("the job reply could not be read")

    monkeypatch.setattr(seat.mod, "_deliver_job_reply", broken)
    seat.mail("m1")
    seat.end_turn("m1", TEXT)
    assert seat.check(timedelta(seconds=61)) == ["<m1@firm.example>"]


@pytest.mark.parametrize("how", ["reply", "job"])
def test_a_turn_that_answered_or_started_a_task_is_left_alone(seat, how) -> None:
    seat.mail("m1")
    if how == "reply":
        seat.audit("REPLY_SENT", in_reply_to="m1", session_id="s-m1")
    else:
        conn = sqlite3.connect(seat.ledger)
        conn.execute(
            "CREATE TABLE drafting_tasks (id TEXT, created_at TEXT, updated_at TEXT, state TEXT,"
            " reason TEXT, request_ref TEXT, matter_number TEXT, attempt INTEGER)"
        )
        now = rc._iso(datetime.now(timezone.utc))
        conn.execute(
            "INSERT INTO drafting_tasks VALUES ('j',?,?,'queued','','<m1@firm.example>','',1)",
            (now, now),
        )
        conn.commit()
        conn.close()
    seat.end_turn("m1", TEXT)
    assert seat.check(timedelta(minutes=31)) == []


def test_a_reply_queued_for_automatic_release_keeps_its_half_hour(seat) -> None:
    seat.mail("m1")
    seat.audit("REPLY_HELD", message_id="m1", held_for_release=True)
    seat.end_turn("m1", TEXT)
    assert seat.check(timedelta(minutes=29)) == []
    assert seat.check(timedelta(minutes=31)) == ["<m1@firm.example>"]


def test_a_turn_no_email_opened_ends_nobodys_wait(seat) -> None:
    seat.mail("m1")
    inbound.SESSION_INBOUND_ORIGIN.note_turn_prompt("s-m1", "")  # a wake in the same session
    seat.end_turn("m1", TEXT)
    assert seat.check(timedelta(minutes=29)) == []


def test_dropped_text_is_counted_and_never_quoted(seat, caplog) -> None:
    seat.mail("m1")
    with caplog.at_level(logging.INFO):
        seat.end_turn("m1", TEXT)
    (line,) = [r.getMessage() for r in caplog.records if "turn text dropped" in r.getMessage()]
    assert "email=m1" in line and "session=s-m1" in line and f"chars={len(TEXT)}" in line
    assert "samples" not in caplog.text


@pytest.mark.parametrize("case", ["answered after", "a stranger's", "silence"])
def test_text_is_counted_only_when_it_was_the_whole_answer(seat, caplog, case) -> None:
    """ "answered after": the reply is confirmed once the text has been looked at."""
    seat.mail("m1")
    if case == "a stranger's":
        _record_origin(sender="someone@elsewhere.example", message_id="m2", session="s-m2")
    mid = "m2" if case == "a stranger's" else "m1"
    sid, text = f"s-{mid}", "[SILENT]" if case == "silence" else TEXT
    with caplog.at_level(logging.INFO):
        seat.mod.on_post_llm_call(session_id=sid, assistant_response=text, user_message="")
        if case == "answered after":
            answered_messages.note("m1")
        seat.mod.on_turn_end(session_id=sid, completed=True, failed=False)
    assert "turn text dropped" not in caplog.text


@pytest.mark.parametrize("ended", [False, True], ids=["at_work", "its_note_is_in"])
def test_a_turn_at_work_beside_the_workspace_keeps_its_open_mark_fresh(
    seat, monkeypatch, ended
) -> None:
    """The workspace's one reply waits on the turn's note for half an hour from that mark. FALSIFIER: it is made
    once, at the hand-over, and the reply goes out while the turn is still filing."""
    told: list[tuple[str, str]] = []
    monkeypatch.setattr(
        whole_email._WORKER, "submit", lambda _f, verb, ref: told.append((verb, ref))
    )
    for mid in ("m1", "m2"):  # m2 is the seat's own: nobody is told of it
        seat.mail(mid)
    held = whole_email._Email(with_workspace=True, ref="<m1@firm.example>", noted=ended)
    monkeypatch.setitem(whole_email._EMAILS, "m1", held)
    for minute in (20, 45):
        seat.acts("m1", minute, monkeypatch)
        seat.acts("m2", minute, monkeypatch)
    assert told == [("seat_turn_open", "<m1@firm.example>")] * (0 if ended else 2)


LEFT = "Filed the two letters on the matter. The third could not be opened and is still to be made."


@pytest.mark.parametrize("held_first", [False, True], ids=["silent", "a reply was held first"])
def test_a_turn_that_leaves_its_email_open_hands_it_over_once_with_its_note(
    seat, monkeypatch, held_first
) -> None:
    """2026-12-30: the hand-over was a sentence sent to the person. FALSIFIER: drop ``turn_note`` from the request
    index, and whoever answers the email is not told what the turn already did."""
    notes: list[tuple[str, str]] = []
    monkeypatch.setattr(smd_owed, "seat_note", lambda ref, text: notes.append((ref, text)))
    seat.mail("m1")
    if held_first:
        seat.audit("REPLY_HELD", message_id="m1", session_id="s-m1", codes=["limit_named"])
    seat.end_turn("m1", f"{LEFT}\n\n[SILENT]")
    for minutes in (2, 3, 45):  # every later tick finds the email already handed over
        assert seat.check(timedelta(minutes=minutes)) == ["<m1@firm.example>"]
    assert notes == [("<m1@firm.example>", LEFT)]


def test_an_act_question_code_sends_does_not_answer_an_email_its_turn_left_open(seat) -> None:
    """FALSIFIER: stamp it by its words alone, and the rest of the email reads as answered."""
    stamps = []
    for mid, text in (("m1", f"{LEFT}\n[SILENT]"), ("m2", TEXT), ("m3", "[SILENT]")):
        seat.mail(mid)
        origin = inbound.SESSION_INBOUND_ORIGIN.bound_this_turn(f"s-{mid}")
        assert seat.mod.turn_over.closing(origin, text) == mid
        stamps.append(seat.mod.turn_over.owing(origin, {}))
    assert stamps == [{"could_not": "looking_into"}, {}, {}]


@pytest.mark.parametrize(
    ("text", "note", "left"),
    [
        (f"{LEFT}\n\n[SILENT]", LEFT, True),
        (f"{LEFT}\nNO_REPLY\n", LEFT, True),
        ("[SILENT]", "", False),
        (TEXT, TEXT, False),
        ("[SILENT]\n" + TEXT, "[SILENT]\n" + TEXT, False),
        (None, "", False),
    ],
)
def test_the_closing_note_is_what_stands_above_the_silence(text, note, left) -> None:
    assert silence.closing_note(text) == (note, left)
