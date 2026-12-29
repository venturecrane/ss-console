"""A partner's own words, sent word for word at the exact minute they chose.

``shared.written_messages``: the minute ticker that sends a couple's
``written-message`` routines with no model call. Each falsifier names the line
whose removal makes the test fail. Names, ids and times are invented.
"""

from __future__ import annotations

import json
import logging
import os
import threading
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from shared import couples_settings as cs
from shared import send_anchor, send_dispatch, space, telegram_bot
from shared import written_messages as wm
from shared import written_messages_store as store
from shared.send_dispatch import DispatchResult
from tests.conftest import load_plugin
from tests.couples_fixtures import (
    A_TG,
    B_EMAIL,
    B_TG,
    GROUP,
    clear_turn,
    couples_yaml,
    telegram_dm,
    telegram_group,
    write_seat,
)

PHX = ZoneInfo("America/Phoenix")
TEXT = 'What is it that you miss about "B" today?\nTake your time 🌵'

SENT: list[tuple[str, str]] = []
MAILED: list[dict[str, Any]] = []


def _tg(chat_id: str, text: str) -> int:
    SENT.append((chat_id, text))
    return 4000 + len(SENT)


def at(day: int, hh: int, mm: int, ss: int = 5, zone: ZoneInfo = PHX) -> datetime:
    """A wall-clock moment in December 2026 (12-04 is a Friday)."""
    return datetime(2026, 12, day, hh, mm, ss, tzinfo=zone)


def routine(**over: Any) -> dict[str, Any]:
    r: dict[str, Any] = {
        "id": "r0000abcd",
        "kind": cs.WRITTEN_MESSAGE,
        "space": "person:p2",
        "days": ["mon", "tue", "wed", "thu", "fri", "sat", "sun"],
        "time": "14:27",
        "paused_until": None,
        "text": TEXT,
        "set_by": "p1",
        "set_at": int(at(1, 9, 0).timestamp()),
    }
    r.update(over)
    return r


def state(*routines: dict[str, Any], tz: str = "America/Phoenix", **people: Any) -> dict[str, Any]:
    doc = cs.empty()
    doc["timezone"] = tz
    doc["routines"] = list(routines)
    doc["people"] = people
    return doc


@pytest.fixture
def seat(monkeypatch, tmp_path):
    clear_turn(monkeypatch)
    write_seat(monkeypatch, tmp_path, couples_yaml())
    monkeypatch.setenv("SMD_COUPLES_SETTINGS_PATH", str(tmp_path / "state" / "settings.json"))
    monkeypatch.delenv("SMD_WRITTEN_MESSAGES_DIR", raising=False)
    SENT.clear()
    MAILED.clear()

    def sender(**kw: Any) -> DispatchResult:
        MAILED.append(kw)
        return DispatchResult(sent=True, message_id=f"m{len(MAILED)}", recipients=tuple(kw["to"]))

    send_dispatch.set_sender(sender)
    yield {"cfg": space.space_config(), "tmp": tmp_path}
    send_dispatch.set_sender(None)
    space._reset_cache_for_tests()


def run(seat, doc: dict[str, Any], now: datetime, send=_tg) -> list[store.Record]:
    return wm.tick(now, cfg=seat["cfg"], state=doc, telegram_send=send)


# --------------------------------------------------------------- example 1


def test_her_dm_gets_exactly_the_words_at_the_minute(seat):
    """Example 1 and 6: newline, quotes and emoji arrive byte for byte.
    FALSIFIER: route the text through report_render.render_message_plain."""
    doc = state(routine())
    assert run(seat, doc, at(5, 14, 26)) == []
    assert SENT == []
    (rec,) = run(seat, doc, at(5, 14, 27))
    assert SENT == [(B_TG, TEXT)]
    assert SENT[0][1].encode("utf-8") == TEXT.encode("utf-8")
    assert rec.status == store.STATUS_SENT and rec.channel == "telegram"
    assert rec.scheduled == "2026-12-05 14:27" and rec.recipients == ["p2"]
    (line,) = store.load()
    assert line.text == TEXT and line.set_by == "p1"


