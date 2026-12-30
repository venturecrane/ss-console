"""The firm's own demand found where no email of ours is saved: quoted inside another email, answered by the other
side, or only mentioned (``tasks.negotiation.votes``). Every case runs the real take, plan, writer and broker ledger
(``negotiation_ws_kit``). Every matter, name, amount and sentence here is invented."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import pytest
from negotiation_ws_kit import M1, Seat, aside, both, docx, eml, event, listed, multi

from tasks import arrivals
from tasks.negotiation import state as state_mod, votes
from tasks.negotiation.votes import SECOND_HAND

FIRM, CARRIER = "Pat Lawyer <pat@firmlaw.example>", "Casey Adjuster <casey@carrier.example>"
LEE = "Lee Clerk <lee@firmlaw.example>"
DEMAND = "Dana Example demands $250,000 to resolve this claim."
ANSWER = "We have reviewed your demand and cannot accept it."


def _seat(tmp_path, monkeypatch, *rows: dict[str, Any]) -> Seat:
    seat = Seat(tmp_path, monkeypatch)
    seat.sb.matter(rows=rows, details="Entered 9/1/26 from the offer letters." if rows else None)
    arrivals.commit("negotiation", M1, [], data=seat.state)
    return seat


def _save(seat: Seat, fid: str, blob: bytes, day: int = 20, ext: str = ".eml") -> None:
    seat.sb.add_file(fid, f"Demand {fid}", blob, f"2026-10-{day:02d}T18:00:00Z", ext=ext)


def _mail(sender: str, to: str, day: int, body: str) -> bytes:
    return eml(sender, to, datetime(2026, 10, day, 17, tzinfo=timezone.utc), body)


def _block(*lines: str, body: str = DEMAND) -> str:
    return "\r\n\r\n" + "\r\n".join(lines) + f"\r\n\r\n{body}"


HEAD = (f"From: {FIRM}", "Sent: Monday, October 5, 2026 9:00 AM", f"To: {CARRIER}", "Subject: Dana Example")


def _demands(seat: Seat) -> list[tuple[Any, Any]]:
    return [(r.get("demand_amount"), r.get("demand_date")) for r in seat.sb.tabs[M1][0]["rows"].values()]


def _reasons(seat: Seat) -> list[str]:
    return [h["reason"] for h in state_mod.load(seat.state / state_mod.HELD, [])]


# -- quoted, with its own header --------------------------------------------------------------------------------


def _quoted(*at: tuple[str, int], date: str = "2026-10-05", amount: int = 250000, **more: Any) -> dict[str, Any]:
    sent = {"by": "email", "file": at[0][0], "message": at[0][1], "words": "casey@carrier.example"}
    return event(list(at), more.pop("said", DEMAND), "demand", amount, date, **{"sent": sent, **more})


def test_a_demand_quoted_twice_in_one_chain_is_one_row_dated_by_its_own_header(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    chain = _block(f"From: {CARRIER}", "Sent: October 12, 2026", f"To: {FIRM}", body="Noted.") + _block(*HEAD)
    _save(seat, "c1", _mail(FIRM, LEE, 19, f"Please save this.{chain}"))
    _save(seat, "c2", _mail(CARRIER, FIRM, 20, f"Following up.{_block(*HEAD)}"))
    job, _dry = seat.run(both(_quoted(("c1", 2), ("c2", 1))), capsys)
    assert _demands(seat) == [("250000", "2026-10-05")]
    assert seat.notices(job) == [] and seat.client.alerts == []


def test_a_quoted_header_with_names_and_no_addresses_shows_the_sending(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    seat.sb.staff.append(("Lee", "Clerk"))
    head = ("From: Pat Lawyer", "To: Casey Adjuster", "Cc: Lee Clerk", "Date: Mon, 5 Oct 2026 09:00:00 -0700")
    _save(seat, "c1", _mail(CARRIER, FIRM, 20, f"We are reviewing it.{_block(*head)}"))
    sent = {"by": "email", "file": "c1", "message": 1, "words": "Casey Adjuster"}
    seat.run(both(_quoted(("c1", 1), sent=sent)), capsys)
    assert _demands(seat) == [("250000", "2026-10-05")] and seat.client.alerts == []


@pytest.mark.parametrize(
    ("head", "why"),
    [
        ((HEAD[0], HEAD[1], HEAD[3]), "does not show the firm sending it"),  # no To
        ((HEAD[0], "Sent:", HEAD[2]), "not in its messages"),  # no day
        ((HEAD[0], HEAD[1].replace("5,", "7,"), HEAD[2]), "not in its messages"),  # another day than the readers give
        ((HEAD[0], HEAD[1], f"To: {LEE}"), "contradicts the side"),  # inside the firm
        ((f"From: {CARRIER}", HEAD[1], HEAD[2]), "contradicts the side"),
        (("From:", HEAD[1], HEAD[2]), "does not show the firm sending it"),
        (("From: Pat Lawyer", HEAD[1], "To: Lee Clerk"), "does not show the firm sending it"),
        (("From: Pat Lawyer", HEAD[1], "To: Clerk, Lee", "Cc: Example Law Group LLP"), "does not show the firm"),
    ],
)
def test_a_quoted_header_that_does_not_show_the_sending_enters_nothing_and_smd_hears(
    tmp_path, monkeypatch, capsys, head, why
):
    seat = _seat(tmp_path, monkeypatch)
    seat.sb.staff.append(("Lee", "Clerk"))
    _save(seat, "c1", _mail(FIRM, LEE, 19, f"Please save this.{_block(*head)}"))
    sent = {"by": "email", "file": "c1", "message": 1, "words": "dated: "}
    seat.run(both(_quoted(("c1", 1), sent=sent)), capsys)
    (reason,) = _reasons(seat)
    assert _demands(seat) == [] and why in reason


def test_a_quoted_demand_already_on_its_row_is_never_a_second_one(tmp_path, monkeypatch, capsys):
    row = {"row": 0, "demand_amount": "250000", "demand_date": "2026-10-05"}
    for n, said in enumerate((1, None)):  # the readers name the row, or both miss it
        seat = _seat(tmp_path / str(n), monkeypatch, row)
        _save(seat, "c1", _mail(FIRM, LEE, 19, f"Please save this.{_block(*HEAD)}"))
        seat.run(both(_quoted(("c1", 1), row=said)), capsys)
        assert seat.sb.writes == [] and len(_reasons(seat)) == n


# -- answered by the other side ------------------------------------------------------------------------------------


def _answered(at: str = "a1", words: str = ANSWER, message: int = 0, **more: Any) -> dict[str, Any]:
    sent = {"by": "answered", "file": at, "message": message, "words": words}
    said = {"date_words": "October 5, 2026", "sent": sent, **more}
    return event([("d1", 0), (at, message)], DEMAND, "demand", 250000, said.pop("date", "2026-10-05"), **said)


def _letter(day: str = "October 5, 2026") -> bytes:
    return docx(f"{day}\nRe: Dana Example\n{DEMAND}\nExample Law Group LLP")


def test_a_demand_the_other_side_answers_is_entered_on_the_day_it_prints(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    _save(seat, "d1", _letter(), ext=".docx")
    _save(seat, "a1", _mail(CARRIER, FIRM, 20, ANSWER))
    job, _dry = seat.run(both(_answered()), capsys)
    assert _demands(seat) == [("250000", "2026-10-05")]
    assert seat.notices(job) == [] and seat.client.alerts == []


def test_a_demand_saved_before_its_answer_is_entered_when_the_answer_comes(tmp_path, monkeypatch, capsys):
    """Set aside as not sent when it was new; the answer alone is new, and the readers name it only as the proof."""
    seat = _seat(tmp_path, monkeypatch)
    _save(seat, "d1", _letter(), 6, ext=".docx")
    seat.run(both(asides=[aside([("d1", 0)], "not_sent", 250000, firm=True)]), capsys)
    assert seat.sb.writes == [] and seat.client.alerts == []
    _save(seat, "a1", _mail(CARRIER, FIRM, 20, ANSWER))
    said = _answered()
    said["sources"] = said["sources"][:1]
    seat.run(both(said), capsys)
    assert _demands(seat) == [("250000", "2026-10-05")] and seat.client.alerts == []


def _enclosed(day: int, letter: str, sender: str = CARRIER, to: str = FIRM) -> bytes:
    return multi(sender, to, datetime(2026, 10, day, 17, tzinfo=timezone.utc), "Please see attached.", letter)


def test_a_letter_enclosed_in_the_other_sides_email_answers(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    _save(seat, "d1", _letter(), ext=".docx")
    _save(seat, "a1", _enclosed(20, f"October 19, 2026\nDana Example\n{ANSWER}"))
    seat.run(both(_answered(message=1)), capsys)
    assert _demands(seat) == [("250000", "2026-10-05")] and seat.client.alerts == []


OTHERS, WORDS, EARLY, NO_DAY = (
    "no message of the other side's",
    "not in that message",
    "not dated on or after",
    ("does not print that day itself"),
)
RECEIVED = "Your demand, received October 7, 2026, is rejected."
UNSIGNED = f"Dana Example\n{ANSWER}"


def _said(words: str, day: str = "2026-10-05", printed: str = "October 5, 2026", **more: Any) -> dict[str, Any]:
    return {"words": words, "date": day, "date_words": printed, **more}


@pytest.mark.parametrize(
    ("letter", "reply", "ext", "said", "why"),
    [
        # what it says
        ("October 5, 2026", _mail(CARRIER, FIRM, 20, "We have your file."), ".eml", _said(ANSWER), WORDS),
        ("October 5, 2026", _mail(CARRIER, FIRM, 20, ANSWER), ".eml", _said("We have"), WORDS),
        # who wrote it, and to whom
        ("October 5, 2026", _mail(FIRM, CARRIER, 20, ANSWER), ".eml", _said(ANSWER), OTHERS),
        ("October 5, 2026", _mail(FIRM, LEE, 19, "FYI" + _block("From: Lee Clerk", HEAD[1], "To: Pat Lawyer", body=ANSWER)),
         ".eml", _said(ANSWER, message=1), OTHERS),
        ("October 5, 2026", _mail(FIRM, LEE, 19, "FYI" + _block("From: Clerk, Lee M.", HEAD[1], "To: Pat", body=ANSWER)),
         ".eml", _said(ANSWER, message=1), OTHERS),
        ("October 5, 2026", _mail(FIRM, LEE, 19, "FYI" + _block("From:", HEAD[1], HEAD[2], body=ANSWER)),
         ".eml", _said(ANSWER, message=1), OTHERS),
        ("October 5, 2026", _mail(FIRM, LEE, 19, "FYI" + _block(f"From: {CARRIER}", HEAD[1], "To:", body=ANSWER)),
         ".eml", _said(ANSWER, message=1), OTHERS),
        ("October 5, 2026", _enclosed(20, UNSIGNED, FIRM, LEE), ".eml", _said(ANSWER, message=1), OTHERS),
        # when
        ("October 5, 2026", _mail(CARRIER, FIRM, 2, ANSWER), ".eml", _said(ANSWER), EARLY),
        ("October 5, 2026", _enclosed(2, UNSIGNED), ".eml", _said(ANSWER, message=1), EARLY),
        ("October 5, 2026", _mail(FIRM, LEE, 19, "FYI" + _block(f"From: {CARRIER}", "Sent: yesterday", HEAD[2], body=ANSWER)),
         ".eml", _said(ANSWER, message=1), EARLY),
        # a day only the answer gives, the letter printing none, or another
        ("October 5, 2026", _mail(CARRIER, FIRM, 20, RECEIVED), ".eml",
         _said(RECEIVED, "2026-10-07", "October 7, 2026"), NO_DAY),
        ("", _mail(CARRIER, FIRM, 20, ANSWER), ".eml", _said(ANSWER), NO_DAY),
        ("", docx(f"October 19, 2026\n{UNSIGNED}"), ".docx",
         _said(f"October 19, 2026 {UNSIGNED}", "2026-10-19", "October 19, 2026"), NO_DAY),
        ("", _mail(CARRIER, FIRM, 20, ANSWER), ".eml", _said(ANSWER, "2026-10-20", "2026-10-20"), NO_DAY),
        ("", _mail(CARRIER, FIRM, 20, RECEIVED), ".eml", _said(RECEIVED, "2026-10-07", "October 7, 2026"), NO_DAY),
        ("", _enclosed(20, f"October 19, 2026\nDana Example\n{ANSWER}"), ".eml",
         _said(f"October 19, 2026 Dana Example {ANSWER}", "2026-10-19", "October 19, 2026", message=1), NO_DAY),
    ],
)  # fmt: skip
def test_an_answer_the_papers_do_not_show_enters_nothing_and_smd_hears(
    tmp_path, monkeypatch, capsys, letter, reply, ext, said, why
):
    seat = _seat(tmp_path, monkeypatch)
    seat.sb.staff.append(("Lee", "Clerk"))
    _save(seat, "d1", _letter(letter), ext=".docx")
    _save(seat, "a1", reply, ext=ext)
    seat.run(both(_answered(**said)), capsys)
    (reason,) = _reasons(seat)
    assert _demands(seat) == [] and why in reason


def test_a_carriers_letter_saved_alone_answers_and_its_own_offer_goes_in_too(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    offer = "Sample Mutual offers $15,000 to settle for Dana Example."
    _save(seat, "d1", _letter(), ext=".docx")
    _save(seat, "a1", docx(f"October 19, 2026\n{ANSWER}\n{offer}"), ext=".docx")
    theirs = event([("a1", 0)], offer, "offer", 15000, "2026-10-19", date_words="October 19, 2026")
    seat.run(both(_answered(), theirs), capsys)
    assert _demands(seat) == [("250000", "2026-10-05"), (None, None)] and seat.client.alerts == []


FOLLOW_UP = "We have not had your response to our demand of $250,000."


@pytest.mark.parametrize(
    "right",
    [
        listed(asides=[aside([("d1", 0)], "not_sent", 250000, firm=True)]),  # it calls no letter an answer
        # it calls that letter the answer, and elsewhere says the firm wrote it
        listed(_answered(words=FOLLOW_UP), asides=[aside([("a1", 0)], "second_hand", 250000, firm=True)]),
        listed(asides=[aside([("a1", 0)], "second_hand", 250000, firm=True)]),
    ],
)
def test_our_own_letter_saved_alone_is_no_answer_when_one_reader_says_whose_it_is(tmp_path, monkeypatch, capsys, right):
    seat = _seat(tmp_path, monkeypatch)
    _save(seat, "d1", _letter(), ext=".docx")
    _save(seat, "a1", docx(f"October 12, 2026\nDana Example\n{FOLLOW_UP}\nExample Law Group LLP"), ext=".docx")
    seat.run([listed(_answered(words=FOLLOW_UP)), right], capsys)
    assert seat.sb.writes == [] and len(seat.client.alerts) == 1


def test_a_lone_letter_answers_nothing_when_a_row_of_ours_has_that_day(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch, {"row": 0, "demand_amount": "225000", "demand_date": "2026-10-05"})
    _save(seat, "d1", _letter(), ext=".docx")
    _save(seat, "a1", docx(f"October 19, 2026\n{UNSIGNED}"), ext=".docx")
    seat.run(both(_answered()), capsys)
    assert seat.sb.writes == [] and _reasons(seat) == [SECOND_HAND]


def test_the_demand_itself_is_never_its_own_answer(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    _save(seat, "d1", _letter(), ext=".docx")
    seat.run(both(_answered(at="d1", words=DEMAND)), capsys)
    assert _demands(seat) == [] and len(_reasons(seat)) == 1


# -- nothing of ours in the way of a figure shown at second hand -----------------------------------------------------


OTHER_FIGURE = "Dana Example demands $225,000 to resolve this claim."


@pytest.mark.parametrize("by", ["quoted", "answered"])
@pytest.mark.parametrize(
    ("amount", "day", "enters"),
    [
        ("250000", "2026-10-02", False),  # the same amount, on another day
        ("225000", "2026-10-05", False),  # another amount, on the same day: a copy that was altered
        (None, "2026-10-05", False),  # that day, with no amount
        ("225000", "2026-09-05", True),  # another demand
    ],
)
def test_a_row_of_ours_with_its_amount_or_its_day_is_in_its_way(tmp_path, monkeypatch, capsys, by, amount, day, enters):
    """Both readers miss the row."""
    seat = _seat(tmp_path, monkeypatch, {"row": 0, "demand_amount": amount, "demand_date": day})
    _save(seat, "d1", _letter(), ext=".docx")
    _save(seat, "a1", _mail(CARRIER, FIRM, 20, f"{ANSWER}{_block(*HEAD)}"))
    seat.run(both(_answered() if by == "answered" else _quoted(("a1", 1))), capsys)
    assert (len(seat.sb.writes), _reasons(seat)) == ((1, []) if enters else (0, [SECOND_HAND]))


def test_their_figure_of_that_amount_or_day_is_not_in_its_way(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch, {"row": 0, "offer_amount": "250000", "offer_date": "2026-10-05"})
    _save(seat, "a1", _mail(CARRIER, FIRM, 20, f"{ANSWER}{_block(*HEAD)}"))
    offer = "Sample Mutual offers $15,000 to settle for Dana Example."
    _save(seat, "o1", _mail(CARRIER, FIRM, 5, offer), 5)
    seat.run(both(_quoted(("a1", 1)), event([("o1", 0)], offer, "offer", 15000, "2026-10-05")), capsys)
    assert len(_demands(seat)) == 3 and seat.client.alerts == []


@pytest.mark.parametrize(
    ("day", "body", "amount"),
    [("October 6, 2026 12:30 AM", DEMAND, 250000), ("October 5, 2026 9:00 AM", OTHER_FIGURE, 225000)],
)
def test_a_quoted_copy_unlike_our_own_saved_email_never_makes_a_second_row(
    tmp_path, monkeypatch, capsys, day, body, amount
):
    """The copy's clock is a day on, or its figure was altered; both readers list it as another demand."""
    seat = _seat(tmp_path, monkeypatch)
    _save(seat, "c1", _mail(FIRM, CARRIER, 5, DEMAND))
    _save(seat, "c2", _mail(CARRIER, FIRM, 20, f"{ANSWER}{_block(HEAD[0], f'Sent: {day}', HEAD[2], body=body)}"))
    copy = _quoted(("c2", 1), date=f"2026-10-0{day[8]}", said=body, amount=amount)
    seat.run(both(_quoted(("c1", 0)), copy), capsys)
    assert _demands(seat) == [("250000", "2026-10-05")] and _reasons(seat) == [SECOND_HAND]


