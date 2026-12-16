"""A request nothing answered goes to the firm's workspace, not to SMD (2026-12-12).

The no-reply alarm (``shared/request_cards.py``) first hands the request over through the broker
(``shared.smd_owed.hand_over_no_reply``, reason ``no_reply`` in ``workspace_broker/handover.py``); SMD's
alarm card goes out only when the hand-over did not happen. Every value is invented.
"""

from __future__ import annotations

import pytest

from shared import request_cards as rc
from shared import request_index as ri
from shared import smd_owed
from tests.test_request_cards import NOW, _epoch, _Ledger, _Poster


@pytest.fixture
def ledger(tmp_path) -> _Ledger:
    return _Ledger(tmp_path / "audit.db")


IMID = "<CAlate1@mail.firm.example>"


def _plant(minutes_ago: float = 45) -> None:
    ri.record_inbound(
        vendor_message_id="graph-noreply-1",
        internet_message_id=IMID,
        sender="paralegal@firm.example",
        subject="Invented request",
        received_at=_epoch(minutes_ago),
    )


def _tick(ledger, poster, hand_over, store=None, monotonic_fn=lambda: 0.0):
    """One tick of the leg, with the broker's hand-over replaced by ``hand_over`` (None: the real one)."""
    store = store or rc.CardStore()
    with pytest.MonkeyPatch.context() as mp:
        if hand_over is not None:
            mp.setattr(smd_owed, "hand_over_no_reply", hand_over)
        landed = rc.send_due_cards(
            slug="pilot",
            key="k3y",
            url=rc.card_url("https://smd.services/api/internal/heartbeat"),
            audit_db_path=str(ledger.path),
            post_fn=poster,
            store=store,
            now_fn=lambda: NOW.timestamp(),
            monotonic_fn=monotonic_fn,
        )
    return landed, store


def test_a_planted_no_reply_request_is_handed_over_once_and_smd_is_not_alarmed(ledger) -> None:
    """FALSIFIER: drop the hand-over in ``send_due_cards`` and the alarm card is POSTed to SMD."""
    _plant()
    asked: list[str] = []
    poster = _Poster()
    landed, store = _tick(ledger, poster, lambda ref: asked.append(ref) or True)
    assert asked == [IMID] and poster.calls == [] and landed == 0
    _tick(ledger, poster, lambda ref: asked.append(ref) or True, store=store)  # the next tick
    assert asked == [IMID] and poster.calls == []


def test_a_late_seat_reply_that_arrives_first_means_no_hand_over(ledger) -> None:
    """The variation: the seat answered at minute 35, after the 30-minute line but before the tick."""
    _plant(minutes_ago=45)
    ledger.reply(10, vid="graph-noreply-1")
    asked: list[str] = []
    poster = _Poster()
    _tick(ledger, poster, lambda ref: asked.append(ref) or True)
    assert asked == []
    assert [c[2]["kind"] for c in poster.calls if c[2]["kind"] == "no_reply"] == []


def test_a_hand_over_that_fails_falls_back_to_smds_alarm(ledger) -> None:
    _plant()
    poster = _Poster()
    _tick(ledger, poster, lambda _ref: False)
    assert [c[2]["kind"] for c in poster.calls] == ["no_reply"]


def test_a_hand_over_that_raises_falls_back_to_smds_alarm(ledger) -> None:
    _plant()

    def boom(_ref: str) -> bool:
        raise OSError("broker socket gone")

    poster = _Poster()
    _tick(ledger, poster, boom)
    assert [c[2]["kind"] for c in poster.calls] == ["no_reply"]


def test_the_default_hand_over_with_no_broker_alarms_smd(ledger, monkeypatch) -> None:
    """No broker socket on the seat: the real default answers not handed over, and the alarm goes out."""
    monkeypatch.delenv(smd_owed._SOCKET_ENV, raising=False)
    _plant()
    poster = _Poster()
    _tick(ledger, poster, None)
    assert [c[2]["kind"] for c in poster.calls] == ["no_reply"]


def test_the_broker_call_reads_handed_only() -> None:
    sent: list[dict] = []

    def send(payload: dict) -> dict:
        sent.append(payload)
        return {"ok": True, "smd_told": False, "handed": True}

    assert smd_owed.hand_over_no_reply(IMID, send=send) is True
    assert sent == [{"action": "smd_owed_record", "kind": "request_no_reply", "request_ref": IMID}]
    assert (
        smd_owed.hand_over_no_reply(IMID, send=lambda _p: {"ok": True, "smd_told": True}) is False
    )
    assert smd_owed.hand_over_no_reply("", send=send) is False


def test_a_thread_the_broker_found_answered_by_hand_is_no_alarm_and_no_row(ledger) -> None:
    """The broker read the mailbox and found the thread answered (a hand reply leaves no audit row): the card is
    marked done and nothing is POSTed. FALSIFIER: read ``handed`` only and SMD is alarmed for an answered email."""
    answered = {"ok": True, "smd_told": False, "handed": False, "answered": True}
    assert smd_owed.hand_over_no_reply(IMID, send=lambda _p: answered) is True
    assert (
        smd_owed.hand_over_no_reply(IMID, send=lambda _p: {**answered, "answered": False}) is False
    )
    _plant()
    poster = _Poster()
    real = smd_owed.hand_over_no_reply  # _tick replaces the module's name with the lambda below
    _landed, store = _tick(ledger, poster, lambda ref, **_m: real(ref, send=lambda _p: answered))
    assert poster.calls == []
    _tick(
        ledger, poster, lambda _ref: False, store=store
    )  # the next tick: already done, never offered again
    assert poster.calls == []