def test_the_words_go_with_no_parse_mode(seat, monkeypatch):
    """The real sender posts chat_id and text only: nothing in the words is markup."""
    posted: list[bytes] = []

    class _Resp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return b'{"ok": true, "result": {"message_id": 7}}'

    def _open(req, timeout):  # noqa: ANN001
        posted.append(req.data)
        return _Resp()

    monkeypatch.setattr(telegram_bot, "get_secret", lambda name: "123:abc")
    monkeypatch.setattr(telegram_bot.urllib.request, "urlopen", _open)
    (rec,) = wm.tick(at(5, 14, 27), cfg=seat["cfg"], state=state(routine()))
    assert rec.status == store.STATUS_SENT
    from urllib.parse import parse_qs

    form = parse_qs(posted[0].decode())
    assert set(form) == {"chat_id", "text"} and form["text"] == [TEXT]


# --------------------------------------------------------------- example 2


def test_a_shared_message_goes_to_the_group_on_its_day(seat):
    doc = state(routine(space="shared", days=["fri"], time="17:03", text="Phones down. Dinner."))
    assert run(seat, doc, at(3, 17, 3)) == []  # Thursday
    (rec,) = run(seat, doc, at(4, 17, 3))  # Friday
    assert SENT == [(GROUP, "Phones down. Dinner.")]
    assert rec.recipients == ["p1", "p2"]


# --------------------------------------------------------------- example 3


def test_quiet_hours_skip_the_minute_and_do_not_release_it_later(seat):
    """Judged at the scheduled minute; the skipped claim holds through 14:30.
    FALSIFIER: judge quiet hours at the tick's own minute."""
    doc = state(routine(), p2={"quiet_hours": {"start": "13:00", "end": "14:30"}})
    (rec,) = run(seat, doc, at(5, 14, 27))
    assert rec.status == store.STATUS_SKIPPED and rec.reason == "quiet hours" and rec.text == ""
    assert run(seat, doc, at(5, 14, 30)) == []
    assert SENT == []
    assert (store.claims_dir() / "r0000abcd.2026-12-05.1427").exists()


def test_quiet_hours_hold_even_when_the_ticker_first_wakes_after_they_end(seat):
    doc = state(routine(), p2={"quiet_hours": {"start": "13:00", "end": "14:30"}})
    (rec,) = run(seat, doc, at(5, 14, 31))
    assert rec.status == store.STATUS_SKIPPED and SENT == []


def test_a_shared_message_waits_when_either_partner_is_quiet(seat):
    doc = state(routine(space="shared"), p1={"quiet_hours": {"start": "14:00", "end": "15:00"}})
    (rec,) = run(seat, doc, at(5, 14, 27))
    assert rec.status == store.STATUS_SKIPPED and SENT == []


# --------------------------------------------------------------- example 4


def test_a_pause_holds_through_its_date_and_it_resumes_the_next_day(seat):
    doc = state(routine(paused_until="2026-12-12"))
    (rec,) = run(seat, doc, at(12, 14, 27))
    assert rec.status == store.STATUS_SKIPPED and rec.reason == "paused" and SENT == []
    (rec,) = run(seat, doc, at(13, 14, 27))
    assert rec.status == store.STATUS_SENT and SENT == [(B_TG, TEXT)]


# --------------------------------------------------------------- example 5


def test_a_ticker_down_over_the_minute_sends_once_on_waking(seat):
    """FALSIFIER: drop the O_EXCL claim, or the catch-up window."""
    doc = state(routine())
    (rec,) = run(seat, doc, at(5, 14, 31))
    assert rec.status == store.STATUS_SENT
    for minute in range(32, 40):
        assert run(seat, doc, at(5, 14, minute)) == []
    assert SENT == [(B_TG, TEXT)]


def test_a_minute_more_than_ten_minutes_past_is_not_caught_up(seat):
    doc = state(routine())
    assert run(seat, doc, at(5, 14, 37)) != []
    SENT.clear()
    store.release("r0000abcd.2026-12-05.1427")
    assert run(seat, doc, at(5, 14, 38)) == []
    assert SENT == []


def test_two_ticks_in_the_same_minute_send_once(seat):
    doc = state(routine())
    run(seat, doc, at(5, 14, 27, 1))
    run(seat, doc, at(5, 14, 27, 50))
    assert SENT == [(B_TG, TEXT)]


# -------------------------------------------------------------- example 5b


