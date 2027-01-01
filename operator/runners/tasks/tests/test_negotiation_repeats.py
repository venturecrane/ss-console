"""One offer over several slots: the firm hears of it once, SMD once, and a page nobody could read reaches SMD.
Every case runs the real take, plan, writer and broker ledger (``negotiation_ws_kit``). Every name is invented."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from email.message import EmailMessage
from email.policy import SMTP
from pathlib import Path
from typing import Any

import pytest
from jobs_testkit import make_pdf
from negotiation_ws_kit import M1, Seat, aside, both, carrier_email, docx, eml, event, listed

from tasks import arrivals
from tasks.negotiation import offer_check, state as state_mod
from tasks.negotiation.enter_outcomes import EARLIER_ONLY, FIRM_KEEPS

NO_TEXT = "a page or attachment has no readable text"
FIRM, CARRIER = "Pat Lawyer <pat@firmlaw.example>", "Casey Adjuster <casey@carrier.example>"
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
    task, _dry = seat.run(lists, capsys)
    return len(seat.notices(task)), len(seat.client.alerts) - before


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
        "1 event left off; matter 915260; 1 paper could not be read in full"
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
    assert seat.client.alerts[-1]["detail"].endswith("matter 915260; 2 papers could not be read in full")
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
        task = seat.submit()
        seat.take(task)
        plan = seat.plan(task, capsys)
        new.append("e1" in [d["file_id"] for d in plan["documents"]])
        counts.append(plan["not_read"])
        assert seat.enter(task, seat.record(task, plan, both(), failed=("e1",) if new[-1] else ()), capsys)[0] == 0
    assert (new, counts) == ([True, True, True, False, False], [1, 1, 1, 1, 1])


# -- an agreed event of papers saved earlier alone ----------------------------------------------------------------

COUNTER = "We can offer $15,000 in answer to your demand."


def _old_paper(
    tmp_path, monkeypatch, *rows: dict[str, Any], sender: str = CARRIER, to: str = FIRM, said: str = COUNTER
) -> Seat:
    """An offer paper an earlier run read, and nobody was told of."""
    seat = _seat(tmp_path, monkeypatch, *rows)
    blob = eml(sender, to, datetime(2026, 10, 5, 17, tzinfo=timezone.utc), f"{said} Dana Example. Sample Mutual")
    seat.sb.add_file("o1", "Offer o1", blob, "2026-10-05T18:00:00Z")
    arrivals.commit("negotiation", M1, seat.sb.list_files(M1), data=seat.state)
    return seat


def _later_slot(seat: Seat, capsys: Any, lists: Any, day: int = 9) -> tuple[int, int]:
    """A slot whose only new paper says nothing of it."""
    return _slot(seat, capsys, f"n{day}", carrier_email(f"Please call me. Dana Example. {day}", day), lists, day)


def _counter(**more: Any) -> dict[str, Any]:
    return event([("o1", 0)], COUNTER, "counter_offer", 15000, "2026-10-05", **more)


DEMAND_ROW = {"row": 0, "demand_amount": "40000", "demand_date": "2026-10-01"}


def test_an_agreed_offer_of_an_earlier_paper_no_row_holds_is_smds_once(tmp_path, monkeypatch, capsys):
    seat = _old_paper(tmp_path, monkeypatch, DEMAND_ROW)
    lists = both(_counter(answers_row=1))
    assert _later_slot(seat, capsys, lists, 9) == (0, 1)
    (hold,) = _held(seat)
    assert (hold["reason"], hold["cents"], hold["date"]) == (EARLIER_ONLY, 1_500_000, "2026-10-05")
    assert hold["matter_number"] == "915260" and hold["files"] == ["o1"]
    assert "1 event left off; matter 915260" in str(seat.client.alerts[0]) + str(seat.client.audit)
    for day in (10, 11):
        assert _later_slot(seat, capsys, lists, day) == (0, 0)
    assert len(_held(seat)) == 1 and seat.sb.writes == []


@pytest.mark.parametrize("kind", ["counter_offer", "offer", "acceptance"])
def test_what_earlier_papers_alone_show_is_never_entered_however_sure_the_readers_are(
    tmp_path, monkeypatch, capsys, kind
):
    """Both readers called it a counter answering a row with room under it, and it was not one: the matter had settled
    that day, in papers no run was given. So it is SMD's to look at, and the tab and the firm get nothing."""
    settled = "We can settle the claim for $15,000."
    seat = _old_paper(tmp_path, monkeypatch, DEMAND_ROW, said=settled)
    said = event([("o1", 0)], settled, kind, 15000, "2026-10-05", answers_row=1)
    assert [_later_slot(seat, capsys, both(said), day) for day in (9, 10)] == [(0, 1), (0, 0)]
    assert seat.sb.writes == [] and [h["reason"] for h in _held(seat)] == [EARLIER_ONLY]


