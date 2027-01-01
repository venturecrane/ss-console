"""What a looked-at email makes of an event already had (``enter_outcomes``, ``had``), of a look that gives no answer,
and of a letter saved beside the email that sent it: the firm hears of one thing once, and no offer is lost. Over the
real take, plan, writer and broker ledger (``negotiation_ws_kit``). Every matter, name and amount is invented."""

from __future__ import annotations

from email.message import EmailMessage
from typing import Any

import pytest
from jobs_testkit import make_pdf
from negotiation_ws_kit import M1, aside, both, carrier_email, docx, eml, event, listed, multi
from test_negotiation_look import (
    _QUOTE,
    AT,
    CARRIER,
    FIRM,
    M2,
    OFFER,
    _amounts,
    _asked,
    _given,
    _offer,
    _save,
    _seat,
    _slot,
    _state,
)

from tasks.negotiation import had, state as state_mod

BEFORE = "2026-10-01"
KEPT = {"row": 0, "demand_amount": "60000", "demand_date": "2026-09-01"}


def _since(seat: Any, day: str = BEFORE) -> None:
    """Emails were first looked at on ``day``, before these were saved: none is old news."""
    state_mod.dump(seat.state / state_mod.MOVES, {state_mod.SINCE: day})


def _held(seat: Any) -> list[dict[str, Any]]:
    return state_mod.load(seat.state / state_mod.HELD, [])


def _thread(day: int, said: str = "Any response for Dana Example?") -> bytes:
    return carrier_email(f"{said}{_QUOTE}{OFFER}", day)


def _read(seat: Any, capsys: Any, fid: str, blob: bytes, day: int, lists: Any) -> int:
    """One email saved, said yes to, and read: how many emails the firm is sent."""
    _save(seat, fid, blob, day)
    first, _plan, _dry = _slot(seat, capsys, {fid: True})
    task, _plan, _dry = _slot(seat, capsys, {}, lists)
    return len(seat.notices(first)) + len(seat.notices(task))


def _split(fid: str, message: int = 0, **other: Any) -> list[dict[str, Any]]:
    """The two readers give the offer and differ in ``other``."""
    one = _offer(fid, message)
    return [listed(one), listed(one | other)]


# -- old news -------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("sources", "told"),
    [
        ([("e1", 1), ("e1", 0)], 0),  # the thread states it, the email's own words only speak of it
        ([("e1", 1), ("e2", 0)], 0),  # another new email speaks of it
        ([("e1", 0), ("e1", 1)], 1),  # the email states it itself, over a thread that has it too
    ],
    ids=["spoken-of", "by-another", "stated"],
)
def test_old_news_is_judged_by_the_message_that_states_the_terms(tmp_path, monkeypatch, capsys, sources, told):
    seat = _seat(tmp_path, monkeypatch)
    said = "We received your offer of $15,000 for Dana Example. " + (OFFER if told else "")
    date = "2026-10-19" if told else "2026-10-05"
    _save(seat, "e2", carrier_email("We received the $15,000 offer for Dana Example.", 19), 19)
    _slot(seat, capsys, {"e2": True})
    ev = event(sources, OFFER, "offer", 15000, date)
    assert _read(seat, capsys, "e1", _thread(19, said), 19, both(ev)) == told
    assert _amounts(seat) == ["15000"]


@pytest.mark.parametrize("other", [{"date": "2026-10-04"}, {"row": 1}], ids=["day", "row"])
def test_old_news_the_readers_do_not_settle_is_smds_alone(tmp_path, monkeypatch, capsys, other):
    seat = _seat(tmp_path, monkeypatch)
    seat.sb.matter(M1, "915260", rows=[KEPT], details="Entered 9/1/26 from the offer letters.")
    assert _read(seat, capsys, "e1", _thread(9), 9, _split("e1", 1, **other)) == 0
    assert seat.sb.writes == [] and _held(seat) != []