def test_a_slow_broker_stops_the_offers_and_the_rest_go_to_smd(ledger) -> None:
    """Offers stop at half the tick's budget: a hung broker never holds the heartbeat's thread for
    long, and a card it had no time to offer goes to SMD as the alarm."""
    for i in range(2):
        ri.record_inbound(
            vendor_message_id=f"graph-slow-{i}",
            internet_message_id=f"<CAslow{i}@mail.firm.example>",
            sender="paralegal@firm.example",
            subject="Invented request",
            received_at=_epoch(45) + i,
        )
    clock = {"t": 0.0}
    asked: list[str] = []

    def slow(ref: str) -> bool:
        asked.append(ref)
        clock["t"] += rc.TICK_BUDGET_SECONDS  # the first offer eats the whole budget
        return True

    poster = _Poster()
    _tick(ledger, poster, slow, monotonic_fn=lambda: clock["t"])
    assert len(asked) == 1
    assert [c[2]["kind"] for c in poster.calls] == ["no_reply"]


# A held reply with no job (2026-12-15): two emails in one thread, the second's
# job refused as underway and its replies held, and nothing started its work.


def test_a_held_request_with_no_job_is_handed_over_and_not_posted(ledger) -> None:
    """FALSIFIER: card a held request only when it is not held (the old rule) and
    the hand-over is never asked."""
    _plant()
    ledger.row("REPLY_HELD", 40, message_id="graph-noreply-1", reason="fabrication")
    asked: list[str] = []
    poster = _Poster()
    landed, store = _tick(ledger, poster, lambda ref: asked.append(ref) or True)
    assert asked == [IMID] and poster.calls == [] and landed == 0
    _tick(ledger, poster, lambda ref: asked.append(ref) or True, store=store)
    assert asked == [IMID] and poster.calls == []  # handed means done


@pytest.mark.parametrize("no_broker", [False, True])
def test_a_held_request_not_handed_is_not_posted_and_is_offered_again(
    ledger, monkeypatch, no_broker
) -> None:
    """Not handed (a refusal, or no broker on the seat): SMD already has the
    shortfall alert, so nothing is POSTed, and the next tick asks again."""
    monkeypatch.delenv(smd_owed._SOCKET_ENV, raising=False)
    _plant()
    ledger.row("REPLY_HELD", 40, message_id="graph-noreply-1", reason="identity")
    asked: list[str] = []

    def refuse(ref: str) -> bool:
        asked.append(ref)
        return False

    poster = _Poster()
    _, store = _tick(ledger, poster, None if no_broker else refuse)
    assert poster.calls == []
    _tick(ledger, poster, refuse, store=store)
    assert poster.calls == []
    assert asked == ([IMID] if no_broker else [IMID, IMID])


def test_a_hold_queued_for_release_still_alarms_smd_when_not_handed(ledger) -> None:
    _plant()
    ledger.row("REPLY_HELD", 40, message_id="graph-noreply-1", held_for_release=True)
    poster = _Poster()
    _tick(ledger, poster, lambda _ref: False)
    assert [c[2]["kind"] for c in poster.calls] == ["no_reply"]
    assert "held" not in poster.calls[0][2]


# A request the BROKER answered (2026-12-15): its bound reply (an SMD note sent by
# hand, a job's reply) writes CONFIRM_SEND_DISPATCHED naming the email, and no
# REPLY_SENT.


def _broker_reply(ledger, minutes_ago: float, **extra) -> None:
    meta = {
        "verb": "msgraph_reply_bound",
        "outcome": "sent",
        "in_reply_to": "graph-noreply-1",
        "reply_binding": "note_job:01JINVENTEDNOTE0000000000:1:sent",
    }
    ledger.row("CONFIRM_SEND_DISPATCHED", minutes_ago, **{**meta, **extra})


def test_a_request_the_broker_answered_after_a_held_reply_is_neither_carded_nor_handed(
    ledger,
) -> None:
    """FALSIFIER (origin/main): count only REPLY_SENT as an answer and the hand answer
    reads as no reply: the request is handed to the workspace a second time."""
    _plant()
    ledger.row("REPLY_HELD", 40, message_id="graph-noreply-1", reason="fabrication")
    _broker_reply(ledger, 20)
    asked: list[str] = []
    poster = _Poster()
    _tick(ledger, poster, lambda ref: asked.append(ref) or True)
    assert asked == [] and [c for c in poster.calls if c[2]["kind"] == "no_reply"] == []


@pytest.mark.parametrize(
    "extra",
    [
        {"in_reply_to": "graph-another-email"},  # another email answered
        {"verb": "msgraph_send"},  # a new message, not a reply to this email
        {"outcome": "error"},  # not sent
    ],
)
def test_a_broker_send_that_did_not_answer_this_email_still_hands_it_over(ledger, extra) -> None:
    _plant()
    _broker_reply(ledger, 20, **extra)
    asked: list[str] = []
    _tick(ledger, _Poster(), lambda ref: asked.append(ref) or True)
    assert asked == [IMID]
