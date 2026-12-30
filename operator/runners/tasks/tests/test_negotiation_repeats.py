"""One offer over several slots: the firm hears of it once, SMD once, and a page nobody could read reaches SMD.
Every case runs the real take, plan, writer and broker ledger (``negotiation_ws_kit``). Every name is invented."""

from __future__ import annotations

from datetime import datetime, timezone
from email.message import EmailMessage
from email.policy import SMTP
from typing import Any

import pytest
from jobs_testkit import make_pdf
from negotiation_ws_kit import M1, Seat, aside, both, carrier_email, docx, event, listed

from tasks import arrivals
from tasks.negotiation import state as state_mod
from tasks.negotiation.enter_outcomes import FIRM_KEEPS

NO_TEXT = "a page or attachment has no readable text"
OFFER = "We are authorized to offer $15,000 to resolve all claims."


def _seat(
    tmp_path, monkeypatch, *rows: dict[str, Any], details: str = "Entered 9/1/26 from the offer letters."
) -> Seat:
    seat = Seat(tmp_path, monkeypatch)
    seat.sb.matter(rows=rows, details=details if rows else None)
    arrivals.commit("negotiation", M1, [], data=seat.state)
    return seat


def _offer(*fids: str, date: str = "2026-10-05", **more: Any) -> dict[str, Any]:
    return event([(f, 0) for f in fids], OFFER, "offer", 15000, date, **more)


def _slot(seat: Seat, capsys: Any, fid: str, blob: bytes, lists: Any, day: int, ext: str = ".eml") -> tuple[int, int]:
    """One new file and the slot that reads it: (emails to the firm, alerts to SMD)."""
    seat.sb.add_file(fid, f"Offer {fid}", blob, f"2026-10-{day:02d}T18:00:00Z", ext=ext)
    before = len(seat.client.alerts)
    job, _dry = seat.run(lists, capsys)
    return len(seat.notices(job)), len(seat.client.alerts) - before


def _reply(day: int) -> bytes:
    return carrier_email(f"Following up. {OFFER}", day)


def _held(seat: Seat) -> list[dict[str, Any]]:
    return state_mod.load(seat.state / state_mod.HELD, [])


def test_a_row_dated_the_day_the_letter_came_is_that_offer_and_smd_hears_once(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch, {"row": 0, "offer_amount": "15000", "offer_date": "2026-10-08"})
    got = [_slot(seat, capsys, "o1", carrier_email(OFFER, 5), both(_offer("o1", row=1)), 8)]
    got += [_slot(seat, capsys, f"r{d}", _reply(d), both(_offer("o1", f"r{d}", row=1)), d) for d in (9, 10)]
    assert got == [(0, 1), (0, 0), (0, 0)] and seat.sb.writes == []
    assert [h["reason"] for h in _held(seat)] == ["row 1 of the tab dates it 2026-10-08, its papers 2026-10-05"]