# -- once ------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("row", "named", "firm"),
    [(KEPT, None, 1), ({"row": 0, "offer_amount": "15000", "offer_date": "2026-10-06"}, 1, 0)],
    ids=["a-tab-the-firm-keeps", "the-row-has-another-day"],
)
def test_one_offer_quoted_by_three_emails_that_share_no_paper_is_told_once(
    tmp_path, monkeypatch, capsys, row, named, firm
):
    """FALSIFIER: ask for a shared paper, and every reply in the thread emails the firm and SMD again."""
    seat = _seat(tmp_path, monkeypatch)
    _since(seat)
    seat.sb.matter(M1, "915260", rows=[row], details="Firm notes")
    got = [_read(seat, capsys, "e1", carrier_email(OFFER, 5), 5, both(_offer("e1") | {"row": named}))]
    got += [
        _read(seat, capsys, f"r{d}", _thread(d), d, both(_offer(f"r{d}", 1) | {"row": named})) for d in (7, 9)
    ]  # fmt: skip
    assert got == [firm, 0, 0] and len(_held(seat)) == 1 and seat.sb.writes == []


def test_another_offer_of_the_same_sum_is_still_told(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    _since(seat)
    seat.sb.matter(M1, "915260", rows=[KEPT], details="Firm notes")
    got = [_read(seat, capsys, f"e{d}", carrier_email(OFFER, d), d, both(_offer(f"e{d}", 0, f"2026-10-{d:02d}")))
           for d in (5, 9)]  # fmt: skip
    assert got == [1, 1] and len(_held(seat)) == 2


@pytest.mark.parametrize("tab", ["entered", "kept"])
def test_an_offer_the_firm_heard_of_is_not_told_again_when_the_readers_then_differ(tmp_path, monkeypatch, capsys, tab):
    """FALSIFIER: judge a split on its own, and the firm is asked to check an offer it was already sent."""
    seat = _seat(tmp_path, monkeypatch)
    _since(seat)
    if tab == "kept":
        seat.sb.matter(M1, "915260", rows=[KEPT], details="Firm notes")
    split = _split("e2", 1, date="2026-10-04")
    got = [
        _read(seat, capsys, "e1", carrier_email(OFFER, 5), 5, both(_offer("e1"))),
        _read(seat, capsys, "e2", _thread(7), 7, split),
        _read(seat, capsys, "e3", _thread(9), 9, _split("e3", 1, row=1)),
    ]
    assert got == [1, 0, 0] and len(_held(seat)) >= 2


def test_a_split_the_firm_never_heard_of_silences_nothing(tmp_path, monkeypatch, capsys):
    """One reader alone gave it first: SMD's. When both give it, the firm is told."""
    seat = _seat(tmp_path, monkeypatch)
    _since(seat)
    got = [_read(seat, capsys, "e1", carrier_email(OFFER, 5), 5, [listed(_offer("e1")), listed()]),
           _read(seat, capsys, "e2", _thread(7), 7, _split("e2", 1, date="2026-10-04"))]  # fmt: skip
    assert got == [0, 1]


@pytest.mark.parametrize(("why", "amount"), [("our_acceptance", 15000), ("cannot_tell", 22000)])
def test_a_set_aside_smd_heard_of_is_not_raised_by_the_next_reply(tmp_path, monkeypatch, capsys, why, amount):
    seat = _seat(tmp_path, monkeypatch)
    said = f"The figure for Dana Example is ${amount:,}."
    for d in (6, 7, 9):
        blob = carrier_email(f"{said}{_QUOTE}{said}", d)
        lists = both(asides=[aside([(f"e{d}", 1)], why, amount, why == "our_acceptance")])
        assert _read(seat, capsys, f"e{d}", blob, d, lists) == 0
    assert len(_held(seat)) == 1


# -- taken back --------------------------------------------------------------------------------------------------------


def _took(seat: Any, date: str = "2026-10-05") -> None:
    gone = {"offer_amount": "15000", "offer_date": date, "note": "Per 'Offer.eml'"}
    took = {"at": "x", "by": "pat", "plaintiff_index": 0, "row": 1, "clears": gone, "status": "cleared"}
    state_mod.dump(seat.state / state_mod.TAKEN_BACK, {M1: [took]})


@pytest.mark.parametrize("other", [{"row": 1}, {"date": "2026-10-04"}], ids=["row", "day"])
def test_a_split_over_an_offer_smd_took_back_is_smds_alone(tmp_path, monkeypatch, capsys, other):
    seat = _seat(tmp_path, monkeypatch)
    _since(seat)
    _took(seat)
    assert _read(seat, capsys, "e1", carrier_email(OFFER, 5), 5, _split("e1", **other)) == 0
    assert _held(seat) != [] and _amounts(seat) == []


def test_a_split_over_a_later_offer_of_the_sum_smd_took_back_reaches_the_firm(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    _since(seat)
    _took(seat)
    one = _offer("e1", 0, "2026-10-09")
    assert _read(seat, capsys, "e1", carrier_email(OFFER, 9), 9, [listed(one), listed(one | {"row": 1})]) == 1


def test_what_smd_took_back_of_one_plaintiff_is_not_anothers(tmp_path, monkeypatch):
    seat = _seat(tmp_path, monkeypatch)
    _took(seat)
    day = "2026-10-05"
    of = [had.taken_back(seat.state, M1, {"plaintiff_index": n}, "theirs", 1_500_000, day) for n in (0, 1)]
    assert of == [True, False]


# -- never silent about a new one ------------------------------------------------------------------------------------


@pytest.mark.parametrize("why", ["conditional_acceptance", "cannot_tell", "changes_earlier"])
def test_a_second_set_aside_of_the_same_sum_in_its_own_email_reaches_smd(tmp_path, monkeypatch, capsys, why):
    """FALSIFIER: know a set-aside by its amount alone, and a second acceptance on other conditions reaches nobody."""
    seat = _seat(tmp_path, monkeypatch)
    _since(seat)
    for d, terms in ((6, "she indemnifies us"), (15, "the liens are waived")):
        blob = carrier_email(f"We accept the $100,000 demand of Dana Example if {terms}.", d)
        _read(seat, capsys, f"e{d}", blob, d, both(asides=[aside([(f"e{d}", 0)], why, 100000)]))
    assert [h["file_id"] for h in _held(seat)] == ["e6", "e15"]


def test_two_insurers_offers_alike_in_sum_and_day_both_reach_smd(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    _since(seat)
    seat.sb.matter(M1, "915260", rows=[KEPT], details="Firm notes")
    for fid, payer in (("e1", "Sample Mutual"), ("e2", "Other Mutual")):
        _read(seat, capsys, fid, carrier_email(OFFER, 5), 5, both(_offer(fid) | {"payer": payer}))
    assert [h["file_id"] for h in _held(seat)] == ["e1", "e2"]


def test_the_same_sum_offered_again_reaches_the_firm_when_one_reader_lists_the_first_too(tmp_path, monkeypatch, capsys):
    """FALSIFIER: count every day a reader gives though they agree on one, and the new offer reads as the old."""
    seat = _seat(tmp_path, monkeypatch)
    _since(seat)
    first = _read(seat, capsys, "e1", carrier_email(OFFER, 5), 5, both(_offer("e1")))
    new, old = _offer("e2", 0, "2026-10-15"), _offer("e1") | {"row": 1}
    lists = [listed(old, new), listed(new | {"row": 1})]
    assert (first, _read(seat, capsys, "e2", carrier_email(OFFER, 15), 15, lists)) == (1, 1)


def test_a_new_offer_of_a_sum_smd_took_back_reaches_the_firm_though_its_day_is_unsettled(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    _since(seat)
    _took(seat)
    one = _offer("e2", 0, "2026-10-15")
    lists = [listed(one), listed(one | {"date": "2026-10-14"})]
    assert _read(seat, capsys, "e2", carrier_email(OFFER, 15), 15, lists) == 1


@pytest.mark.parametrize("first", [0, 1])
def test_which_reader_is_listed_first_decides_nothing(tmp_path, monkeypatch, capsys, first):
    seat = _seat(tmp_path, monkeypatch)
    _since(seat, "2026-10-04")
    lists = _split("e1", 1, date="2026-10-01")
    assert _read(seat, capsys, "e1", _thread(9), 9, [lists[first], lists[1 - first]]) == 1


# -- a look that gives no answer ---------------------------------------------------------------------------------------


def test_an_email_asked_about_three_times_with_no_answer_is_read(tmp_path, monkeypatch, capsys):
    """FALSIFIER: wait for an answer for ever, and one bad email at the head of the line stops every later look."""
    seat = _seat(tmp_path, monkeypatch, M2)
    _save(seat, "e1", carrier_email(OFFER, 5))
    _save(seat, "e2", carrier_email("Hello.", 5), mid=M2)
    seen = []
    for n in range(1, 4):
        _task, plan, _dry = _slot(seat, capsys, {"e1": None})  # e2 was not carried by the call
        tries = _state(seat, state_mod.ATTEMPTS)
        assert tries.pop(state_mod.wait_key(M2, "e2")) == n  # one more check of waiting, and no try
        seen.append((_asked(plan), tries))
    assert seen == [(["e1", "e2"], {"look:e1": 1}), (["e1", "e2"], {"look:e1": 2}), (["e1", "e2"], {})]
    task, plan, _dry = _slot(seat, capsys, {}, both(_offer("e1")))
    assert (plan["planned"], _asked(plan)) == (["e1"], ["e2"])
    assert _amounts(seat) == ["15000"] and len(seat.notices(task)) == 1


@pytest.mark.parametrize("answer", [True, False])
def test_an_answer_after_two_tries_ends_the_count(tmp_path, monkeypatch, capsys, answer):
    seat = _seat(tmp_path, monkeypatch)
    _save(seat, "e1", carrier_email("Hello.", 5))
    for said in (None, None, answer):
        _slot(seat, capsys, {"e1": said})
    assert _state(seat, state_mod.ATTEMPTS) == {}
    assert _state(seat, state_mod.MOVES).get(M1) == (["e1"] if answer else None)


def test_a_matter_taken_out_leaves_no_try_behind(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    _save(seat, "e1", carrier_email("Hello.", 5))
    _slot(seat, capsys, {"e1": None})
    assert state_mod.purge_matter(seat.state, M1)["attempts"] == 1 and _state(seat, state_mod.ATTEMPTS) == {}


# -- what the look is shown --------------------------------------------------------------------------------------------


@pytest.mark.parametrize("pages", [1, 3])
def test_a_scan_with_no_words_is_said_to_have_no_text(tmp_path, pages):
    m = EmailMessage()
    m["From"], m["To"], m["Date"], m["Subject"] = CARRIER, FIRM, AT, "CLM-0042"
    m.set_content("Correspondence attached.")
    blob = make_pdf([""] * pages)
    m.add_attachment(blob, maintype="application", subtype="pdf", filename="Scan_0042.pdf")
    assert "no readable text" in _given(m.as_bytes(), tmp_path)


def test_a_letter_with_words_keeps_them(tmp_path):
    assert OFFER in _given(multi(CARRIER, FIRM, AT, "Attached.", OFFER), tmp_path)


# -- a letter and the email that sent it --------------------------------------------------------------------------------

DEMAND = "Our client demands $250,000 to resolve this claim."


def _letter(seat: Any, name: str, words: str) -> None:
    letter = docx(f"October 5, 2026\nRe: Dana Example\n{words}\nPat Lawyer")
    seat.sb.add_file("l1", name, letter, "2026-10-05T18:00:00Z", ext=".docx")


def test_a_demand_and_the_email_that_sent_it_are_read_together_and_the_email_adds_nothing(
    tmp_path, monkeypatch, capsys
):
    """FALSIFIER: leave the email for the next slot, and the letter alone does not show the demand went out."""
    seat = _seat(tmp_path, monkeypatch)
    _letter(seat, "Demand letter", DEMAND)
    _save(seat, "e1", eml(FIRM, CARRIER, AT, f"Attached. Dana Example. {DEMAND}"))
    sent = {"by": "email", "file": "e1", "message": 0, "words": "Attached."}
    said = event([("l1", 0)], DEMAND, "demand", 250000, "2026-10-05", date_words="October 5, 2026", sent=sent)
    _task, plan, _dry = _slot(seat, capsys, {"e1": True}, both(said))
    assert (plan["planned"], [d["file_id"] for d in plan["earlier"]], _asked(plan)) == (["l1"], ["e1"], ["e1"])
    rows = seat.sb.tabs[M1][0]["rows"]
    assert [(r["demand_amount"], r["demand_date"]) for r in rows.values()] == [("250000", "2026-10-05")]
    writes, held = len(seat.sb.writes), len(_held(seat))
    own = event([("e1", 0)], DEMAND, "demand", 250000, "2026-10-05",
                sent=sent | {"words": "Attached."}, row=1)  # fmt: skip
    task, plan, _dry = _slot(seat, capsys, {}, both(own))
    assert (plan["planned"], [d["file_id"] for d in plan["earlier"]]) == (["e1"], ["l1"])
    assert (len(seat.sb.writes), seat.notices(task), len(_held(seat))) == (writes, [], held)


def test_an_offer_with_its_nearby_email_that_cannot_be_entered_is_told_to_the_firm_once(tmp_path, monkeypatch, capsys):
    """FALSIFIER: take a nearby email for a paper the firm heard of when it was new, and it hears of neither."""
    seat = _seat(tmp_path, monkeypatch)
    seat.sb.matter(M1, "915260", rows=[KEPT], details="Ours.")
    _save(seat, "o1", carrier_email(OFFER, 5), name="Offer")
    _save(seat, "e1", carrier_email(OFFER, 5))
    said = event([("o1", 0), ("e1", 0)], OFFER, "offer", 15000, "2026-10-05")
    task, _plan, _dry = _slot(seat, capsys, {"e1": True}, both(said))
    (notice,) = seat.notices(task)
    assert notice["status"] == "not_entered" and "$15,000" in notice["text"]
    task, plan, _dry = _slot(seat, capsys, {}, both(_offer("e1")))
    assert plan["planned"] == ["e1"] and seat.notices(task) == [] and len(_held(seat)) == 1


@pytest.mark.parametrize("answer", [True, False])
def test_an_offer_found_only_in_the_nearby_email_is_entered_from_it_at_the_next_slot(
    tmp_path, monkeypatch, capsys, answer
):
    """FALSIFIER: let the look's no stand over a reader who found the offer there, and it is entered nowhere."""
    seat = _seat(tmp_path, monkeypatch)
    _since(seat)
    _letter(seat, "Settlement letter", "Please see the attached.")
    _save(seat, "e1", carrier_email(OFFER, 5))
    task, _plan, _dry = _slot(seat, capsys, {"e1": answer}, both(_offer("e1")))
    assert _amounts(seat) == [] and seat.notices(task) == []
    task, plan, _dry = _slot(seat, capsys, {}, both(_offer("e1")))
    assert plan["planned"] == ["e1"] and _amounts(seat) == ["15000"] and len(seat.notices(task)) == 1


def test_many_nearby_emails_take_no_offers_place_and_come_after_the_offer_papers(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    _save(seat, "dem", carrier_email("Our demand.", 1), 1, name="Demand letter")
    _slot(seat, capsys)
    _save(seat, "o1", carrier_email(OFFER, 5), name="Offer")
    for n in range(30):
        seat.sb.add_file(f"m{n:02d}", "CLM-0042", carrier_email(f"note {n}", 5), f"2026-10-05T18:{n + 1:02d}:00Z")
    seat.sb.add_file("far", "CLM-0042", carrier_email("note", 5), "2026-10-05T19:01:00Z")
    _task, plan, _dry = _slot(seat, capsys)
    assert plan["planned"] == ["o1"]
    # The nearest first after the offer papers: what the readers have no room for goes from the end.
    assert [d["file_id"] for d in plan["earlier"]] == ["dem", *(f"m{n:02d}" for n in range(19))]


def test_one_email_saved_near_two_matters_offers_keeps_neither_out(tmp_path, monkeypatch, capsys):
    """FALSIFIER: count a nearby email as this run's own, and the two offers read as one saved to two matters."""
    seat = _seat(tmp_path, monkeypatch, M2)
    lists = {}
    for mid, fid, amount in ((M1, "o1", 15000), (M2, "o2", 22000)):
        words = f"We are authorized to offer ${amount:,} to resolve all claims of Dana Example."
        _save(seat, fid, carrier_email(words, 5), mid=mid, name="Offer")
        _save(seat, f"e-{fid}", carrier_email("Our letters are attached.", 5), mid=mid)
        lists[mid] = both(event([(fid, 0), (f"e-{fid}", 0)], words, "offer", amount, "2026-10-05"))
    task, _plan, _dry = _slot(seat, capsys, {}, lists)
    assert (_amounts(seat), _amounts(seat, M2)) == (["15000"], ["22000"]) and len(seat.notices(task)) == 2