def test_a_routine_set_after_its_minute_first_goes_tomorrow(seat):
    """FALSIFIER: drop the set_at bound in candidates()."""
    doc = state(routine(set_at=int(at(5, 14, 30, 0).timestamp())))
    assert run(seat, doc, at(5, 14, 30, 30)) == []
    assert SENT == []
    (rec,) = run(seat, doc, at(6, 14, 27))
    assert rec.status == store.STATUS_SENT and SENT == [(B_TG, TEXT)]


def test_a_routine_set_during_its_minute_goes_that_minute(seat):
    doc = state(routine(set_at=int(at(5, 14, 27, 20).timestamp())))
    (rec,) = run(seat, doc, at(5, 14, 27, 40))
    assert rec.status == store.STATUS_SENT


# --------------------------------------------------------------- ordering


def test_two_messages_at_one_minute_both_go_in_list_order(seat):
    doc = state(routine(), routine(id="r0000ef01", text="Second", space="person:p1"))
    run(seat, doc, at(5, 14, 27))
    assert SENT == [(B_TG, TEXT), (A_TG, "Second")]


# ---------------------------------------------------------- daylight saving


def test_the_repeated_hour_sends_once_and_the_skipped_hour_never(seat):
    la = ZoneInfo("America/Los_Angeles")
    doc = state(routine(time="01:30", set_at=0), tz="America/Los_Angeles")
    first = datetime(2026, 11, 1, 1, 30, 5, tzinfo=la, fold=0)
    second = datetime(2026, 11, 1, 1, 30, 5, tzinfo=la, fold=1)
    run(seat, doc, first)
    run(seat, doc, second)
    assert SENT == [(B_TG, TEXT)]
    SENT.clear()
    spring = state(routine(time="02:30", set_at=0), tz="America/Los_Angeles")
    for minute in range(0, 60, 5):
        run(seat, spring, datetime(2026, 3, 8, 3, minute, 5, tzinfo=la))
    assert SENT == []


# ---------------------------------------------------------------- failures


def test_a_definite_failure_is_retried_within_the_window(seat):
    """FALSIFIER: keep the claim on a definite failure."""
    calls: list[str] = []

    def refuse(chat_id: str, text: str) -> int:
        calls.append(chat_id)
        if len(calls) == 1:
            raise telegram_bot.TelegramSendError("Bot API sendMessage refused: HTTP 429")
        return _tg(chat_id, text)

    doc = state(routine())
    (rec,) = run(seat, doc, at(5, 14, 27), send=refuse)
    assert rec.status == store.STATUS_FAILED
    (rec,) = run(seat, doc, at(5, 14, 28), send=refuse)
    assert rec.status == store.STATUS_SENT and SENT == [(B_TG, TEXT)]


def test_an_unknown_outcome_is_never_resent(seat):
    """A timeout may have reached Telegram. FALSIFIER: release on any failure."""

    def timeout(chat_id: str, text: str) -> int:
        raise telegram_bot.TelegramSendError(
            "Bot API sendMessage failed: TimeoutError", definite=False
        )

    doc = state(routine())
    (rec,) = run(seat, doc, at(5, 14, 27), send=timeout)
    assert rec.status == store.STATUS_UNKNOWN
    assert run(seat, doc, at(5, 14, 28)) == []
    assert SENT == []


def test_a_5xx_is_not_definite_so_the_message_is_never_resent(seat, monkeypatch):
    """A 5xx may follow a post that went out; a 4xx (429 included) is a refusal.
    FALSIFIER: treat every HTTPError as definite."""
    import io
    import urllib.error

    codes: list[int] = []

    def _open(req, timeout):  # noqa: ANN001
        code = 500 if not codes else 429
        codes.append(code)
        raise urllib.error.HTTPError("https://x", code, "err", {}, io.BytesIO(b""))  # type: ignore[arg-type]

    monkeypatch.setattr(telegram_bot, "get_secret", lambda name: "123:abc")
    monkeypatch.setattr(telegram_bot.urllib.request, "urlopen", _open)
    doc = state(routine())
    (rec,) = wm.tick(at(5, 14, 27), cfg=seat["cfg"], state=doc)
    assert rec.status == store.STATUS_UNKNOWN
    assert wm.tick(at(5, 14, 28), cfg=seat["cfg"], state=doc) == []
    assert codes == [500]
    with pytest.raises(telegram_bot.TelegramSendError) as refused:
        telegram_bot.send_message("42", "hi")
    assert codes == [500, 429] and refused.value.definite is True


