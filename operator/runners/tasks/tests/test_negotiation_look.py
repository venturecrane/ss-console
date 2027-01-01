"""Every newly saved email is looked at, whatever it is called (``tasks.negotiation.look``): what the look is given,
and, over the real take, plan, writer and broker ledger (``negotiation_ws_kit``), what each answer makes of the email.
Every matter, name, amount and sentence here is invented."""

from __future__ import annotations

import json
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest
from jobs_testkit import make_pdf
from negotiation_ws_kit import ENV, M1, Seat, aside, both, carrier_email, docx, eml, event, multi

from tasks import arrivals, workspace_plan
from tasks.negotiation import (
    doc_text,
    enter_outcomes,
    look,
    plan_budget,
    plan_by_workspace as pbw,
    state as state_mod,
    text as text_mod,
    view as view_mod,
)
from tasks.workspace_write import Transient

FIRM = "Pat Lawyer <pat@firmlaw.example>"
CARRIER = "Casey Adjuster <casey@carrier.example>"
AT = datetime(2026, 10, 5, 17, tzinfo=timezone.utc)
OFFER = "We are authorized to offer $15,000 to resolve all claims."
AGREED = "This confirms our agreement to settle for $42,500, inclusive of all liens."
REFUSED = "I spoke with the adjuster by phone. They will not pay our demand and made no counter."

_QUOTE = "\r\n\r\nFrom: Casey Adjuster <casey@carrier.example>\r\nSent: Monday, October 5, 2026 9:12 AM\r\n"
_QUOTE += "To: Pat Lawyer <pat@firmlaw.example>\r\nSubject: CLM-0042\r\n\r\n"
FORWARD = f"FYI, please save.\r\n\r\n---------- Forwarded message ---------{_QUOTE}{OFFER}"
CHATTER = "\r\n\r\n".join(f"Following up on the lost wage records, item {n}. Thank you." for n in range(60))
THREAD = f"Thanks, received.\r\n\r\n{CHATTER}{_QUOTE}{AGREED}"


def _given(blob: bytes, tmp_path: Path) -> str:
    path = tmp_path / "e.eml"
    path.write_bytes(blob)
    return look.item(text_mod.text_of(path, ".eml", lambda _png: "")[0])


# -- THE FALSIFIER: the sentence that decides is in front of the look, whatever shape the email has ----------------


@pytest.mark.parametrize(
    ("blob", "decides"),
    [
        (eml(CARRIER, FIRM, AT, OFFER), OFFER),  # named by a claim number, the offer in its own message
        (eml(FIRM, CARRIER, AT, f"Our figure is $60,000.{_QUOTE}{OFFER}"), OFFER),  # the firm's figure over the offer
        (eml(FIRM, FIRM, AT, REFUSED), REFUSED),  # named by a client and a date: a refusal with no figure
        (eml(FIRM, FIRM, AT, FORWARD), OFFER),
        (eml(CARRIER, FIRM, AT, THREAD), AGREED),  # saved once, at the end of a long thread
        (multi(CARRIER, FIRM, AT, "Please see attached.", f"October 5, 2026\nRe: Dana Example\n{OFFER}"), OFFER),
    ],
    ids=["claim-number", "reply-over-offer", "refusal", "forward", "thread-saved-once", "in-the-letter"],
)
def test_the_sentence_that_decides_is_what_the_look_is_given(blob: bytes, decides: str, tmp_path: Path) -> None:
    given = _given(blob, tmp_path)
    assert " ".join(decides.split()) in " ".join(given.split())


def test_the_look_is_given_the_start_of_a_long_email_and_of_each_attachment(tmp_path: Path) -> None:
    given = _given(multi(CARRIER, FIRM, AT, "word " * 9_000, "line " * 2_000), tmp_path)
    own, letter = given.split("[ATTACHMENT] Letter.docx\n")
    assert len(own.strip()) == look.TEXT_CHARS - 1 or len(own.strip()) == look.TEXT_CHARS
    assert len(letter) == look.ATTACHMENT_CHARS
    assert "no readable text" in look.item("From: a\n\nSee attached.\n\n[ATTACHMENT] release.pdf\n")


# -- what an answer makes of an email, over the whole seat side ------------------------------------------------------

M2 = "22222222-2222-4222-8222-222222222222"
TODAY = "2026-10-20"


def _seat(tmp_path: Path, monkeypatch: Any, *others: str) -> Seat:
    seat = Seat(tmp_path, monkeypatch)
    monkeypatch.setattr(view_mod, "today", lambda: TODAY)
    for mid, number in ((M1, "915260"), *((m, f"93019{n}") for n, m in enumerate(others))):
        seat.sb.matter(mid, number)
        arrivals.commit("negotiation", mid, [], data=seat.state)
    return seat


def _save(seat: Seat, fid: str, blob: bytes, day: int = 5, mid: str = M1, name: str = "CLM-0042") -> None:
    seat.sb.add_file(fid, name, blob, f"2026-10-{day:02d}T18:00:00Z", mid=mid)