def test_our_own_figure_of_an_earlier_paper_is_told_once_as_well(tmp_path, monkeypatch, capsys):
    """Ours, for no amount, and named as a row that lacks it."""
    said = "We demand the policy limits."
    row = {"row": 0, "offer_amount": "9000", "offer_date": "2026-10-01"}
    seat = _old_paper(tmp_path, monkeypatch, row, sender=FIRM, to=CARRIER, said=said)
    ours = event([("o1", 0)], said, "demand", None, "2026-10-05", limits=True, row=1)
    assert [_later_slot(seat, capsys, both(ours), day) for day in (9, 10)] == [(0, 1), (0, 0)]


@pytest.mark.parametrize("date", ["2026-10-05", "2026-10-02"])
@pytest.mark.parametrize("named", [1, None])
def test_an_earlier_papers_offer_that_a_row_holds_is_told_to_no_one(tmp_path, monkeypatch, capsys, date, named):
    """Its amount on the tab, whatever the day, whether or not the readers name the row."""
    seat = _old_paper(tmp_path, monkeypatch, {"row": 0, "offer_amount": "15000", "offer_date": date})
    assert _later_slot(seat, capsys, both(_counter(row=named))) == (0, 0) and _held(seat) == []


def test_an_earlier_papers_offer_entered_from_a_new_copy_in_the_same_slot_is_told_to_no_one(
    tmp_path, monkeypatch, capsys
):
    seat = _old_paper(tmp_path, monkeypatch)
    new = event([("n9", 0)], OFFER, "offer", 15000, "2026-10-09")
    assert _slot(seat, capsys, "n9", carrier_email(f"{OFFER} Dana Example", 9), both(_counter(), new), 9) == (1, 0)
    assert _held(seat) == []


@pytest.mark.parametrize(
    "lists",
    [
        both(asides=[aside([("o1", 0)], "not_on_tab", 15000)]),  # only mentioned
        [listed(_counter()), listed()],  # one reader alone
        both(_counter() | {"amount": 16000}),  # both, and the paper does not print it
    ],
)
def test_what_the_readers_do_not_settle_of_an_earlier_paper_says_nothing(tmp_path, monkeypatch, capsys, lists):
    seat = _old_paper(tmp_path, monkeypatch)
    assert _later_slot(seat, capsys, lists) == (0, 0) and _held(seat) == []


def _told(**more: Any) -> dict[str, Any]:
    return {"matter_id": M1, "file_id": "o1", "tab": 1, "side": "theirs", "kind": "offer", "cents": 1_500_000,
            "date": "2026-10-05", "row": None, "reason": "another", **more}  # fmt: skip


@pytest.mark.parametrize(
    ("hold", "told"),
    [
        (_told(), True),  # for any reason
        (_told(date="", tab=None, kind="mention", file_id="m1"), True),
        (_told(date=""), True),  # the readers did not agree on its day then
        ({"matter_id": M1, "file_id": "o1", "amount": 15000, "date": "2026-10-05", "reason": "x"}, True),  # an old hold
        (_told(cents=1_600_000), False),
        (_told(side="ours"), False),
        (_told(tab=2), False),
        (_told(date="2026-09-05"), False),
        (_told(date="", kind="acceptance"), False),
        (_told(matter_id="other"), False),
    ],
)
def test_an_earlier_papers_offer_smd_already_heard_of_is_not_told_again(tmp_path, monkeypatch, capsys, hold, told):
    seat = _old_paper(tmp_path, monkeypatch)
    state_mod.dump(seat.state / state_mod.HELD, [hold])
    assert _later_slot(seat, capsys, both(_counter())) == (0, 0 if told else 1)


def test_an_earlier_papers_offer_smd_took_back_is_not_told(tmp_path, monkeypatch, capsys):
    seat = _old_paper(tmp_path, monkeypatch)
    gone = {"status": "cleared", "plaintiff_index": 0, "clears": {"offer_amount": "15000", "offer_date": "2026-10-05"}}
    state_mod.dump(seat.state / state_mod.TAKEN_BACK, {M1: [gone]})
    assert _later_slot(seat, capsys, both(_counter())) == (0, 0)


def test_an_email_given_as_background_that_the_next_slot_reads_is_not_told_as_an_earlier_paper(
    tmp_path, monkeypatch, capsys
):
    """Saved beside the new paper under a name that says nothing, and not looked at yet: it waits to be read as new."""
    seat = _seat(tmp_path, monkeypatch)
    seat.sb.add_file("e1", "Dana 10-09", carrier_email(f"{OFFER} Dana Example", 9), "2026-10-09T18:10:00Z")
    offer = event([("e1", 0)], OFFER, "offer", 15000, "2026-10-09")
    assert _later_slot(seat, capsys, both(offer)) == (0, 0) and _held(seat) == []