def test_two_second_hand_proofs_of_one_amount_on_two_days_enter_neither(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    _save(seat, "d1", _letter(), ext=".docx")
    _save(seat, "a1", _mail(CARRIER, FIRM, 20, f"{ANSWER}{_block(HEAD[0], 'Sent: October 6, 2026', HEAD[2])}"))
    seat.run(both(_answered(), _quoted(("a1", 1), date="2026-10-06")), capsys)
    assert _demands(seat) == [] and _reasons(seat) == [SECOND_HAND] * 2


# -- only mentioned ------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("why", votes.MENTIONS)
def test_an_old_demand_only_mentioned_is_smds_once_however_many_papers_mention_it(tmp_path, monkeypatch, capsys, why):
    seat = _seat(tmp_path, monkeypatch)
    said = "Please respond to the $250,000 demand we made this spring. Dana Example."
    for n in range(2):
        _save(seat, f"m{n}", _mail(FIRM, CARRIER, 8 + n, f"{said} Copy {n}"), 8 + n)
    mentions = [aside([(f"m{n}", 0)], why, 250000, firm=True) for n in range(2)]
    seat.run(both(asides=mentions), capsys)
    for day in (11, 12):
        _save(seat, f"m{day}", _mail(FIRM, CARRIER, day, f"{said} Again {day}"), day)
        seat.run(both(asides=[aside([(f"m{day}", 0)], why, 250000, firm=True)]), capsys)
    assert seat.sb.writes == [] and len(_reasons(seat)) == len(seat.client.alerts) == 1
    _save(seat, "x1", _mail(FIRM, CARRIER, 13, "Our earlier $90,000 demand stands. Dana Example."), 13)
    seat.run(both(asides=[aside([("x1", 0)], why, 90000, firm=True)]), capsys)
    assert len(seat.client.alerts) == 2  # another figure is another thing


def test_a_mention_of_a_figure_the_tab_holds_or_with_no_figure_is_silent(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch, {"row": 0, "demand_amount": "250000", "demand_date": "2026-09-01"})
    _save(seat, "m1", _mail(FIRM, CARRIER, 8, "Our $250,000 demand is still open. Dana Example."), 8)
    said = [aside([("m1", 0)], "second_hand", amount, firm=True) for amount in (250000, None)]
    seat.run(both(asides=said), capsys)
    assert seat.sb.writes == [] and seat.client.alerts == []


def test_only_an_earlier_mention_of_the_same_sides_figure_keeps_a_mention_from_smd(tmp_path, monkeypatch, capsys):
    """An acceptance with a condition, then their offer mentioned, then our demand: one amount, three things."""
    seat = _seat(tmp_path, monkeypatch)
    papers = [
        (CARRIER, "Subject to approval we accept $100,000.", "conditional_acceptance"),
        (CARRIER, "Our $100,000 offer of last week stands.", "not_on_tab"),
        (FIRM, "Our $100,000 demand to your driver stands.", "second_hand"),
    ]
    for n, (who, body, why) in enumerate(papers):
        to = FIRM if who == CARRIER else CARRIER
        _save(seat, f"m{n}", _mail(who, to, 8 + n, f"{body} Dana Example."), 8 + n)
        seat.run(both(asides=[aside([(f"m{n}", 0)], why, 100000, firm=who == FIRM)]), capsys)
        assert len(_reasons(seat)) == n + 1
    _save(seat, "m9", _mail(CARRIER, FIRM, 12, "Our $100,000 offer still stands. Dana Example."), 12)
    seat.run(both(asides=[aside([("m9", 0)], "not_on_tab", 100000)]), capsys)
    assert len(_reasons(seat)) == 3


def test_both_sides_mentions_of_one_amount_in_one_run_are_two_things(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    _save(seat, "m1", _mail(CARRIER, FIRM, 12, "Our $100,000 offer stands. Dana Example."), 12)
    _save(seat, "m2", _mail(FIRM, CARRIER, 13, "Our $100,000 demand stands. Dana Example."), 13)
    said = [aside([("m1", 0)], "not_on_tab", 100000), aside([("m2", 0)], "not_on_tab", 100000, firm=True)]
    seat.run(both(asides=said), capsys)
    assert len(_reasons(seat)) == 2
