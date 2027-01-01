"""A request handed to the firm's workspace gets its cards (shared/handed_cards.py, 2026-12-23).

The root cause these pin: the request cards read a request's answer from the seat's own REPLY_SENT
rows and its ending from the seat's kind task tables, and a request the seat hands to the workspace
has neither, so from the day requests were handed at intake (2026-12-15) it produced no task ending card, and with
``whole_email`` on (2026-12-23) no card at all. The cards now come from the handed request row.

Every value is invented. The rows are written with the broker's own table statements
(``workspace_broker/smd_owed.py`` ``CREATE_SQL`` and ``handover.ensure``), so a column the broker
renames breaks these tests rather than the seat.
"""

from __future__ import annotations

import json
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from shared import handed_cards as hc
from shared import request_cards as rc
from tests.test_request_cards import NOW, _Ledger

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from workspace_broker import (  # noqa: E402 - the same
    handed,  # noqa: E402 - after the operator tree is on the path
    records_owed,
)
from workspace_broker import smd_owed as broker_owed

#: The fixed clock the wire fixture is written at, so it never moves.
FIXED = datetime(2026, 12, 1, 18, 0, tzinfo=timezone.utc)
VID = "graph-handed-1"
IMID = "<handed-1@mail.lawfirm.example>"


@pytest.fixture
def ledger(tmp_path) -> _Ledger:
    found = _Ledger(tmp_path / "audit.db")
    found.conn.execute(broker_owed.CREATE_SQL)
    handed.ensure(found.conn)
    found.conn.commit()
    return found


def _ts(minutes_ago: float, now: datetime = NOW) -> str:
    return (now - timedelta(minutes=minutes_ago)).isoformat().replace("+00:00", "Z")


def _row(
    ledger: _Ledger,
    *,
    now: datetime = NOW,
    oid: str = "01JHANDED0000000000000001",
    ref: str = IMID,
    reason: str = "request",
    kind: str = "job_request",
    opened_ago: float = 50,
    taker: str = "workspace",
    claimed_ago: float | None = None,
    closed_ago: float | None = None,
    closed_why: str | None = None,
    conversation: str = "",
    envelope: dict | None = None,
) -> None:
    ledger.conn.execute(
        "INSERT INTO smd_owed (id, created_at, kind, request_ref, detail, envelope_json, taker, reason,"
        " deadline_at, conversation_id, claimed_at, closed_at, closed_why) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            oid,
            _ts(opened_ago, now),
            kind,
            ref,
            "invented detail",
            json.dumps(
                envelope if envelope is not None else {"work_kind": "drafting", "request_text": "x"}
            ),
            taker,
            reason,
            _ts(opened_ago - 720, now),
            conversation,
            _ts(claimed_ago, now) if claimed_ago is not None else "",
            _ts(closed_ago, now) if closed_ago is not None else None,
            closed_why,
        ),
    )
    ledger.conn.commit()


def _request(minutes_ago: float = 52, now: datetime = NOW, **overrides) -> dict:
    row = {
        "vendor_message_id": VID,
        "internet_message_id": IMID,
        "received_at": (now - timedelta(minutes=minutes_ago)).timestamp(),
        "sender": "associate@lawfirm.example",
        "subject": "Invented subject line",
        "request_text": "Invented words of the request.",
        "reply_opening": None,
        "opening_at": None,
    }
    row.update(overrides)
    return row


def _decide(ledger, requests, done=(), now=NOW) -> list[dict]:
    conn = ledger.ro()
    try:
        return rc.decide(requests, conn, set(done), now)
    finally:
        conn.close()


def _by_kind(cards) -> dict[str, dict]:
    return {c["kind"]: c for c in cards}


def _bound_reply(ledger, minutes_ago: float, vid: str = VID, now: datetime = NOW) -> None:
    """The workspace's one reply, put on the wire by the broker (no REPLY_SENT is written for it)."""
    ledger.conn.execute(
        "INSERT INTO audit_log (id, ts, action_type, actor, metadata) VALUES (?,?,?,?,?)",
        (
            f"bound-{vid}-{minutes_ago}",
            _ts(minutes_ago, now),
            "CONFIRM_SEND_DISPATCHED",
            "broker",
            json.dumps({"verb": "msgraph_reply_bound", "outcome": "sent", "in_reply_to": vid}),
        ),
    )
    ledger.conn.commit()