@pytest.mark.parametrize("earlier_hold", [None, {"amount": 15000}, {"cents": 1_500_000}])
def test_one_figure_offered_to_two_plaintiffs_is_told_once_for_each_tab(tmp_path, monkeypatch, capsys, earlier_hold):
    """The firm takes the second plaintiff's row off after SMD heard of the first's. ``earlier_hold``: what an earlier
    release kept of another day's offer in the same letter, with no side."""
    seat = _old_paper(tmp_path, monkeypatch)
    row = {"row": 0, "offer_amount": "15000", "offer_date": "2026-10-05"}
    seat.sb.tabs[M1][1] = {"name": "Lee Example", "rows": {0: row}, "details": "Entered 9/1/26."}
    old = [{"matter_id": M1, "file_id": "o1", "date": "2026-09-05", "reason": EARLIER_ONLY, **earlier_hold}] if earlier_hold else []  # fmt: skip
    state_mod.dump(seat.state / state_mod.HELD, old)
    lists = both(_counter(tab=1), _counter(tab=2))
    got = [_later_slot(seat, capsys, lists, 9)]
    seat.sb.tabs[M1][1]["rows"].clear()
    got += [_later_slot(seat, capsys, lists, day) for day in (10, 11, 12, 13)]
    assert got == [(0, 1), (0, 1), (0, 0), (0, 0), (0, 0)]
    assert _held(seat)[: len(old)] == old and [h["tab"] for h in _held(seat)[len(old) :]] == [1, 2]


@pytest.mark.parametrize(("kind", "cents"), [("counter_offer", 15000), ("acceptance", 15000), ("offer", 16000)])
def test_a_later_mention_of_what_smd_was_told_of_an_earlier_paper_is_not_told(
    tmp_path, monkeypatch, capsys, kind, cents
):
    """Only the same figure is known: a mention of another amount is still told."""
    seat = _old_paper(tmp_path, monkeypatch)
    said = _counter() | {"kind": kind}
    assert _later_slot(seat, capsys, both(said), 9) == (0, 1)
    mention = both(said, asides=[aside([("n10", 0)], "not_on_tab", cents)])
    blob = carrier_email(f"As to the ${cents:,} we wrote of, please call. Dana Example", 10)
    assert _slot(seat, capsys, "n10", blob, mention, 10) == (0, int(cents != 15000))
    assert len(_held(seat)) == 1 + int(cents != 15000)


# -- holds the release before this one saved ----------------------------------------------------------------------

#: What main at 119fccb91 wrote to held.json when its own code ran ``_before_the_release``.
SAVED = json.loads((Path(__file__).parent / "fixtures" / "negotiation_held_119fccb91.json").read_text())


def _before_the_release(seat: Seat, capsys: Any) -> dict[str, Any]:
    """An offer on a tab the firm keeps, a figure only mentioned, one the readers do not settle, and a scan. Returns
    the offer."""
    offer = _offer("o1")
    _slot(seat, capsys, "o1", carrier_email(f"{OFFER} Dana Example", 5), both(offer), 5)
    mention = aside([("o2", 0)], "not_on_tab", 22000)
    _slot(
        seat, capsys, "o2", carrier_email("As to the $22,000 we wrote of, please call.", 6), both(asides=[mention]), 6
    )
    alone = event([("o3", 0)], "We offer $18,000.", "offer", 18000, "2026-10-07")
    _slot(seat, capsys, "o3", carrier_email("We offer $18,000. Dana Example", 7), [listed(alone), listed()], 7)
    _slot(seat, capsys, "s1", _scan(), both(), 8, ext=".pdf")
    return offer


def test_what_the_release_before_told_smd_is_not_told_again_and_none_of_it_is_lost(tmp_path, monkeypatch, capsys):
    kept = {"row": 0, "offer_amount": "9000", "offer_date": "2026-09-01"}
    seat = _seat(tmp_path, monkeypatch, kept, details="Ours.")
    offer = _before_the_release(seat, capsys)
    written_now = _held(seat)
    state_mod.dump(seat.state / state_mod.HELD, SAVED)
    got = []
    for day in (11, 12):
        new = f"n{day}"
        again = offer | {"sources": [*offer["sources"], *aside([(new, 0)], "")["sources"]]}
        settled = event([("o3", 0)], "We offer $18,000.", "offer", 18000, "2026-10-07")
        mention = aside([(new, 0)], "not_on_tab", 22000)
        blob = carrier_email(f"As to the $22,000 we wrote of, please call. {OFFER} {day}", day)
        # The offer from its own earlier paper alone, then named in the new one as well.
        lists = both(offer if day == 11 else again, settled, asides=[mention])
        got.append(_slot(seat, capsys, new, blob, lists, day))
    assert got == [(0, 0), (0, 0)] and _held(seat) == SAVED
    offer_check.remember(seat.state, written_now)
    assert _held(seat) == SAVED and len(SAVED) == 4