def test_an_offer_entered_from_its_email_is_not_new_again_from_its_letter(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    letter = docx(f"October 4, 2026\nRe: Dana Example\n{OFFER}\nSample Mutual")
    said = both(_offer("l1", "o1", row=1, date="2026-10-04", date_words="October 4, 2026"))
    got = [
        _slot(seat, capsys, "o1", carrier_email(OFFER, 5), both(_offer("o1")), 5),
        _slot(seat, capsys, "l1", letter, said, 6, ext=".docx"),
    ]
    later = _offer("l1", "o1", "r9", row=1, date="2026-10-04", date_words="October 4, 2026")
    got.append(_slot(seat, capsys, "r9", _reply(9), both(later), 9))
    assert got == [(1, 0), (0, 1), (0, 0)] and len(seat.sb.writes) == 1


def test_an_offer_a_tab_the_firm_keeps_lacks_is_told_once(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch, {"row": 0, "offer_amount": "9000", "offer_date": "2026-09-01"}, details="Ours.")
    got = [_slot(seat, capsys, "o1", carrier_email(OFFER, 5), both(_offer("o1")), 5)]
    got += [_slot(seat, capsys, f"r{d}", _reply(d), both(_offer("o1", f"r{d}")), d) for d in (9, 10)]
    assert got == [(1, 1), (0, 0), (0, 0)] and seat.sb.writes == []


def test_what_readers_still_do_not_agree_on_repeats_to_smd_and_never_to_the_firm(tmp_path, monkeypatch, capsys):
    def reads(*fids: str) -> list[dict[str, Any]]:
        return [listed(_offer(*fids)), listed(_offer(*fids, date="2026-10-04", date_words="October 4, 2026"))]

    seat = _seat(tmp_path, monkeypatch)
    got = [_slot(seat, capsys, "o1", carrier_email(OFFER, 5), reads("o1"), 5)]
    got.append(_slot(seat, capsys, "r9", _reply(9), reads("o1", "r9"), 9))
    assert got == [(1, 1), (0, 1)]


def test_readers_naming_one_row_that_holds_the_amount_on_two_days_email_the_firm_nothing(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch, {"row": 0, "offer_amount": "15000", "offer_date": "2026-10-08"})
    reads = [listed(_offer("o1", row=1)), listed(_offer("o1", row=1, date="2026-10-04", date_words="October 4, 2026"))]
    assert _slot(seat, capsys, "o1", carrier_email(OFFER, 5), reads, 8) == (0, 1)


def test_a_new_offer_of_the_same_sum_later_is_entered_and_emailed(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    first = _slot(seat, capsys, "o1", carrier_email(OFFER, 5), both(_offer("o1")), 5)
    again = _slot(seat, capsys, "o2", carrier_email(OFFER, 9), both(_offer("o2", date="2026-10-09")), 9)
    assert (first, again) == ((1, 0), (1, 0)) and len(seat.sb.writes) == 2


def test_a_row_the_tab_keeps_refusing_is_the_firms_once(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    monkeypatch.setattr(seat.sb, "add_negotiation_rows", lambda *a, **k: {"status": "refused", "reason": "locked"})
    got = [_slot(seat, capsys, "o1", carrier_email(OFFER, 5), both(_offer("o1")), 5)]
    got.append(_slot(seat, capsys, "r9", _reply(9), both(_offer("o1", "r9")), 9))
    assert got == [(1, 1), (0, 1)]


# -- a page nobody could read ------------------------------------------------------------------------------


def _scan() -> bytes:
    """A PDF whose one page has no text layer."""
    return make_pdf([""])


def _email_with_scan(body: str = "Please see attached.") -> bytes:
    m = EmailMessage(policy=SMTP)
    m["From"], m["To"] = "Casey Adjuster <casey@carrier.example>", "Pat Lawyer <pat@firmlaw.example>"
    m["Date"], m["Subject"] = datetime(2026, 10, 5, 17, tzinfo=timezone.utc), "Dana Example"
    m.set_content(body)
    m.add_attachment(_scan(), maintype="application", subtype="pdf", filename="Letter.pdf")
    return m.as_bytes()


@pytest.mark.parametrize(("blob", "ext"), [(_scan, ".pdf"), (_email_with_scan, ".eml")])
def test_a_scan_no_reader_names_reaches_smd_once_and_the_firm_never(tmp_path, monkeypatch, capsys, blob, ext):
    seat = _seat(tmp_path, monkeypatch)
    got = [_slot(seat, capsys, "s1", blob(), both(), 5, ext=ext)]
    got.append(_slot(seat, capsys, "r9", carrier_email("Please call me.", 9), both(), 9))
    assert got == [(0, 1), (0, 0)]
    assert [(h["file_id"], h["reason"]) for h in _held(seat)] == [("s1", NO_TEXT)]


@pytest.mark.parametrize("form", ["on the tab", "told before", "set aside"])
def test_a_new_scan_on_a_reply_that_quotes_an_old_offer_reaches_smd(tmp_path, monkeypatch, capsys, form):
    """Both readers name the reply, and nothing they say of it is held or entered."""
    kept = {"row": 0, "offer_amount": "9000", "offer_date": "2026-09-01"}
    seat = _seat(tmp_path, monkeypatch, *([kept] if form == "told before" else []), details="Ours.")
    _slot(seat, capsys, "o1", carrier_email(OFFER, 5), both(_offer("o1")), 5)
    said = {
        "on the tab": both(_offer("o1", "r9", row=1)),
        "told before": both(_offer("o1", "r9")),
        "set aside": both(asides=[aside([("r9", 0)], "second_hand")]),
    }[form]
    assert _slot(seat, capsys, "r9", _email_with_scan(), said, 9) == (0, 1)
    assert (_held(seat)[-1]["file_id"], _held(seat)[-1]["reason"]) == ("r9", NO_TEXT)


def test_a_scan_beside_an_offer_that_is_entered_is_not_told(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    assert _slot(seat, capsys, "o1", _email_with_scan(OFFER), both(_offer("o1", about_words="Dana Example")), 5) == (
        1,
        0,
    )


def test_a_scan_a_reader_sets_aside_is_told_once(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    said = both(asides=[aside([("s1", 0)], "cannot_tell")])
    assert _slot(seat, capsys, "s1", _email_with_scan(), said, 5) == (0, 1)


def test_a_scan_beside_an_offer_held_for_another_reason_is_told_apart_from_it(tmp_path, monkeypatch, capsys):
    kept = {"row": 0, "offer_amount": "9000", "offer_date": "2026-09-01"}
    seat = _seat(tmp_path, monkeypatch, kept, details="Ours.")
    said = both(_offer("o1", about_words="Dana Example"))
    assert _slot(seat, capsys, "o1", _email_with_scan(OFFER), said, 5) == (1, 1)
    assert [h["reason"] for h in _held(seat)] == [FIRM_KEEPS, NO_TEXT]
    assert seat.client.alerts[-1]["detail"].endswith(
        "1 event left off; matter 200123; 1 paper could not be read in full"
    )
    assert _slot(seat, capsys, "r9", carrier_email("Please call me.", 9), both(), 9) == (0, 0)


def test_the_plan_counts_every_paper_with_text_missing_new_and_earlier(tmp_path, monkeypatch, capsys):
    """An empty file, a scan, an email whose attachment is one; then the empty file tried again and
    the other two as earlier papers."""
    seat = _seat(tmp_path, monkeypatch)
    for fid, blob, ext in (("e1", b"", ".pdf"), ("s1", _scan(), ".pdf"), ("s2", _email_with_scan(), ".eml")):
        seat.sb.add_file(fid, f"Offer {fid}", blob, "2026-10-05T18:00:00Z", ext=ext)
    seat.sb.add_file("o1", "Offer o1", carrier_email(OFFER, 5), "2026-10-05T18:00:00Z")
    first = seat.submit()
    seat.take(first)
    plan = seat.plan(first, capsys)
    assert plan["not_read"] == 3
    assert seat.enter(first, seat.record(first, plan, both(), failed=("e1",)), capsys)[0] == 0
    assert seat.client.alerts[-1]["detail"].endswith("matter 200123; 2 papers could not be read in full")
    seat.sb.add_file("r9", "Offer r9", _reply(9), "2026-10-09T18:00:00Z")
    plan = seat.plan(seat.submit(), capsys)
    assert ([d["file_id"] for d in plan["documents"]], plan["not_read"]) == (["e1", "r9"], 3)


def test_a_paper_that_never_opens_stays_counted_after_its_last_try(tmp_path, monkeypatch, capsys):
    """Three tries, then it is an earlier paper with no text to hand the readers: still not read."""
    seat = _seat(tmp_path, monkeypatch)
    seat.sb.add_file("e1", "Offer e1", b"", "2026-10-05T18:00:00Z", ext=".pdf")
    counts, new = [], []
    for k in range(5):
        seat.sb.add_file(f"r{k}", f"Offer r{k}", _reply(k + 6), f"2026-10-{k + 6:02d}T18:00:00Z")
        job = seat.submit()
        seat.take(job)
        plan = seat.plan(job, capsys)
        new.append("e1" in [d["file_id"] for d in plan["documents"]])
        counts.append(plan["not_read"])
        assert seat.enter(job, seat.record(job, plan, both(), failed=("e1",) if new[-1] else ()), capsys)[0] == 0
    assert (new, counts) == ([True, True, True, False, False], [1, 1, 1, 1, 1])


@pytest.mark.parametrize("opens", [True, False])
def test_an_unread_email_saved_near_an_offer_is_told_to_smd_once_and_never_to_the_firm(
    tmp_path, monkeypatch, capsys, opens
):
    """One whose attachment is a scan, and one no try opens: read only for when it was saved, counted like any other."""
    seat = _seat(tmp_path, monkeypatch)
    seat.sb.add_file("o1", "Offer o1", carrier_email(OFFER, 5), "2026-10-05T18:00:00Z")
    seat.sb.add_file("x1", "Lunch Friday", _email_with_scan() if opens else b"", "2026-10-05T18:20:00Z")
    offer, told, texts = _offer("o1", about_words="Dana Example"), [], []
    for n in range(5):
        before = len(seat.client.alerts)
        job, _dry = seat.run(both(*([] if n else [offer])), capsys, failed=() if opens or n > 2 else ("x1",))
        told += [(n, a["detail"]) for a in seat.client.alerts[before:]]
        texts += [x["text"] for x in seat.notices(job)]
    ((when, detail),) = told
    assert when == (0 if opens else 2)
    assert detail.endswith("0 events left off; matter 200123; 1 paper could not be read in full")
    assert len(texts) == 1 and "$15,000" in texts[0]


def test_two_scans_nobody_has_read_are_two_papers(tmp_path, monkeypatch, capsys):
    """An earlier paper saved twice is given once, by its words; these have none, so nothing says they are one."""
    seat = _seat(tmp_path, monkeypatch)
    for fid in ("s1", "s2"):
        seat.sb.add_file(fid, f"Offer {fid}", _scan(), "2026-10-05T18:00:00Z", ext=".pdf")
    seat.run(both(), capsys)
    seat.sb.add_file("r9", "Offer r9", _reply(9), "2026-10-09T18:00:00Z")
    plan = seat.plan(seat.submit(), capsys)
    assert ({d["file_id"] for d in plan["earlier"]}, plan["not_read"]) == ({"s1", "s2"}, 2)