def test_a_task_request_handed_at_intake_is_carded_and_never_read_as_no_reply(ledger) -> None:
    """FALSIFIER: drop ``handed_cards.cards`` from ``decide`` and nothing is carded (12-23, three requests)."""
    _row(ledger, claimed_ago=45)
    cards = _by_kind(_decide(ledger, [_request()]))
    assert set(cards) == {"handed"}
    card = cards["handed"]
    assert card["card_key"] == rc.card_key(VID, "handed")
    assert card["who"] == "associate@lawfirm.example" and card["subject"] == "Invented subject line"
    assert card["request_text"] == "Invented words of the request."
    assert card["handed"] == {
        "reason": "request",
        "work_kind": "drafting",
        "added": False,
        "claimed": True,
        "ending": None,
        "reply_sent": None,
    }
    assert card["minutes"] == 2  # handed two minutes after it arrived
    assert "envelope" not in json.dumps(card) and '"x"' not in json.dumps(card)


def test_a_handed_request_nobody_picked_up_in_30_minutes_is_a_no_reply(ledger) -> None:
    _row(ledger, opened_ago=31)
    cards = _by_kind(_decide(ledger, [_request(33)], done={rc.card_key(VID, "handed")}))
    assert set(cards) == {"handed_waiting"}
    assert cards["handed_waiting"]["handed"]["claimed"] is False
    # 29 minutes after it was handed: not yet.
    assert (
        _decide(
            ledger,
            [_request(33)],
            done={rc.card_key(VID, "handed")},
            now=NOW - timedelta(minutes=2),
        )
        == []
    )


def test_a_claimed_request_still_working_is_not_a_failure(ledger) -> None:
    """Five hours on the workspace, claimed, no reply yet: no alarm; its ending is carded."""
    _row(ledger, opened_ago=300, claimed_ago=290)
    assert _decide(ledger, [_request(302)], done={rc.card_key(VID, "handed")}) == []


def test_the_workspaces_delivery_is_carded_once_its_reply_is_recorded(ledger) -> None:
    _row(ledger, opened_ago=100, claimed_ago=95, closed_ago=10, closed_why="handed_delivered")
    done = {rc.card_key(VID, "handed")}
    assert _decide(ledger, [_request(102)], done=done) == []  # closed, its reply not yet recorded
    _bound_reply(ledger, 9)
    (card,) = _decide(ledger, [_request(102)], done=done)
    assert card["kind"] == "handed_done" and card["card_key"] == rc.card_key(VID, "handed_done")
    assert card["handed"]["ending"] == "delivered" and card["handed"]["reply_sent"] is True
    assert card["task"] == {
        "work_kind": "drafting",
        "state": "delivered",
        "reason": "delivered",
        "id": None,
        "kind": None,
    }
    assert card["replies"] == 1 and card["minutes"] == 92


def test_a_delivery_with_no_reply_recorded_is_carded_after_the_wait_and_says_so(ledger) -> None:
    _row(ledger, opened_ago=100, claimed_ago=95, closed_ago=31, closed_why="handed_delivered")
    (card,) = _decide(ledger, [_request(102)], done={rc.card_key(VID, "handed")})
    assert card["handed"]["reply_sent"] is False and card["replies"] == 0


def test_a_row_back_with_smd_is_carded_could_not(ledger) -> None:
    _row(ledger, opened_ago=800, claimed_ago=790, taker="smd")
    (card,) = _decide(ledger, [_request(802)], done={rc.card_key(VID, "handed")})
    assert card["handed"]["ending"] == "could_not"
    assert card["task"]["state"] == "failed"