def _slot(seat: Seat, capsys: Any, looked: Any = None, lists: Any = ()) -> tuple[str, dict[str, Any], dict[str, Any]]:
    """One slot: (the task, its plan, what its dry run said). ``looked``: the look's answers."""
    task = seat.submit()
    seat.take(task)
    plan = seat.plan(task, capsys)
    rec = seat.record(task, plan, lists or both())
    if looked is not None:
        rec["looked"] = looked
    dry = seat.dry(task, rec, capsys)
    code, out = seat.enter(task, rec, capsys, dry=dry)
    assert code == 0, out
    return task, plan, dry


def _asked(plan: dict[str, Any]) -> list[str]:
    return [e["file_id"] for e in plan["emails"]]


def _offer(fid: str, message: int = 0, date: str = "2026-10-05") -> dict[str, Any]:
    return event([(fid, message)], OFFER, "offer", 15000, date)


def _state(seat: Seat, name: str) -> Any:
    return state_mod.load(seat.state / name, {})


def _amounts(seat: Seat, mid: str = M1) -> list[str]:
    return [r["offer_amount"] for r in seat.sb.tabs[mid][0]["rows"].values()]


def test_an_offer_in_an_email_named_for_a_claim_number_is_entered_and_announced(tmp_path, monkeypatch, capsys):
    """FALSIFIER: choose by names alone, and the offer is on no tab and nobody hears of it."""
    seat = _seat(tmp_path, monkeypatch)
    _save(seat, "e1", carrier_email(OFFER, 5))
    task, plan, _dry = _slot(seat, capsys, {"e1": True})
    assert (plan["planned"], _asked(plan)) == ([], ["e1"]) and OFFER in plan["emails"][0]["text"]
    assert _state(seat, state_mod.MOVES) == {"since": TODAY, M1: ["e1"]}
    assert _state(seat, state_mod.HELD) == {} and seat.notices(task) == []
    del seat.sb.matters[M1]  # it leaves Open: planned once more all the same
    task, plan, _dry = _slot(seat, capsys, {}, both(_offer("e1")))
    assert (plan["planned"], _asked(plan)) == (["e1"], [])
    (notice,) = seat.notices(task)
    assert notice["status"] == "entered" and _amounts(seat) == ["15000"]
    assert _state(seat, state_mod.RETRYING) == {}