def test_a_failure_not_retried_is_not_later_called_a_stopped_send(seat):
    """FALSIFIER: leave the claim as "sending" when the failure is not retried."""
    doc = state(routine(space="person:p9"))
    cs.save(doc)
    (rec,) = run(seat, doc, at(5, 14, 27))
    assert rec.status == store.STATUS_FAILED
    assert store.reconcile(at(5, 14, 28)) == []
    assert [r.status for r in store.load()] == [store.STATUS_FAILED]


def test_a_final_failure_whose_claim_could_not_be_closed_is_not_called_unknown(seat, monkeypatch):
    """The seat stops (or the disk refuses) between the ``failed`` ledger line
    and closing the claim. FALSIFIER: drop ``retry`` from the ledger line, or
    read every ``failed`` line as a retry in flight."""
    doc = state(routine(space="person:p9"))
    cs.save(doc)

    def refuse_close(*args: Any, **kwargs: Any) -> Any:
        raise OSError("disk full")

    with monkeypatch.context() as patched:
        patched.setattr(store.tempfile, "mkstemp", refuse_close)
        (rec,) = run(seat, doc, at(5, 14, 27))
    assert rec.status == store.STATUS_FAILED and rec.retry is False
    claim_file = store.claims_dir() / "r0000abcd.2026-12-05.1427"
    assert json.loads(claim_file.read_text())["status"] == store.SENDING
    assert store.reconcile(at(5, 14, 28)) == []
    assert [r.status for r in store.load()] == [store.STATUS_FAILED]


def test_an_old_failed_line_without_retry_still_reads_as_a_retry_in_flight(seat):
    """A ledger line written before ``retry`` existed keeps today's reading."""
    key = "r0000abcd.2026-12-05.1427"
    assert store.claim(key, store.SENDING)
    store.ledger_path().write_text(
        json.dumps(
            {
                "key": key,
                "routine": "r0000abcd",
                "space": "person:p2",
                "recipients": ["p2"],
                "set_by": "p1",
                "scheduled": "2026-12-05 14:27",
                "timezone": "America/Phoenix",
                "at": "2026-12-05T21:27:05+00:00",
                "status": "failed",
            }
        )
        + "\n"
    )
    (rec,) = store.reconcile(at(5, 14, 28))
    assert rec.status == store.STATUS_UNKNOWN


def test_a_minute_retried_to_the_end_is_told_once_and_truly(seat):
    """FALSIFIER: list every ledger line for a minute, or say a retried failure
    "was not sent again"."""

    def refuse(chat_id: str, text: str) -> int:
        raise telegram_bot.TelegramSendError("Bot API sendMessage refused: HTTP 403")

    doc = state(routine())
    for minute in range(27, 38):
        (rec,) = run(seat, doc, at(5, 14, minute), send=refuse)
        assert rec.status == store.STATUS_FAILED
    assert run(seat, doc, at(5, 14, 38), send=refuse) == []
    cfg = seat["cfg"]
    mine = wm.context_block(cfg.space_for_key("person:p1", source="t"), cfg, now=at(5, 15, 0))
    quoted = json.dumps(TEXT, ensure_ascii=False)
    assert mine.count(quoted) == 1
    assert "not sent again" not in mine
    assert "did not arrive (Bot API sendMessage refused: HTTP 403); last tried at 14:37" in mine


def test_a_claim_left_open_by_a_stop_is_never_resent_and_the_setter_is_told(seat, monkeypatch):
    """Critic fix 6. FALSIFIER: treat an open claim as unclaimed at start."""
    cs.save(state(routine()))
    assert store.claim("r0000abcd.2026-12-05.1427", "sending")
    (rec,) = store.reconcile(at(5, 14, 28))
    assert rec.status == store.STATUS_UNKNOWN and rec.set_by == "p1" and rec.recipients == ["p2"]
    assert store.reconcile(at(5, 14, 29)) == []  # recorded once
    assert run(seat, state(routine()), at(5, 14, 29)) == []
    assert SENT == []
    cfg = seat["cfg"]
    mine = wm.context_block(cfg.space_for_key("person:p1", source="t"), cfg, now=at(5, 15, 0))
    assert "may not have arrived" in mine and json.dumps(TEXT, ensure_ascii=False) in mine
    hers = wm.context_block(cfg.space_for_key("person:p2", source="t"), cfg, now=at(5, 15, 0))
    assert hers == ""


# -------------------------------------------------------------------- email