def test_variation_a_no_reply_hand_over_of_a_plain_question_and_an_email_added_to_it(
    ledger,
) -> None:
    """Not built from the intake case: the 30-minute alarm handed a plain question (no kind of work), and a
    second email in the thread was added to its row. Both are carded handed; both end with the one
    reply, which answered the first email only."""
    second = _request(
        40,
        vendor_message_id="graph-handed-2",
        internet_message_id="<handed-2@mail.lawfirm.example>",
        subject="Invented follow-up",
    )
    _row(
        ledger,
        reason="no_reply",
        kind="request_no_reply",
        opened_ago=60,
        claimed_ago=58,
        closed_ago=5,
        closed_why="handed_delivered",
        envelope={"also": [{"request_ref": second["internet_message_id"], "request_text": "y"}]},
    )
    _bound_reply(ledger, 4)
    cards = _decide(ledger, [_request(92), second])
    kinds = sorted((c["kind"], c["subject"]) for c in cards)
    assert kinds == [
        ("handed", "Invented follow-up"),
        ("handed", "Invented subject line"),
        ("handed_done", "Invented follow-up"),
        ("handed_done", "Invented subject line"),
    ]
    added = [c for c in cards if c["subject"] == "Invented follow-up" and c["kind"] == "handed"][0]
    assert added["handed"]["added"] is True and added["handed"]["reason"] == "no_reply"
    assert all(
        c["task"] is None for c in cards
    )  # no kind of work: the kind table counts nothing for it
    assert all(c["handed"]["reply_sent"] for c in cards if c["kind"] == "handed_done")


def test_a_row_queued_behind_a_claimed_row_of_its_thread_is_being_worked_on(ledger) -> None:
    _row(
        ledger,
        oid="01JHANDED0000000000000001",
        ref="<first@x.example>",
        conversation="conv-1",
        claimed_ago=50,
    )
    _row(ledger, oid="01JHANDED0000000000000002", conversation="conv-1", opened_ago=40)
    assert _decide(ledger, [_request(42)], done={rc.card_key(VID, "handed")}) == []


def test_a_row_the_seat_answered_itself_holds_nothing(ledger) -> None:
    """``seat_note.answered`` empties the reason: the seat's own reply cards it, as before."""
    _row(ledger, reason="", closed_ago=20, closed_why="the Operator answered the email itself")
    ledger.reply(20, vid=VID)
    assert [c["kind"] for c in _decide(ledger, [_request()])] == ["replied"]


def test_a_row_older_than_the_window_is_not_carded_on_release(ledger) -> None:
    """Both its handing and its ending are older than the window: nothing is mailed at release."""
    window = hc.WINDOW.total_seconds() / 60
    _row(ledger, opened_ago=window + 70, closed_ago=window + 5, closed_why="handed_delivered")
    _bound_reply(ledger, window + 4)
    assert [c["kind"] for c in _decide(ledger, [_request(window + 72)])] == []


def test_a_seat_without_the_table_cards_as_before(tmp_path) -> None:
    bare = _Ledger(tmp_path / "bare.db")
    conn = bare.ro()
    try:
        assert hc.rows(conn, NOW) == []
        assert [c["kind"] for c in rc.decide([_request(45)], conn, set(), NOW)] == ["no_reply"]
    finally:
        conn.close()


def test_an_unhanded_request_still_gets_the_seats_no_reply(ledger) -> None:
    """What works today still works: a request with no row and no reply alarms at 30 minutes."""
    assert [c["kind"] for c in _decide(ledger, [_request(45)])] == ["no_reply"]


def test_the_handed_cards_parse_on_the_console(ledger) -> None:
    """Writes the wire fixture the console's test reads (tests/fixtures/request-card-handed.json), at a
    fixed clock: the cards exactly as a seat POSTs them."""
    _row(
        ledger,
        now=FIXED,
        opened_ago=100,
        claimed_ago=95,
        closed_ago=10,
        closed_why="handed_delivered",
    )
    _row(
        ledger,
        now=FIXED,
        oid="01JHANDED0000000000000003",
        ref="<handed-3@mail.lawfirm.example>",
        reason="no_reply",
        kind="request_no_reply",
        opened_ago=40,
        envelope={},
    )
    _bound_reply(ledger, 9, now=FIXED)
    third = _request(
        72,
        now=FIXED,
        vendor_message_id="graph-handed-3",
        internet_message_id="<handed-3@mail.lawfirm.example>",
        subject="Invented third",
    )
    cards = _decide(ledger, [_request(102, now=FIXED), third], now=FIXED)
    assert sorted(c["kind"] for c in cards) == ["handed", "handed", "handed_done", "handed_waiting"]
    fixture = (
        Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "request-card-handed.json"
    )
    text = json.dumps(cards, indent=2, sort_keys=True) + "\n"
    if not fixture.exists():
        fixture.write_text(text, encoding="utf-8")
    assert fixture.read_text(encoding="utf-8") == text, f"{fixture} is stale: delete it and re-run"


