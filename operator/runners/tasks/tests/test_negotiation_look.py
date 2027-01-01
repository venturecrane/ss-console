"""Every newly saved email is looked at, whatever it is called (``tasks.negotiation.look``): what the look is given,
and, over the real take, plan, writer and broker ledger (``negotiation_ws_kit``), what each answer makes of the email.
Every matter, name, amount and sentence here is invented."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest
from negotiation_ws_kit import M1, Seat, aside, both, carrier_email, eml, event, multi

from tasks import arrivals
from tasks.negotiation import doc_text, enter_outcomes, look, state as state_mod, text as text_mod, view as view_mod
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
    """A workspace of the release before sends no answers at all; an email no call carried is in none. No try counts."""
    seat = _seat(tmp_path, monkeypatch)
    _save(seat, "o1", carrier_email(OFFER, 5), name="Offer")
    _save(seat, "e1", carrier_email("Hello.", 5))
    task, plan, _dry = _slot(seat, capsys, answer, both(_offer("o1")))
    assert plan["planned"] == ["o1"] and [n["status"] for n in seat.notices(task)] == ["entered"]
    assert [_state(seat, n) for n in (state_mod.MOVES, state_mod.RETRYING, state_mod.ATTEMPTS)] == [{}, {}, {}]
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