def test_a_person_reached_by_email_gets_it_on_the_space_work_kind(seat, monkeypatch, tmp_path):
    doc = couples_yaml()
    doc["people"][1]["channel"] = "email"
    write_seat(monkeypatch, tmp_path, doc)
    seat["cfg"] = space.space_config()
    (rec,) = run(seat, state(routine()), at(5, 14, 27))
    assert rec.channel == "email" and rec.status == store.STATUS_SENT and SENT == []
    (mail,) = MAILED
    assert mail["to"] == [B_EMAIL] and mail["text"] == TEXT
    assert mail["lane"] == send_anchor.WORK_KIND_SPACE and mail["anchor"] is None


# ------------------------------------------------------------------ context


def test_the_recipient_is_shown_the_words_and_who_set_them(seat):
    run(seat, state(routine()), at(5, 14, 27))
    cfg = seat["cfg"]
    hers = wm.context_block(cfg.space_for_key("person:p2", source="t"), cfg, now=at(5, 16, 0))
    assert json.dumps(TEXT, ensure_ascii=False) in hers
    assert "set up by Ana" in hers and "to Ben" in hers
    assert "pass it to the other partner only if they ask" in hers
    group = wm.context_block(cfg.space_for_key("shared", source="t"), cfg, now=at(5, 16, 0))
    assert group == ""
    later = wm.context_block(cfg.space_for_key("person:p2", source="t"), cfg, now=at(8, 16, 0))
    assert later == ""


def test_the_hook_gives_her_turn_the_context(seat, monkeypatch):
    plugin = load_plugin("hermes-smd-couples-settings")
    run(seat, state(routine()), at(5, 14, 27))
    monkeypatch.setattr(wm, "_now", lambda now: at(5, 15, 0))
    telegram_dm(monkeypatch, B_TG)
    out = plugin.on_pre_llm_call(session_id="s")
    assert out is not None and json.dumps(TEXT, ensure_ascii=False) in out["context"]
    telegram_group(monkeypatch, A_TG)
    assert plugin.on_pre_llm_call(session_id="s") is None


# -------------------------------------------------------------- housekeeping


def test_the_words_never_reach_the_log(seat, caplog):
    caplog.set_level(logging.DEBUG)
    run(seat, state(routine()), at(5, 14, 27))
    assert "miss about" not in caplog.text and "r0000abcd" in caplog.text


def test_old_claims_and_ledger_lines_are_pruned(seat):
    doc = state(routine())
    run(seat, doc, at(1, 14, 27))
    run(seat, doc, at(5, 14, 27))
    store.prune(at(1, 14, 27) + timedelta(days=store.RETENTION_DAYS + 1))
    assert [r.scheduled for r in store.load()] == ["2026-12-05 14:27"]
    assert sorted(p.name for p in store.claims_dir().iterdir()) == ["r0000abcd.2026-12-05.1427"]


def test_the_state_lives_beside_the_settings(seat):
    assert store.state_dir() == cs.settings_path().parent / "written-messages"


def test_the_ticker_starts_only_in_the_gateway_and_once(seat, monkeypatch):
    """Critic fix 5: the cron_session_sweep guard, not is_gateway()."""
    wm._reset_for_tests()
    stop = threading.Event()
    stop.set()
    monkeypatch.delenv("SMD_GATEWAY_PID", raising=False)
    assert wm.start_ticker(stop_event=stop) is False
    monkeypatch.setenv("SMD_GATEWAY_PID", str(os.getpid()))
    assert wm.start_ticker(stop_event=stop) is True
    assert wm.start_ticker(stop_event=stop) is False
    wm._reset_for_tests()


def test_a_tick_reads_the_stored_settings(seat):
    cs.save(state(routine()))
    (rec,) = wm.tick(at(5, 14, 27), telegram_send=_tg)
    assert rec.status == store.STATUS_SENT and SENT == [(B_TG, TEXT)]


def test_the_other_kinds_are_not_sent_by_the_ticker(seat):
    doc = state(routine(kind="gratitude-prompts"))
    assert run(seat, doc, at(5, 14, 27)) == []
    assert SENT == []


def test_utc_input_is_read_in_the_couples_zone(seat):
    (rec,) = run(seat, state(routine()), at(5, 14, 27).astimezone(timezone.utc))
    assert rec.scheduled == "2026-12-05 14:27"