def test_a_no_lets_the_email_go_and_only_its_id_is_kept(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    _save(seat, "e1", carrier_email("Please confirm the deposition date.", 5))
    _slot(seat, capsys, {"e1": False})
    assert _state(seat, state_mod.NOT_READ) == {M1: ["e1"]} and _state(seat, state_mod.MOVES) == {"since": TODAY}
    kept = "".join(p.read_text() for p in seat.state.rglob("*.json"))
    assert "deposition" not in kept
    _task, plan, _dry = _slot(seat, capsys)
    assert (plan["planned"], plan["emails"], plan["emails_waiting"]) == ([], [], 0)


@pytest.mark.parametrize("answer", [None, {}, {"someone-elses": True}, "words"])
def test_an_email_with_no_answer_waits_and_holds_no_offer_back(tmp_path, monkeypatch, capsys, answer):
    """A workspace of the release before sends no answers at all; an email no call carried is in none. It counts one more check of waiting, and no failed read or unanswered look."""
    seat = _seat(tmp_path, monkeypatch)
    _save(seat, "o1", carrier_email(OFFER, 5), name="Offer")
    _save(seat, "e1", carrier_email("Hello.", 5))
    task, plan, _dry = _slot(seat, capsys, answer, both(_offer("o1")))
    assert plan["planned"] == ["o1"] and [n["status"] for n in seat.notices(task)] == ["entered"]
    assert [_state(seat, n) for n in (state_mod.MOVES, state_mod.RETRYING)] == [{}, {}]
    tries = _state(seat, state_mod.ATTEMPTS)
    assert tries == {state_mod.wait_key(M1, "e1"): 1} and not {"e1", f"{state_mod.LOOK}e1"} & set(tries)
    _task, plan, _dry = _slot(seat, capsys)
    assert (plan["planned"], _asked(plan)) == ([], ["e1"])


def test_the_emails_of_many_matters_are_taken_in_turn_and_the_rest_are_counted(tmp_path, monkeypatch, capsys):
    """FALSIFIER: take them oldest first across the firm, and one matter's hundreds hold the other's one back."""
    seat = _seat(tmp_path, monkeypatch, M2)
    _save(seat, "o1", carrier_email(OFFER, 5), name="Offer")
    for n in range(look.MOST + 5):
        _save(seat, f"m{n:03d}", carrier_email(f"note {n}", 5))
    _save(seat, "late", carrier_email(OFFER, 9), 9, mid=M2)
    _task, plan, _dry = _slot(seat, capsys, {f"m{n:03d}": False for n in range(look.MOST)}, both(_offer("o1")))
    assert plan["planned"] == ["o1"]  # many plain emails take no offer's place
    assert _asked(plan)[:3] == ["m000", "late", "m001"] and len(_asked(plan)) == look.MOST
    assert plan["emails_waiting"] == 6
    _task, plan, _dry = _slot(seat, capsys)
    assert sorted(_asked(plan)) == ["late", *(f"m{n:03d}" for n in range(look.MOST - 1, look.MOST + 5))]


def test_an_email_a_look_said_moves_money_is_not_passed_over_for_papers_saved_after_it(tmp_path, monkeypatch, capsys):
    """FALSIFIER: read the papers named for an offer first, and a busy day's take every place, slot after slot."""
    monkeypatch.setattr(view_mod.scan_mod, "MAX_DOCS", 20)
    seat = _seat(tmp_path, monkeypatch, M2)
    _save(seat, "e1", carrier_email(OFFER, 5))
    _slot(seat, capsys, {"e1": True})
    for n in range(25):
        _save(seat, f"o{n:02d}", carrier_email(OFFER, 6), 6, mid=M2, name=f"Offer {n}")
    _save(seat, "o-old", carrier_email(OFFER, 4), 4, mid=M2, name="Offer")
    plan = seat.plan(seat.submit(), capsys)
    assert plan["planned"][:3] == ["o-old", "e1", "o00"] and (len(plan["planned"]), plan["left"]) == (20, 7)


def test_a_paper_past_the_most_a_slot_reads_is_read_next_although_its_matter_closed(tmp_path, monkeypatch, capsys):
    """FALSIFIER: remember only the papers a slot tried, and a settlement that waits as its matter closes is lost."""
    seat = _seat(tmp_path, monkeypatch, M2)
    for n in range(view_mod.scan_mod.MAX_DOCS):
        _save(seat, f"o{n:02d}", carrier_email("Our prior offer stands.", 5), mid=M2, name=f"Offer {n}")
    _save(seat, "e1", carrier_email(OFFER, 5), 6, name="Offer")
    _task, plan, _dry = _slot(seat, capsys)
    assert "e1" not in plan["planned"] and plan["left"] == 1
    del seat.sb.matters[M1]
    _task, plan, _dry = _slot(seat, capsys, {}, both(_offer("e1")))
    assert plan["planned"] == ["e1"] and _amounts(seat) == ["15000"]
    assert _state(seat, state_mod.RETRYING) == {}


def _fails(monkeypatch: Any, fid: str, fault: Exception) -> None:
    whole = doc_text.fetch

    def fetch(s: Any, mid: str, f: dict[str, Any], scratch: Any) -> Any:
        if f["id"] == fid:
            raise fault
        return whole(s, mid, f, scratch)

    monkeypatch.setattr(doc_text, "fetch", fetch)


def test_an_email_that_cannot_be_fetched_now_has_three_tries_and_stops_nothing(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    _save(seat, "o1", carrier_email(OFFER, 5), name="Offer")
    _save(seat, "e1", b"")
    _fails(monkeypatch, "e1", Transient("could not be fetched now"))
    counted = []
    for n in range(3):
        task, plan, _dry = _slot(seat, capsys, {}, both(_offer("o1")))
        counted.append((plan["emails"], plan["not_read"]))
        assert (len(seat.notices(task)) == 1) is (n == 0)
    assert counted == [([], 0), ([], 0), ([], 1)] and _amounts(seat) == ["15000"]
    assert _state(seat, state_mod.NOT_READ) == {M1: ["e1"]} and _state(seat, state_mod.ATTEMPTS) == {}
    _task, plan, _dry = _slot(seat, capsys)
    assert plan["emails_waiting"] == 0 and plan["not_read"] == 0


def test_an_email_that_can_never_be_opened_is_let_go_and_counted_at_once(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    _save(seat, "e1", b"")
    _fails(monkeypatch, "e1", doc_text.Unreadable("not_available"))
    _task, plan, _dry = _slot(seat, capsys, {})
    assert plan["not_read"] == 1 and _state(seat, state_mod.NOT_READ) == {M1: ["e1"]}
    assert _state(seat, state_mod.HELD) == {}


# -- old news ---------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("body", "message", "date", "told"),
    [
        (f"Thanks.{_QUOTE}{OFFER}", 1, "2026-10-05", 0),  # an old offer a later thread quotes
        (OFFER, 0, "2026-10-09", 1),  # an old offer's own email, saved late
    ],
    ids=["quoted", "saved-late"],
)
def test_an_old_offer_is_entered_and_announced_only_when_it_came_late(
    tmp_path, monkeypatch, capsys, body, message, date, told
):
    seat = _seat(tmp_path, monkeypatch)
    _save(seat, "e1", carrier_email(body, 9), 9)
    _slot(seat, capsys, {"e1": True})
    task, _plan, _dry = _slot(seat, capsys, {}, both(_offer("e1", message, date)))
    assert _amounts(seat) == ["15000"] and len(seat.notices(task)) == told


def test_an_old_offer_in_a_looked_at_emails_letter_is_announced(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    letter = f"October 5, 2026\nRe: Dana Example\n{OFFER}\nSample Mutual"
    _save(seat, "e1", multi(CARRIER, FIRM, AT, "Please see attached. Dana Example.", letter))
    _slot(seat, capsys, {"e1": True})
    said = event([("e1", 1)], OFFER, "offer", 15000, "2026-10-05", date_words="October 5, 2026")
    task, _plan, _dry = _slot(seat, capsys, {}, both(said))
    assert _amounts(seat) == ["15000"] and len(seat.notices(task)) == 1


# -- nothing entered twice ----------------------------------------------------------------------------------------------


def test_an_email_that_repeats_an_offer_on_the_tab_enters_and_says_nothing(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    _save(seat, "o1", carrier_email(OFFER, 5), name="Offer")
    _save(seat, "e1", carrier_email(OFFER, 5))
    _slot(seat, capsys, {"e1": True}, both(_offer("o1")))
    task, plan, _dry = _slot(seat, capsys, {}, both(_offer("e1") | {"row": 1}))
    assert plan["planned"] == ["e1"] and [d["file_id"] for d in plan["earlier"]] == ["o1"]
    assert _amounts(seat) == ["15000"] and seat.notices(task) == [] and _state(seat, state_mod.HELD) == {}


@pytest.mark.parametrize(("status", "entered"), [("cleared", []), ("refused", ["15000"])])
def test_an_offer_smd_took_back_is_not_entered_from_another_paper_and_smd_hears_once(
    tmp_path, monkeypatch, capsys, status, entered
):
    """FALSIFIER: check the tab's rows alone, and the row taken back returns and is emailed to the firm."""
    seat = _seat(tmp_path, monkeypatch)
    gone = {"offer_amount": "15000", "offer_date": "2026-10-05", "note": "Per 'Offer.eml'"}
    took = {"at": "x", "by": "pat", "plaintiff_index": 0, "row": 1, "clears": gone, "status": status}
    state_mod.dump(seat.state / state_mod.TAKEN_BACK, {M1: [took]})
    _save(seat, "e1", carrier_email(OFFER, 5))
    _slot(seat, capsys, {"e1": True})
    task, _plan, _dry = _slot(seat, capsys, {}, both(_offer("e1")))
    assert _amounts(seat) == entered and len(seat.notices(task)) == len(entered)
    _save(seat, "e2", carrier_email(OFFER, 5), 6, name="Offer again")
    task, _plan, _dry = _slot(seat, capsys, {}, both(_offer("e2")))
    held = [h["reason"] for h in state_mod.load(seat.state / state_mod.HELD, [])]
    assert _amounts(seat) == entered and seat.notices(task) == []
    assert held.count(enter_outcomes.TAKEN_BACK) == (0 if entered else 1)


def test_one_email_saved_to_two_matters_enters_each_its_own_figure(tmp_path, monkeypatch, capsys):
    """FALSIFIER: compare the files alone, and one email with an offer on each of two claims enters neither."""
    seat = _seat(tmp_path, monkeypatch, M2)
    other = "We are authorized to offer $22,000 to resolve the second claim."
    for mid, fid in ((M1, "a1"), (M2, "a2")):
        _save(seat, fid, carrier_email(f"{OFFER} {other}", 5), mid=mid)
    _slot(seat, capsys, {"a1": True, "a2": True})
    lists = {M1: both(_offer("a1")), M2: both(event([("a2", 0)], other, "offer", 22000, "2026-10-05"))}
    task, _plan, _dry = _slot(seat, capsys, {}, lists)
    assert (_amounts(seat), _amounts(seat, M2)) == (["15000"], ["22000"]) and len(seat.notices(task)) == 2


# -- a refusal --------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("why", "amount", "smd"),
    [("second_hand", None, 0), ("second_hand", 60000, 1), ("cannot_tell", None, 1)],
)
def test_a_refusal_is_read_and_enters_nothing(tmp_path, monkeypatch, capsys, why, amount, smd):
    """What SMD hears of one, by how the readers set it aside. The firm hears nothing."""
    seat = _seat(tmp_path, monkeypatch)
    _save(seat, "e1", eml(FIRM, FIRM, AT, REFUSED), name="Dana Example - DOL 010203")
    _slot(seat, capsys, {"e1": True})
    task, plan, _dry = _slot(seat, capsys, {}, both(asides=[aside([("e1", 0)], why, amount)]))
    assert plan["planned"] == ["e1"] and seat.sb.writes == [] and seat.notices(task) == []
    assert len(state_mod.load(seat.state / state_mod.HELD, [])) == smd


# -- a matter's earlier emails that nobody ever looked at -----------------------------------------------------------------

BEGAN = "2026-10-10"  # the day looks began: what was saved by then was never asked about
NOTE = "Please see the closing papers for the claim of Dana Example, which are complete as of this date."
ACCEPTS = "We accept your client's offer of $15,000. Dana Example."


def _old(seat: Seat, *days: int, mid: str = M1, stem: str = "b", **more: Any) -> list[str]:
    """Plain-named emails saved on ``days`` of October, before looks began, and passed over then."""
    for n, day in enumerate(days):
        _save(seat, f"{stem}{n:03d}", carrier_email(f"Earlier note {stem}{n}.", 5), day, mid=mid)
    _passed(seat, mid)
    return [f"{stem}{n:03d}" for n in range(len(days))]


def _passed(seat: Seat, mid: str = M1) -> None:
    """Every file now on the matter was handled by an earlier run."""
    arrivals.commit("negotiation", mid, seat.sb.list_files(mid), data=seat.state)
    state_mod.dump(seat.state / state_mod.MOVES, {**_state(seat, state_mod.MOVES), state_mod.SINCE: BEGAN})


def _paper(seat: Seat, fid: str, words: str, at: str, size: int | None = None, mid: str = M1) -> None:
    """A plain-named PDF, its listing row with a size only when ``size`` is given."""
    seat.sb.add_file(fid, "Release", make_pdf([words]), at, mid=mid, ext=".pdf")
    if size is not None:
        seat.sb.files[mid][-1]["size"] = size


def _back(plan: dict[str, Any]) -> list[str]:
    return [d["file_id"] for d in plan["back"]]


def _plan(seat: Seat, capsys: Any) -> dict[str, Any]:
    """The plan of a slot that is never taken: nothing is kept, so each call reads the matter as it stands."""
    task = seat.ledger.unfinished() or seat.submit()
    return seat.plan(task, capsys)


def test_a_matter_being_read_shows_the_earlier_emails_nobody_looked_at(tmp_path, monkeypatch, capsys):
    """FALSIFIER: take the new emails alone, and a settlement saved before looks began is in front of nobody."""
    seat = _seat(tmp_path, monkeypatch, M2)
    _save(seat, "after", carrier_email("Looked at when it came.", 5), 11)
    _save(seat, "dem", carrier_email("Our demand.", 5), 2, name="Demand letter")
    seat.sb.add_file("aged", "CLM-0042", carrier_email("note", 5), "2026-08-01T18:00:00Z")
    _old(seat, 3, 10, 7)
    _old(seat, 4, mid=M2, stem="other")
    plan = _plan(seat, capsys)
    assert (plan["planned"], plan["back"]) == ([], [])  # nothing of either matter is read: nobody is asked
    _save(seat, "o1", carrier_email(OFFER, 5), 15, name="Offer")
    plan = _plan(seat, capsys)
    assert (plan["planned"], _asked(plan), plan["emails_waiting"]) == (["o1"], [], 0)
    assert _back(plan) == ["b001", "b002", "b000"]  # newest first; only its own, sixty days back, before looks began
    one = plan["back"][0]
    assert one.pop("when") == ["b001"] and one.pop("look") == look.item(one["text"])
    assert set(one) == set(plan["documents"][0]) and one["matter_id"] == M1 and "Earlier note b1." in one["text"]
    assert [d["file_id"] for d in plan["earlier"]] == ["dem"]


def test_two_hundred_earlier_emails_are_asked_forty_at_a_time_never_the_same_twice(tmp_path, monkeypatch, capsys):
    """FALSIFIER: forget what was asked, and the same forty are paid for at every reading and the rest never."""
    seat = _seat(tmp_path, monkeypatch)
    ids = _old(seat, *(1 + n // 25 for n in range(200)))
    _save(seat, "o1", carrier_email(OFFER, 5), 15, name="Offer")
    asked: list[str] = []
    for _ in range(6):
        got = _back(_plan(seat, capsys))
        assert not set(got) & set(asked)
        asked += got
        state_mod.dump(seat.state / state_mod.ASKED_BACK, {M1: asked})
    assert asked[:40] == sorted(ids, reverse=True)[:40] and sorted(asked) == ids


def test_a_run_asks_about_a_hundred_the_matter_of_the_oldest_paper_first(tmp_path, monkeypatch, capsys):
    third = "33333333-3333-4333-8333-333333333333"
    seat = _seat(tmp_path, monkeypatch, M2, third)
    for day, mid, stem in ((16, M1, "x"), (14, M2, "y"), (15, third, "z")):
        _old(seat, *[5] * 45, mid=mid, stem=stem)
        _save(seat, f"o-{stem}", carrier_email(OFFER, 5), day, mid=mid, name="Offer")
    got = _back(_plan(seat, capsys))
    assert [f[0] for f in got] == ["y"] * 40 + ["z"] * 40 + ["x"] * 20 and len(got) == look.BACK_MOST


def test_earlier_emails_never_take_a_new_ones_place(tmp_path, monkeypatch, capsys):
    """FALSIFIER: take the earlier ones first, or beside the run's most, and today's offer waits behind old notes."""
    monkeypatch.setattr(look, "MOST", 10)
    seat = _seat(tmp_path, monkeypatch)
    _old(seat, *range(1, 9))
    _save(seat, "o1", carrier_email(OFFER, 5), 15, name="Offer")
    for n in range(7):
        _save(seat, f"n{n}", carrier_email("New.", 5), 16)
    plan = _plan(seat, capsys)
    assert _asked(plan) == [f"n{n}" for n in range(7)] and _back(plan) == ["b007", "b006", "b005"]
    for n in range(7, 12):
        _save(seat, f"n{n:02d}", carrier_email("New.", 5), 17)
    plan = _plan(seat, capsys)
    assert (len(_asked(plan)), plan["back"], plan["emails_waiting"]) == (10, [], 2)


def test_a_paper_past_the_most_a_run_reads_brings_no_earlier_email(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(view_mod.scan_mod, "MAX_DOCS", 1)
    seat = _seat(tmp_path, monkeypatch, M2)
    _old(seat, 3)
    _old(seat, 3, mid=M2, stem="other")
    _save(seat, "o1", carrier_email(OFFER, 5), 15, name="Offer")
    _save(seat, "o2", carrier_email(OFFER, 5), 16, mid=M2, name="Offer")
    plan = _plan(seat, capsys)
    assert (plan["planned"], _back(plan)) == (["o1"], ["b000"])


@pytest.mark.parametrize(("spent", "left"), [(0, 7_000_000), (6_400_000, 600_000), (7_000_000, 0), (9_000_000, 0)])
def test_the_days_look_money_is_counted_down_and_at_none_no_earlier_email_is_asked(
    tmp_path, monkeypatch, capsys, spent, left
):
    """FALSIFIER: read another day's spend, or let it go below nothing, and the day's stop holds nothing."""
    seat = _seat(tmp_path, monkeypatch)
    _old(seat, 3)
    state_mod.add_look_spend(seat.state, "2026-10-19", "t0", 5_000_000)
    for n in range(2):
        state_mod.add_look_spend(seat.state, TODAY, f"t{n}", spent // 2)
    _save(seat, "o1", carrier_email(OFFER, 5), 15, name="Offer")
    _save(seat, "n1", carrier_email("New.", 5), 15)
    plan = _plan(seat, capsys)
    assert plan["look_left_micros"] == left and plan["planned"] == ["o1"] and _asked(plan) == ["n1"]
    assert _back(plan) == (["b000"] if left else [])
    assert _state(seat, state_mod.ASKED_BACK) == {}  # still to be asked another day


def test_short_papers_saved_beside_an_earlier_email_wait_on_its_answer(tmp_path, monkeypatch, capsys):
    """FALSIFIER: show the email alone, and the release saved with it, which says it was signed, is read by nobody."""
    seat = _seat(tmp_path, monkeypatch)
    _save(seat, "b1", carrier_email("Signed release attached.", 5), 4)  # all at 18:00
    _save(seat, "b2", carrier_email("And the check.", 5), 4)
    _save(seat, "b3", carrier_email("Another day.", 5), 6)
    _paper(seat, "near", f"The release of all claims, signed. {NOTE}", "2026-10-04T17:30:00Z")  # no size: small
    _paper(seat, "sized", NOTE, "2026-10-04T18:40:00Z", size=2_000_000)
    _paper(seat, "heavy", NOTE, "2026-10-04T18:01:00Z", size=2_000_001)
    _paper(seat, "blank", "", "2026-10-04T18:02:00Z")
    _paper(seat, "apart", NOTE, "2026-10-04T19:01:00Z")
    long = docx("\n".join("A line of a long record." for _ in range(1_500)))
    seat.sb.add_file("long", "Records", long, "2026-10-04T18:03:00Z", ext=".docx")
    seat.sb.add_file("sheet", "Ledger", b"x", "2026-10-04T18:04:00Z", ext=".xlsx")
    _passed(seat)
    _save(seat, "o1", carrier_email(OFFER, 5), 15, name="Offer")
    plan = _plan(seat, capsys)
    assert _back(plan) == ["b3", "b2", "b1", "near", "sized"]
    for d in plan["back"][3:]:
        assert sorted(d["when"]) == ["b1", "b2"] and "look" not in d
    assert plan["earlier"] == [] and plan["not_read"] == 0


def test_at_most_six_papers_ride_with_one_matters_earlier_emails(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    for n in range(9):
        _paper(seat, f"p{n}", NOTE, f"2026-10-04T18:{10 + n}:00Z")
    _old(seat, 4)
    _save(seat, "o1", carrier_email(OFFER, 5), 15, name="Offer")
    assert _back(_plan(seat, capsys)) == ["b000", *(f"p{n}" for n in range(look.BACK_NEAR))]


def test_scans_with_no_text_beside_one_earlier_email_push_out_no_paper_beside_another(tmp_path, monkeypatch, capsys):
    """FALSIFIER: count a paper that does not ride among the six."""
    seat = _seat(tmp_path, monkeypatch)
    for n in range(look.BACK_NEAR + 1):
        _paper(seat, f"s{n}", "", f"2026-10-04T18:0{n}:00Z")
    _paper(seat, "rel", f"The release of all claims, signed. {NOTE}", "2026-10-03T18:20:00Z")
    _old(seat, 4, 3)
    _save(seat, "o1", carrier_email(OFFER, 5), 15, name="Offer")
    back = _plan(seat, capsys)["back"]
    assert [(d["file_id"], d["when"]) for d in back[2:]] == [("rel", ["b001"])]


def test_papers_beside_earlier_emails_that_never_ride_are_not_opened_without_end(tmp_path, monkeypatch, capsys):
    """Variation: a whole file scanned in beside one email. FALSIFIER: open each until six ride, and the slot is spent
    on it."""
    seat = _seat(tmp_path, monkeypatch)
    for n in range(view_mod.EARLIER_MOST + 5):
        _paper(seat, f"s{n:03d}", "", "2026-10-04T18:10:00Z")
    _old(seat, 4)
    _save(seat, "o1", carrier_email(OFFER, 5), 15, name="Offer")
    whole, opened = doc_text.fetch, []

    def fetch(s: Any, mid: str, f: dict[str, Any], scratch: Any) -> Any:
        opened.append(f["id"])
        return whole(s, mid, f, scratch)

    monkeypatch.setattr(doc_text, "fetch", fetch)
    assert _back(_plan(seat, capsys)) == ["b000"]
    assert sum(fid.startswith("s") for fid in opened) == view_mod.EARLIER_MOST


def test_a_plain_named_acceptance_saved_beside_a_named_email_is_in_front_of_the_readers(tmp_path, monkeypatch, capsys):
    """FALSIFIER: let only emails ride beside a paper, and the letter that accepts is read by nobody. The emails still
    go first: one of them sent the letter."""
    seat = _seat(tmp_path, monkeypatch)
    _save(seat, "o1", carrier_email(OFFER, 5), name="Offer")
    seat.sb.add_file("w1", "Dana Example 2", docx(ACCEPTS), "2026-10-05T18:04:00Z", ext=".docx")
    for n in range(25):
        _paper(seat, f"p{n:02d}", NOTE, f"2026-10-05T18:{n + 5:02d}:00Z")
    _paper(seat, "scan", "", "2026-10-05T18:01:00Z")
    _save(seat, "e1", carrier_email("Attached.", 5))
    seat.sb.files[M1][-1]["created"] = "2026-10-05T18:59:00Z"
    _task, plan, _dry = _slot(seat, capsys, {"e1": False}, both(_offer("o1")))
    rode = [d["file_id"] for d in plan["earlier"]]
    assert rode[:3] == ["e1", "w1", "p00"] and len(rode) == view_mod.EARLIER_MOST - 1 and "scan" not in rode
    assert plan["not_read"] == 0 and _amounts(seat) == ["15000"]
    assert _plan(seat, capsys)["planned"] == []  # a paper that rode is never new


@pytest.mark.parametrize(
    ("lines", "size", "rides"),
    [(1, None, True), (1, 2_000_000, True), (1, 2_000_001, False), (1_500, None, False)],
    ids=["no-size-listed", "two-megabytes", "heavier", "longer-than-one-message-is-shown"],
)
def test_only_a_short_word_file_saved_within_the_hour_goes_with_an_offer(
    tmp_path, monkeypatch, capsys, lines, size, rides
):
    """FALSIFIER: put no bound on it, and a records print saved beside an offer takes the room of the whole matter."""
    seat = _seat(tmp_path, monkeypatch)
    _save(seat, "o1", carrier_email(OFFER, 5), name="Offer")
    words = docx("\n".join(["A line of the closing papers."] * lines))
    seat.sb.add_file("w1", "Dana Example 2", words, "2026-10-05T18:30:00Z", ext=".docx")
    if size is not None:
        seat.sb.files[M1][-1]["size"] = size
    assert [d["file_id"] for d in _plan(seat, capsys)["earlier"]] == (["w1"] if rides else [])


def test_a_paper_beside_an_earlier_email_that_moved_money_rides_at_every_later_reading(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    _paper(seat, "rel", f"The release of all claims, signed. {NOTE}", "2026-10-04T18:20:00Z")
    _old(seat, 4)
    got = _state(seat, state_mod.MOVES)
    state_mod.dump(seat.state / state_mod.MOVES, {**got, M1: ["b000"]})  # what its yes left
    _save(seat, "o1", carrier_email(OFFER, 5), 15, name="Offer")
    _save(seat, "e1", carrier_email("Attached.", 5), 15)
    plan = _plan(seat, capsys)
    assert [d["file_id"] for d in plan["earlier"]] == ["b000", "e1", "rel"] and plan["back"] == []


def test_an_earlier_email_the_readers_already_have_is_not_in_the_plan_twice(tmp_path, monkeypatch, capsys):
    """Variation: looks began today, so the email beside the new paper was saved before they did."""
    seat = _seat(tmp_path, monkeypatch)
    _save(seat, "beside", carrier_email("Attached.", 5), 15)
    _save(seat, "b1", carrier_email("Earlier.", 5), 14)
    _passed(seat)
    state_mod.dump(seat.state / state_mod.MOVES, {})
    _save(seat, "o1", carrier_email(OFFER, 5), 15, name="Offer")
    _paper(seat, "p1", NOTE, "2026-10-15T18:10:00Z")
    plan = _plan(seat, capsys)
    assert [d["file_id"] for d in plan["earlier"]] == ["beside", "p1"] and _back(plan) == ["b1"]


def test_an_earlier_email_is_never_new_whatever_was_read(tmp_path, monkeypatch, capsys):
    """FALSIFIER: give it to the cursor or the cap as a new one is, and the firm hears of an old letter as news."""
    seat = _seat(tmp_path, monkeypatch)
    _old(seat, 3, 4)
    before = arrivals.cursor("negotiation", M1, data=seat.state) or {}
    _save(seat, "o1", carrier_email(OFFER, 5), 15, name="Offer")
    task, plan, _dry = _slot(seat, capsys, {}, both(_offer("o1")))
    assert len(plan["back"]) == 2 and plan["planned"] == ["o1"] and len(seat.notices(task)) == 1
    after = arrivals.cursor("negotiation", M1, data=seat.state) or {}
    assert {k: v for k, v in after.items() if k != "o1"} == before and _amounts(seat) == ["15000"]
    assert _plan(seat, capsys)["planned"] == []


def _taken(seat: Seat, capsys: Any) -> tuple[str, dict[str, Any], dict[str, Any]]:
    _old(seat, 3, 4)
    _save(seat, "o1", carrier_email(OFFER, 5), 15, name="Offer")
    task = seat.submit()
    seat.take(task)
    plan = seat.plan(task, capsys)
    assert _back(plan) == ["b001", "b000"]
    return task, plan, seat.record(task, plan, both(_offer("o1")))


def test_an_earlier_email_deleted_before_the_write_has_the_plan_read_again(tmp_path, monkeypatch, capsys):
    """Once the plan's kept reads are gone the listing is read again. FALSIFIER: leave the earlier emails out of
    ``seen``, and a record of papers that are not there any more is entered; look one up by its id, and it crashes."""
    seat = _seat(tmp_path, monkeypatch)
    task, _plan_, rec = _taken(seat, capsys)
    seat.sb.files[M1] = [f for f in seat.sb.files[M1] if f["id"] != "b001"]
    plan_budget.forget(seat.work_kind, task)
    code, out = seat.enter(task, rec, capsys)
    assert code == 5 and out["changed"] and seat.sb.writes == []


def test_the_writer_holds_to_the_earlier_emails_the_plan_showed_whatever_the_clock_says_now(
    tmp_path, monkeypatch, capsys
):
    """Variation: the slot runs past midnight and a candidate past its sixty days, one is deleted meanwhile, and the
    day's money is gone. FALSIFIER: choose them again, and the run is read and paid for once more for nothing."""
    seat = _seat(tmp_path, monkeypatch)
    task, _plan_, rec = _taken(seat, capsys)
    seat.sb.files[M1] = [f for f in seat.sb.files[M1] if f["id"] != "b001"]
    monkeypatch.setattr(view_mod, "now", lambda: datetime(2026, 12, 20, tzinfo=timezone.utc))
    state_mod.add_look_spend(seat.state, TODAY, "t0", look.DAY_MICROS)
    code, out = seat.enter(task, rec, capsys)
    assert code == 0 and _amounts(seat) == ["15000"], out


def test_a_kept_choice_over_a_listing_read_again_without_it_has_the_plan_read_again(tmp_path, monkeypatch, capsys):
    """Variation: only the matter's kept listing is lost, the choice made from it is not. FALSIFIER: take each chosen id
    to be listed still, and the matter's check crashes at every try."""
    seat = _seat(tmp_path, monkeypatch)
    task, _plan_, rec = _taken(seat, capsys)
    seat.sb.files[M1] = [f for f in seat.sb.files[M1] if f["id"] != "b001"]
    root = plan_budget.root_of(seat.work_kind, task)
    assert root is not None and (root / "back").is_dir()
    shutil.rmtree(root / "files")
    code, out = seat.enter(task, rec, capsys)
    assert code == 5 and out["changed"] and seat.sb.writes == []


def test_an_earlier_email_that_cannot_be_fetched_stops_nothing_and_its_papers_do_not_ride(
    tmp_path, monkeypatch, capsys
):
    seat = _seat(tmp_path, monkeypatch)
    _paper(seat, "p1", NOTE, "2026-10-04T18:10:00Z")
    _old(seat, 3, 4)
    _save(seat, "o1", carrier_email(OFFER, 5), 15, name="Offer")
    _fails(monkeypatch, "b001", Transient("could not be fetched now"))
    task, plan, _dry = _slot(seat, capsys, {}, both(_offer("o1")))
    assert (_back(plan), plan["not_read"]) == (["b000"], 0) and len(seat.notices(task)) == 1


def test_a_hundred_more_fetches_go_last_and_the_next_try_goes_on_from_them(tmp_path, monkeypatch, capsys):
    """FALSIFIER: fetch them before the papers, or keep none, and the plan runs out of time at the same place."""
    seat = _seat(tmp_path, monkeypatch, M2)
    for mid, stem in ((M1, "x"), (M2, "y")):
        _old(seat, *[5] * 40, mid=mid, stem=stem)
        _save(seat, f"o-{stem}", carrier_email(OFFER, 5), 15, mid=mid, name="Offer")
    _save(seat, "n1", carrier_email("New.", 5), 16)
    whole, fetched, clock = doc_text.fetch, [], [0.0]

    def fetch(s: Any, mid: str, f: dict[str, Any], scratch: Any) -> Any:
        fetched.append(f["id"])
        clock[0] += 1.0
        return whole(s, mid, f, scratch)

    monkeypatch.setattr(doc_text, "fetch", fetch)
    monkeypatch.setattr(plan_budget, "CLOCK", lambda: clock[0])
    task = seat.submit()
    seat.take(task)
    codes = []
    while not codes or codes[-1] == workspace_plan.RETRY:
        codes.append(workspace_plan.run(seat.work_kind, task, pbw.reader_for(30.5, dry=False), by="workrunner"))
        out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
        assert len(codes) < 5
    assert codes == [workspace_plan.RETRY] * 2 + [workspace_plan.DONE] and len(out["back"]) == 80
    assert fetched[:3] == ["o-x", "o-y", "n1"] and len(fetched) == len(set(fetched)) == 83


def test_an_earlier_email_that_can_never_be_opened_is_named_so_it_is_not_tried_for_ever(tmp_path, monkeypatch):
    seat = _seat(tmp_path, monkeypatch)
    _old(seat, 3, 4, 5)
    _save(seat, "o1", carrier_email(OFFER, 5), 15, name="Offer")
    _fails(monkeypatch, "b001", doc_text.Unreadable("not_available"))
    v = view_mod.task_view(seat.work_kind, ENV, seat.sb, tmp_path)
    assert v.back_gone == {"b001"} and [d["file_id"] for d in v.back] == ["b002", "b000"]
    _fails(monkeypatch, "b002", Transient("could not be fetched now"))
    assert view_mod.task_view(seat.work_kind, ENV, seat.sb, tmp_path).back_gone == {"b001"}  # b002: another day
