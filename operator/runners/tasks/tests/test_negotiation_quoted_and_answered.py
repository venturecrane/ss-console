"""The firm's own demand found where no email of ours is saved: quoted inside another email, answered by the other
side, or only mentioned (``tasks.negotiation.votes``). Every case runs the real take, plan, writer and broker ledger
(``negotiation_ws_kit``). Every matter, name, amount and sentence here is invented."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import pytest
from negotiation_ws_kit import M1, Seat, aside, both, docx, eml, event, multi

from tasks import arrivals
from tasks.negotiation import state as state_mod, votes
from tasks.negotiation.enter_outcomes import ANSWERED_TWICE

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


def _quoted(*at: tuple[str, int], date: str = "2026-10-05", **more: Any) -> dict[str, Any]:
    sent = {"by": "email", "file": at[0][0], "message": at[0][1], "words": "casey@carrier.example"}
    return event(list(at), DEMAND, "demand", 250000, date, **{"sent": sent, **more})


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
    head = ("From: Pat Lawyer", "To: Casey Adjuster", "Date: Mon, 5 Oct 2026 09:00:00 -0700")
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
    ],
)
def test_a_quoted_header_that_does_not_show_the_sending_enters_nothing_and_smd_hears(
    tmp_path, monkeypatch, capsys, head, why
):
    seat = _seat(tmp_path, monkeypatch)
    _save(seat, "c1", _mail(FIRM, LEE, 19, f"Please save this.{_block(*head)}"))
    sent = {"by": "email", "file": "c1", "message": 1, "words": "pat@firmlaw.example"}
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


def test_an_undated_demand_takes_the_day_the_answering_letter_gives_it(tmp_path, monkeypatch, capsys):
    """The answer is a letter enclosed in an email, and the demand's day is only in the words that answer it."""
    seat = _seat(tmp_path, monkeypatch)
    words = "Your demand of October 5, 2026 is rejected."
    _save(seat, "d1", _letter(""), ext=".docx")
    when = datetime(2026, 10, 20, 17, tzinfo=timezone.utc)
    _save(seat, "a1", multi(CARRIER, FIRM, when, "Please see attached.", f"October 19, 2026\nDana Example\n{words}"))
    seat.run(both(_answered(words=words, message=1)), capsys)
    assert _demands(seat) == [("250000", "2026-10-05")] and seat.client.alerts == []


@pytest.mark.parametrize(
    ("letter", "reply", "wrong", "why"),
    [
        ("October 5, 2026", _mail(CARRIER, FIRM, 20, "We have your file."), {}, "not in that message"),
        ("October 5, 2026", _mail(FIRM, CARRIER, 20, ANSWER), {}, "names no message of the other side's"),
        ("October 5, 2026", _mail(CARRIER, FIRM, 2, ANSWER), {}, "dated before"),
        ("", _mail(CARRIER, FIRM, 20, ANSWER), {}, "no paper prints its day"),
        ("", _mail(CARRIER, FIRM, 20, ANSWER), {"date": "2026-10-20", "date_words": "2026-10-20"}, "no paper prints"),
        ("", _mail(CARRIER, FIRM, 20, f"On October 20, 2026 {ANSWER}"),
         {"date": "2026-10-20", "date_words": "October 20, 2026", "words": f"On October 20, 2026 {ANSWER}"},
         "no paper prints"),
        ("October 5, 2026", _mail(CARRIER, FIRM, 20, ANSWER), {"words": "We have"}, "not in that message"),
    ],
)  # fmt: skip
def test_an_answer_the_papers_do_not_show_enters_nothing_and_smd_hears(
    tmp_path, monkeypatch, capsys, letter, reply, wrong, why
):
    seat = _seat(tmp_path, monkeypatch)
    _save(seat, "d1", _letter(letter), ext=".docx")
    _save(seat, "a1", reply)
    seat.run(both(_answered(**wrong)), capsys)
    (reason,) = _reasons(seat)
    assert _demands(seat) == [] and why in reason


def test_the_demand_itself_is_never_its_own_answer(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    _save(seat, "d1", _letter(), ext=".docx")
    seat.run(both(_answered(at="d1", words=DEMAND)), capsys)
    assert _demands(seat) == [] and len(_reasons(seat)) == 1


def test_an_answered_demand_whose_amount_the_tab_holds_on_another_day_is_smds(tmp_path, monkeypatch, capsys):
    """Both readers miss the row, which is dated the day the demand went out and not the day it prints."""
    seat = _seat(tmp_path, monkeypatch, {"row": 0, "demand_amount": "250000", "demand_date": "2026-10-06"})
    _save(seat, "d1", _letter(), ext=".docx")
    _save(seat, "a1", _mail(CARRIER, FIRM, 20, ANSWER))
    seat.run(both(_answered()), capsys)
    assert seat.sb.writes == [] and _reasons(seat) == [ANSWERED_TWICE]


def test_one_demand_shown_by_its_email_and_by_an_answer_is_one_row(tmp_path, monkeypatch, capsys):
    """Both readers list it twice, on the day it was sent and on the day its letter prints."""
    seat = _seat(tmp_path, monkeypatch)
    _save(seat, "d1", _letter(), ext=".docx")
    _save(seat, "a1", _mail(CARRIER, FIRM, 20, f"{ANSWER}{_block(HEAD[0], 'Sent: October 6, 2026', HEAD[2])}"))
    seat.run(both(_answered(), _quoted(("a1", 1), date="2026-10-06")), capsys)
    assert _demands(seat) == [("250000", "2026-10-06")] and _reasons(seat) == [ANSWERED_TWICE]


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