# ---------------------------------------------------------------------------
# The replay: the real broker writes and ends the row, the real leg posts the cards
# ---------------------------------------------------------------------------


@pytest.fixture
def broker(monkeypatch, tmp_path):
    """One real broker on a seat that hands at intake, with the whole email on."""
    from workspace_broker.tests import broker_kit

    proofs = tmp_path / "proofs"
    proofs.mkdir()
    (proofs / "kind-proofs.yaml").write_text(
        "schema: 1\nlanes: {}\nrevoked: []\nhandover_reasons:\n  - request\n  - no_reply\n"
        "handed_options:\n  - whole_email\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("SMD_KIND_PROOFS_DIR", str(proofs))
    return broker_kit._broker(tmp_path / "broker")


def _leg(broker, poster, at: float, store) -> int:
    return rc.send_due_cards(
        slug="pilot",
        key="k3y",
        url=rc.card_url("https://smd.services/api/internal/heartbeat"),
        audit_db_path=broker.audit_db_path,
        post_fn=poster,
        store=store,
        now_fn=lambda: at,
        monotonic_fn=lambda: 0.0,
    )


def _handed_at_intake(broker, ref: str) -> str:
    """The row task_intake.hand opens for a gateway's task submit: the same broker call, its id back."""
    assert broker_owed.record(
        broker.audit_db_path,
        None,
        handed.KIND_JOB_REQUEST,
        ref,
        "a firm person's drafting request, passed to the workspace at intake",
        page=False,
        envelope={"work_kind": "drafting", "request_text": "Invented words."},
    )
    conn = sqlite3.connect(broker.audit_db_path)
    try:
        ((oid,),) = conn.execute("SELECT id FROM smd_owed WHERE request_ref = ?", (ref,)).fetchall()
    finally:
        conn.close()
    return oid


def test_replay_a_handed_request_from_intake_to_delivery_through_the_real_leg(broker) -> None:
    """$0 replay on invented data: one request handed at intake and delivered by the workspace, and one
    handed and never picked up. Every card the leg posts is the console's wire shape."""
    import time

    from workspace_broker import handed_return

    from shared import request_index as ri
    from tests.test_request_cards import _Poster

    start = time.time()
    for n in (1, 2):
        ri.record_inbound(
            vendor_message_id=f"graph-replay-{n}",
            internet_message_id=f"<replay-{n}@mail.lawfirm.example>",
            sender=f"attorney{n}@lawfirm.example",
            subject=f"Invented replay request {n}",
            body="Invented words.",
            received_at=start - 60,
        )
    delivered = _handed_at_intake(broker, "<replay-1@mail.lawfirm.example>")
    _handed_at_intake(broker, "<replay-2@mail.lawfirm.example>")
    store, poster = rc.CardStore(), _Poster()

    _leg(broker, poster, start + 5, store)  # just handed: one handed card each
    assert sorted((c[2]["kind"], c[2]["subject"]) for c in poster.calls) == [
        ("handed", "Invented replay request 1"),
        ("handed", "Invented replay request 2"),
    ]
    handed_return.read_row(broker.audit_db_path, delivered)  # the workspace claims the first
    poster.calls.clear()
    _leg(broker, poster, start + 35 * 60, store)  # 35 minutes on: only the unclaimed one alarms
    assert [(c[2]["kind"], c[2]["subject"]) for c in poster.calls] == [
        ("handed_waiting", "Invented replay request 2")
    ]
    handed_return.deliver(
        broker.audit_db_path, None, delivered, "answer", [], [], message="Invented answer."
    )
    broker.ledger.append(
        {
            "action_type": "CONFIRM_SEND_DISPATCHED",
            "actor": "broker",
            "metadata": json.dumps(
                {"verb": "msgraph_reply_bound", "outcome": "sent", "in_reply_to": "graph-replay-1"}
            ),
        }
    )
    poster.calls.clear()
    _leg(broker, poster, time.time() + 60, store)
    ((_url, _headers, card, _t),) = poster.calls
    assert (card["kind"], card["subject"]) == ("handed_done", "Invented replay request 1")
    assert card["handed"]["ending"] == "delivered" and card["handed"]["reply_sent"] is True
    assert card["task"]["work_kind"] == "drafting" and card["task"]["state"] == "delivered"
    assert not any(c[2]["kind"] == "no_reply" for c in poster.calls)
    poster.calls.clear()
    _leg(broker, poster, time.time() + 120, store)
    assert poster.calls == []  # every card once


# --- review findings (2026-12-23): old rows, lost seat turns, an older console ---------------------


def test_an_old_row_ending_now_is_carded_without_its_old_handed_card(ledger) -> None:
    """A staged row can live 72 hours: its ending is carded when it ends, its handing is not mailed again."""
    minutes = hc.WINDOW.total_seconds() / 60 + 120
    _row(
        ledger,
        opened_ago=minutes,
        claimed_ago=minutes - 10,
        closed_ago=40,
        closed_why="handed_delivered",
    )
    _bound_reply(ledger, 41)
    assert [c["kind"] for c in _decide(ledger, [_request(minutes + 2)])] == ["handed_done"]


def test_an_old_closed_row_still_holds_its_added_email_from_the_seats_no_reply(ledger) -> None:
    """A row past the card window still holds its emails for the request index's whole lookback, so an
    email added to it never raises the seat's own NO REPLY (and a second handing) days later."""
    minutes = hc.WINDOW.total_seconds() / 60 + 600
    added = "<handed-added@mail.lawfirm.example>"
    _row(
        ledger,
        opened_ago=minutes,
        closed_ago=minutes - 30,
        closed_why="handed_nothing_asked",
        envelope={"also": [{"request_ref": added}]},
    )
    req = _request(minutes - 5, vendor_message_id="graph-added", internet_message_id=added)
    assert _decide(ledger, [req]) == []


def test_a_seat_turn_a_restart_lost_does_not_silence_the_alarm(ledger) -> None:
    _row(ledger, opened_ago=180, envelope={"seat_turns_open": {IMID: _ts(178)}})
    kinds = [c["kind"] for c in _decide(ledger, [_request(182)], done={rc.card_key(VID, "handed")})]
    assert kinds == ["handed_waiting"]
    # A turn still inside the broker's bound is someone on it.
    ledger.conn.execute("DELETE FROM smd_owed")
    _row(ledger, opened_ago=40, envelope={"seat_turns_open": {IMID: _ts(5)}})
    assert _decide(ledger, [_request(42)], done={rc.card_key(VID, "handed")}) == []


def test_the_seat_turn_bound_is_the_brokers() -> None:
    from workspace_broker import seat_note

    assert hc.SEAT_TURN_LIMIT == seat_note.TURN_LIMIT


def test_an_ending_that_delivered_no_task_names_no_task_state(ledger) -> None:
    """Answered already, nothing asked, covered: the kind table must not count them as deliveries."""
    _row(ledger, opened_ago=50, closed_ago=10, closed_why="handed_already_answered")
    (card,) = _decide(ledger, [_request()], done={rc.card_key(VID, "handed")})
    assert card["kind"] == "handed_done" and card["task"] is None
    assert card["handed"]["ending"] == "already_answered"


def test_an_older_console_refusing_the_handed_kinds_leaves_the_slots_to_other_cards(
    ledger, monkeypatch
) -> None:
    """Deploy behind the seat: the console 400s a kind it does not know. One refusal per kind per tick,
    and every other due card still goes out in the same tick (12 handed cards would fill all 10 slots)."""
    from tests.test_request_cards import _leg as leg

    requests = []
    for n in range(12):
        ref = f"<handed-many-{n}@mail.lawfirm.example>"
        _row(ledger, oid=f"01JHANDEDMANY{n:013d}", ref=ref, opened_ago=5)
        requests.append(_request(6, vendor_message_id=f"graph-many-{n}", internet_message_id=ref))
    requests.append(
        _request(45, vendor_message_id="graph-plain", internet_message_id="<plain@lawfirm.example>")
    )

    def due(store, landed_at, *_args, **_kwargs):
        conn = ledger.ro()
        try:
            return rc.decide(requests, conn, set(landed_at), NOW)
        finally:
            conn.close()

    monkeypatch.setattr(rc, "_request_cards_due", due)

    class _OldConsole:
        def __init__(self) -> None:
            self.calls: list[str] = []

        def __call__(self, url, headers, body, timeout):
            kind = json.loads(body)["kind"]
            self.calls.append(kind)
            return 400 if kind in hc.KINDS else 200

    poster = _OldConsole()
    leg(ledger, poster)
    assert poster.calls == ["handed", "no_reply"]


@pytest.mark.parametrize("rfc", [IMID, ""])
def test_a_records_request_smd_holds_is_not_alarmed_a_second_time(ledger, rfc) -> None:
    """The broker's own record (``records_owed.owe``) paged SMD once and the turn finished saying nothing, so the
    alarm stays quiet, whichever id the email had, and after SMD has closed it. A turn that did not finish judged
    nothing about the rest of the email, so its item is no reason to be quiet.
    FALSIFIER: read no item in ``unanswered`` and SMD is paged twice for one ask."""
    paged: list[dict] = []

    def page(row: dict) -> str:
        paged.append(row)
        return "row-1"

    for _ in range(2):  # a turn that submits twice records it once
        assert records_owed.owe(str(ledger.path), page, rfc, VID, "24-0417")
    assert len(paged) == 1
    ended = {"turn_ended_at": (NOW - timedelta(minutes=40)).timestamp()}
    req = _request(internet_message_id=rfc, **ended)
    for died in (
        {"turn_ended_at": None},
        {"turn_failed_at": 1.0},
        {"turn_lost_at": NOW.timestamp()},
    ):
        assert [c["kind"] for c in _decide(ledger, [{**req, **died}])] == ["no_reply"]
    assert _decide(ledger, [req]) == []
    ledger.conn.execute("UPDATE smd_owed SET closed_at = ?", (_ts(1),))
    ledger.conn.commit()
    assert _decide(ledger, [req]) == []
    # An item about a rule is no part of the email's reply.
    ledger.conn.execute("UPDATE smd_owed SET kind = 'rule_stated'")
    ledger.conn.commit()
    assert [c["kind"] for c in _decide(ledger, [req])] == ["no_reply"]


def test_the_rule_kinds_are_the_brokers() -> None:
    assert hc.RULE_KINDS == broker_owed.RULE_KINDS


LIST_ID = "01M5L1ST000000000000000001"


@pytest.mark.parametrize("state", ["delivered", "failed"])
def test_a_list_the_workspace_built_is_carded_from_its_row_alone(ledger, state) -> None:
    """Its cost row in the litigation ledger names no email (workspace_broker/litigation_handed.py ``ref``).
    FALSIFIER: keep the email on that row and SMD gets two cards for one ending."""
    from workspace_broker import litigation_handed
    from workspace_broker.litigation_ledger import LitigationLedger

    oid = "01M5HANDED0000000000000001"
    delivered = state == "delivered"
    _row(
        ledger,
        oid=oid,
        claimed_ago=40,
        taker="workspace" if delivered else "smd",
        closed_ago=5 if delivered else None,
        closed_why="delivered" if delivered else None,
        envelope={"work_kind": "litigation"},
    )
    with_none = _by_kind(_decide(ledger, [_request()]))
    LitigationLedger(str(ledger.path)).ensure_schema()
    ledger.conn.execute(
        "INSERT INTO litigation_tasks (id, created_at, updated_at, state, trigger, requester, request_ref, scope_key,"
        " scope_json, file_to_matter_id, envelope_digest, handed) VALUES (?,?,?,?,'request','a@b.example',?,"
        "'all','{}','m','d',1)",
        (LIST_ID, _ts(50), _ts(5), state, litigation_handed.ref(LIST_ID)),
    )
    ledger.conn.commit()
    assert _by_kind(_decide(ledger, [_request()])) == with_none
    ledger.conn.execute("UPDATE litigation_tasks SET request_ref = ?", (IMID,))
    ledger.conn.commit()
    assert rc.task_done_key(VID, state, 1) in {
        c["card_key"] for c in _decide(ledger, [_request()])
    }  # a seat task of the same email still cards
