"""A matter's earlier emails nobody had looked at, once their answers are in: what the seat writer makes of a yes, a no,
a silence and a fetch that keeps failing, what the looks cost, and the new emails left waiting. Over the real take,
plan, writer and broker ledger (``negotiation_ws_kit``). Every matter, name, amount and sentence here is invented."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import pytest
from negotiation_ws_kit import M1, Seat, both, carrier_email, docx, eml, event, listed
from test_negotiation_look import (
    CARRIER,
    FIRM,
    M2,
    NOTE,
    OFFER,
    TODAY,
    _amounts,
    _back,
    _fails,
    _offer,
    _old,
    _paper,
    _passed,
    _save,
    _seat,
    _state,
)

from tasks import arrivals
from tasks.hand_delivery import Refused
from tasks.negotiation import (
    doc_text,
    enter_apply,
    enter_record,
    had,
    look,
    plan_budget,
    state as state_mod,
    view as view_mod,
    votes,
)
from tasks.negotiation.enter_outcomes import EARLIER_ONLY
from tasks.workspace_write import Transient

COUNTER = "Our client will accept $60,000 to resolve all claims of Dana Example."
SETTLED = "This confirms the claim of Dana Example is settled for $42,500."


def _slot(
    seat: Seat, capsys: Any, looked: Any = None, lists: Any = (), micros: int | None = None
) -> tuple[str, dict[str, Any], int]:
    """One slot, its looks answered: (the task, its plan, the alerts SMD got of it)."""
    task, before = seat.submit(), len(seat.client.alerts)
    seat.take(task)
    plan = seat.plan(task, capsys)
    rec = seat.record(task, plan, lists or both())
    rec |= {"looked": looked} if looked is not None else {}
    rec |= {"look_micros": micros} if micros is not None else {}
    code, out = seat.enter(task, rec, capsys)
    assert code == 0, out
    return task, plan, len(seat.client.alerts) - before


def _new(seat: Seat, fid: str = "o1", day: int = 15, words: str = OFFER) -> None:
    _save(seat, fid, carrier_email(f"{words} Dana Example.", 5), day, name="Offer")


def _mail(seat: Seat, fid: str, sender: str, to: str, day: int, words: str) -> None:
    _save(seat, fid, eml(sender, to, datetime(2026, 10, day, 17, tzinfo=timezone.utc), words), day)


def _asked(seat: Seat) -> dict[str, bool]:
    """Each earlier email asked about: whether it moves money."""
    return {fid: row["yes"] for fid, row in state_mod.asked(seat.state, M1).items()}


def _cursor(seat: Seat) -> dict[str, Any]:
    return arrivals.cursor("negotiation", M1, data=seat.state) or {}


def _at(*fids: str) -> dict[str, Any]:
    return {"sources": [{"file": f, "message": 0} for f in fids]}


def _holds(seat: Seat) -> list[dict[str, Any]]:
    return state_mod.load(seat.state / state_mod.HELD, [])


# -- the two real shapes, and where they end ---------------------------------------------------------------------------


@pytest.mark.parametrize("answer", [True, False])
def test_our_counter_whose_sending_email_was_never_looked_at_is_entered_first_hand(
    tmp_path, monkeypatch, capsys, answer
):
    """FALSIFIER: keep the yes from the papers the entry is held to, and its sending is in no paper: nothing entered."""
    seat = _seat(tmp_path, monkeypatch)
    _mail(seat, "b1", FIRM, CARRIER, 4, COUNTER)
    _passed(seat)
    quote = f"\r\n\r\nFrom: {FIRM}\r\nSent: Sunday, October 4, 2026 10:00 AM\r\nTo: {CARRIER}\r\nSubject: x\r\n\r\n"
    _save(seat, "o1", carrier_email(f"We are reviewing this.{quote}{COUNTER}", 15), 15, name="Offer")
    sent = {"by": "email", "file": "b1", "message": 0, "words": "casey@carrier.example"}
    said = event([("o1", 1), ("b1", 0)], COUNTER, "counter_offer", 60000, "2026-10-04", side="ours", sent=sent)
    task, plan, _alerts = _slot(seat, capsys, {"b1": answer}, both(said))
    assert _back(plan) == ["b1"] and seat.notices(task) == []
    got = [(r.get("demand_amount"), r.get("demand_date")) for r in seat.sb.tabs[M1][0]["rows"].values()]
    assert got == ([("60000", "2026-10-04")] if answer else [])


def _settlement(seat: Seat) -> dict[str, Any]:
    """Three earlier emails and a release saved beside one, which show a settlement; the readers' entry of it."""
    for n, day in enumerate((2, 3, 4)):
        _mail(seat, f"b{n}", CARRIER, FIRM, day, SETTLED)
    _paper(seat, "rel", f"{SETTLED} {NOTE}", "2026-10-04T18:20:00Z")
    _passed(seat)
    return event([("b0", 0), ("b1", 0), ("b2", 0), ("rel", 0)], SETTLED, "acceptance", 42500, "2026-10-02")


def test_a_settlement_only_earlier_papers_show_is_smds_once_and_the_firms_never(tmp_path, monkeypatch, capsys):
    """FALSIFIER: take a yes for new, and a claim long settled is entered and emailed to the firm as news."""
    seat = _seat(tmp_path, monkeypatch)
    said = _settlement(seat)
    _new(seat, "n1", 13, "Please send the tax form.")
    yes = {"b0": True, "b1": True, "b2": True}
    task, plan, alerts = _slot(seat, capsys, yes, both(said))
    assert sorted(_back(plan)) == ["b0", "b1", "b2", "rel"]
    (hold,) = _holds(seat)
    assert (hold["reason"], hold["cents"], hold["files"]) == (EARLIER_ONLY, 4_250_000, ["b0", "b1", "b2", "rel"])
    assert alerts == 1 and seat.notices(task) == [] and seat.sb.writes == []
    _new(seat, "n2", 20, "Did you get the tax form?")
    task, plan, alerts = _slot(seat, capsys, {}, both(said))
    assert plan["back"] == [] and {"b0", "b1", "b2", "rel"} <= {d["file_id"] for d in plan["earlier"]}
    assert (alerts, len(_holds(seat)), seat.notices(task), seat.sb.writes) == (0, 1, [], [])


def test_a_yes_that_shows_an_offer_the_tab_holds_tells_nobody(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    seat.sb.tabs[M1][0] |= {"rows": {0: {"row": 0, "offer_amount": "15000", "offer_date": "2026-10-05"}}}
    _mail(seat, "b1", CARRIER, FIRM, 5, OFFER)
    _passed(seat)
    _new(seat, "n1", 13, "Please send the tax form.")
    task, _plan, alerts = _slot(seat, capsys, {"b1": True}, both(_offer("b1") | {"row": 1}))
    assert (alerts, seat.notices(task), seat.sb.writes, _holds(seat)) == (0, [], [], [])


def _told(seat, task: str) -> list[str]:
    return [str(n) for n in seat.notices(task)]


@pytest.mark.parametrize("keeps", ["the firm", "the operator"])
@pytest.mark.parametrize("cites", ["nothing earlier", "a yes", "a yes of a run before", "a silent one"])
def test_a_new_offer_that_also_cites_an_earlier_email_reaches_the_firm_as_without_it(
    tmp_path, monkeypatch, capsys, cites, keeps
):
    """On a tab the firm keeps it is "not entered, please check", on the Operator's it is entered and announced: once
    either way. FALSIFIER: hold an earlier email no run read as new for one the firm has heard of."""
    seat = _seat(tmp_path, monkeypatch)
    if keeps == "the firm":
        rows = {0: {"row": 0, "offer_amount": "9000", "offer_date": "2026-09-01"}}
        seat.sb.tabs[M1][0] |= {"rows": rows, "details": "Ours."}
    _mail(seat, "b1", CARRIER, FIRM, 5, f"{OFFER} Dana Example.")
    _passed(seat)
    if cites == "a yes of a run before":
        _new(seat, "n1", 9, "Please call me.")
        _slot(seat, capsys, {"b1": True})
    if cites == "a silent one":
        _three_checks(seat, capsys, {"b1": None}, ())
    _new(seat)
    event = _offer("o1") | _at("o1", *([] if cites == "nothing earlier" else ["b1"]))
    task, _plan, alerts = _slot(seat, capsys, {"b1": cites == "a yes"}, both(event))
    entered = keeps == "the operator"
    assert (alerts, len(_told(seat, task)), len(seat.sb.writes)) == (0 if entered else 1, 1, 1 if entered else 0)
    _new(seat, "o2", 20)
    again, _plan, _alerts = _slot(seat, capsys, {}, both(event | _at("o2", "o1", "b1")))
    assert _told(seat, again) == []
    _new(seat, "o3", 22)
    last, _plan, _alerts = _slot(seat, capsys, {}, both(event | _at("o3", "b1")))
    assert _told(seat, last) == []  # of the papers it cites the firm heard of none, of the offer it did


def _firm_keeps(seat: Seat) -> None:
    """A tab the firm keeps itself: nothing is entered on it, so each new offer is the firm's to check."""
    rows = {0: {"row": 0, "offer_amount": "9000", "offer_date": "2026-09-01"}}
    seat.sb.tabs[M1][0] |= {"rows": rows, "details": "Ours."}


def _sent(seat: Seat, fid: str, sent: int, saved: int, words: str = OFFER) -> None:
    _save(seat, fid, carrier_email(f"{words} Dana Example.", sent), saved, name="Offer")


def _on(day: int, *fids: str) -> dict[str, Any]:
    return _offer(fids[0], date=f"2026-10-{day:02d}") | _at(*fids)


@pytest.mark.parametrize("later", [12, 3], ids=["a later day", "an earlier day"])
@pytest.mark.parametrize("answer", [True, False], ids=["a yes", "a no since renamed"])
def test_an_earlier_email_stamped_again_and_read_as_new_is_one_the_firm_heard_of(
    tmp_path, monkeypatch, capsys, later, answer
):
    """FALSIFIER: take an email asked about once for one no run ever read, for ever."""
    seat = _seat(tmp_path, monkeypatch)
    _firm_keeps(seat)
    _save(seat, "b1", carrier_email(f"{OFFER} Dana Example.", 5), 5)
    _passed(seat)
    _new(seat, "n1", 9, "Please call me.")
    _slot(seat, capsys, {"b1": answer})
    row = next(f for f in seat.sb.files[M1] if f["id"] == "b1")
    row["modified"] = "2026-10-10T18:00:00Z"
    if not answer:
        row["name"] = "Offer"
    task, plan, _alerts = _slot(seat, capsys, {}, both(_on(5, "b1")))
    assert ([d["file_id"] for d in plan["documents"]], len(_told(seat, task))) == (["b1"], 1)
    _sent(seat, "o2", later, 15)
    task, plan, alerts = _slot(seat, capsys, {}, both(_on(later, "o2", "b1")))
    assert "b1" in [d["file_id"] for d in plan["earlier"]] and (alerts, _told(seat, task)) == (1, [])


def test_one_stamped_again_that_no_run_could_read_is_still_one_the_firm_never_heard_of(tmp_path, monkeypatch, capsys):
    """Variation: it is new again, and its fetch fails until it is given up. FALSIFIER: count it as read because it was
    planned, and the offer a later paper makes is never told."""
    seat = _seat(tmp_path, monkeypatch)
    _firm_keeps(seat)
    _save(seat, "b1", carrier_email(f"{OFFER} Dana Example.", 5), 5)
    _passed(seat)
    _new(seat, "n1", 9, "Please call me.")
    _slot(seat, capsys, {"b1": True})
    next(f for f in seat.sb.files[M1] if f["id"] == "b1")["modified"] = "2026-10-10T18:00:00Z"
    for _ in range(3):
        task = seat.submit()
        seat.take(task)
        rec = seat.record(task, seat.plan(task, capsys), both(), failed=("b1",))
        assert seat.enter(task, rec, capsys)[0] == 0
    _sent(seat, "o2", 12, 15)
    task, _plan, _alerts = _slot(seat, capsys, {}, both(_on(12, "o2", "b1")))
    assert len(_told(seat, task)) == 1


def test_one_stamped_again_and_read_under_other_instructions_is_read_again_and_told_once(tmp_path, monkeypatch, capsys):
    """Variation: its first reading decides nothing, so it stays new. FALSIFIER: count it as heard of from then on, and
    what it shows is told to no one when another paper comes first."""
    seat = _seat(tmp_path, monkeypatch)
    _firm_keeps(seat)
    _save(seat, "b1", carrier_email(f"{OFFER} Dana Example.", 5), 5)
    _passed(seat)
    _new(seat, "n1", 9, "Please call me.")
    _slot(seat, capsys, {"b1": True})
    next(f for f in seat.sb.files[M1] if f["id"] == "b1")["modified"] = "2026-10-10T18:00:00Z"
    task = seat.submit()
    seat.take(task)
    rec = seat.record(task, seat.plan(task, capsys), both(_on(5, "b1"))) | {"asks": "another release's"}
    assert seat.enter(task, rec, capsys)[0] == 0
    assert _told(seat, task) == [] and state_mod.never_read(seat.state, M1) == {"b1"}
    task, _plan, _alerts = _slot(seat, capsys, {}, both(_on(5, "b1")))
    assert len(_told(seat, task)) == 1 and state_mod.never_read(seat.state, M1) == set()


def test_an_offer_entered_over_a_back_yes_is_one_the_firm_heard_of(tmp_path, monkeypatch, capsys):
    """Variation: entered and announced, then the firm takes the tab over. FALSIFIER: keep only what was not entered."""
    seat = _seat(tmp_path, monkeypatch)
    _save(seat, "b1", carrier_email(f"{OFFER} Dana Example.", 5), 5)
    _passed(seat)
    _sent(seat, "o1", 12, 15)
    task, _plan, _alerts = _slot(seat, capsys, {"b1": True}, both(_on(12, "o1", "b1")))
    assert (len(_told(seat, task)), len(seat.sb.writes)) == (1, 1)
    _firm_keeps(seat)
    _sent(seat, "o2", 14, 16)
    task, _plan, _alerts = _slot(seat, capsys, {}, both(_on(14, "o2", "b1")))
    assert (_told(seat, task), len(seat.sb.writes)) == ([], 1)


# -- where the record cannot prove the firm heard, it is emailed --------------------------------------------------------


def _kept_by_the_firm_over(tmp_path: Path, monkeypatch: Any, words: str = OFFER) -> Seat:
    """A tab the firm keeps, and one earlier email passed over."""
    seat = _seat(tmp_path, monkeypatch)
    _firm_keeps(seat)
    _save(seat, "b1", carrier_email(f"{words} Dana Example.", 5), 5)
    _passed(seat)
    return seat


@pytest.mark.parametrize("looks", [[True], [None, None, None]], ids=["a yes", "three silences"])
def test_a_no_stamped_again_and_looked_at_but_never_read_is_not_one_the_firm_heard_of(
    tmp_path, monkeypatch, capsys, looks
):
    """FALSIFIER: take an email in ``moves.json`` for one a run read."""
    seat = _kept_by_the_firm_over(tmp_path, monkeypatch)
    _new(seat, "n1", 9, "Please call me.")
    _slot(seat, capsys, {"b1": False})
    next(f for f in seat.sb.files[M1] if f["id"] == "b1")["modified"] = "2026-10-10T18:00:00Z"
    for answer in looks:
        _slot(seat, capsys, {"b1": answer})
    assert _state(seat, state_mod.MOVES)[M1] == ["b1"]
    for _ in range(3):
        task = seat.submit()
        seat.take(task)
        plan = seat.plan(task, capsys)
        assert [d["file_id"] for d in plan["documents"]] == ["b1"]
        assert seat.enter(task, seat.record(task, plan, both(), failed=("b1",)), capsys)[0] == 0
    _sent(seat, "o2", 12, 15)
    task, _plan, _alerts = _slot(seat, capsys, {}, both(_on(12, "o2", "b1")))
    assert len(_told(seat, task)) == 1


LIMITS = "We tender our policy limits to resolve all claims."


def test_two_offers_with_no_amount_that_one_back_yes_shows_each_reach_the_firm(tmp_path, monkeypatch, capsys):
    """FALSIFIER: take "no amount" for an amount two offers share."""
    seat = _kept_by_the_firm_over(tmp_path, monkeypatch, LIMITS)
    told = []
    for fid, day, payer in (("o1", 6, "Sample Mutual"), ("o2", 12, "Other Mutual")):
        _sent(seat, fid, day, 9 + day, f"{LIMITS} {payer}.")
        said = _on(day, fid, "b1") | {"sentence": LIMITS, "amount": None, "amount_words": "", "limits": True}
        task, _plan, _alerts = _slot(seat, capsys, {"b1": True} if fid == "o1" else {}, both(said | {"payer": payer}))
        told.append(len(_told(seat, task)))
    assert told == [1, 1]


@pytest.mark.parametrize(
    ("quiet", "refused", "told"),
    [(True, True, [0, 1]), (False, True, [1, 0]), (True, False, [0, 0])],
    ids=["refused in quiet", "refused and told", "entered in quiet"],
)
def test_an_offer_planned_over_a_back_yes_is_heard_of_by_what_became_of_it(
    tmp_path, monkeypatch, capsys, quiet, refused, told
):
    """FALSIFIER: count it as heard of when its row is planned."""
    seat = _seat(tmp_path, monkeypatch)
    _save(seat, "b1", carrier_email(f"{OFFER} Dana Example.", 5), 5)
    _passed(seat)
    _sent(seat, "o1", 6, 15)
    if quiet:
        state_mod.dump(seat.state / state_mod.QUIET, {M1: ["o1"]})
    with monkeypatch.context() as patch:
        if refused:
            patch.setattr(seat.sb, "add_negotiation_rows", lambda *a, **k: {"status": "refused", "reason": "locked"})
        first, _plan, _alerts = _slot(seat, capsys, {"b1": True}, both(_on(6, "o1", "b1")))
    assert len(seat.sb.writes) == (0 if refused else 1)
    _firm_keeps(seat)
    _sent(seat, "o2", 12, 16)
    later, _plan, _alerts = _slot(seat, capsys, {}, both(_on(12, "o2", "b1")))
    assert [len(_told(seat, first)), len(_told(seat, later))] == told


def test_two_offers_alike_that_one_reading_tells_apart_by_their_day_both_reach_the_firm(tmp_path, monkeypatch, capsys):
    """Variation: one run, one back yes. FALSIFIER: let what this run tells silence the rest of it."""
    seat = _kept_by_the_firm_over(tmp_path, monkeypatch)
    _sent(seat, "o1", 6, 15)
    _sent(seat, "o2", 12, 15)
    task, _plan, _alerts = _slot(seat, capsys, {"b1": True}, both(_on(6, "o1", "b1"), _on(12, "o2", "b1")))
    assert len(_told(seat, task)) == 2


@pytest.mark.parametrize("entered", [False, True], ids=["told", "entered"])
@pytest.mark.parametrize(
    ("other", "emails"),
    [
        ({"payer": "Other Mutual"}, 1),
        ({"kind": "998_offer_to_us"}, 1),
        ({"kind": "counter_offer"}, 1),
        ({"payer": ""}, 1),
        ({"payer": "sample  MUTUAL"}, 0),
        ({}, 0),
    ],
    ids=["another payer", "a 998 offer", "a counter-offer", "no payer", "only its case and spaces", "the same offer"],
)
def test_an_offer_at_one_amount_is_the_one_heard_of_only_with_its_payer_and_kind(
    tmp_path, monkeypatch, capsys, entered, other, emails
):
    """FALSIFIER: go by the amount, and a second payer's offer reaches no one."""
    seat = _seat(tmp_path, monkeypatch)
    _save(seat, "b1", carrier_email(f"{OFFER} Dana Example.", 5), 5)
    _passed(seat)
    if not entered:
        _firm_keeps(seat)
    _sent(seat, "o1", 6, 15)
    first, _plan, _alerts = _slot(seat, capsys, {"b1": True}, both(_on(6, "o1", "b1")))
    assert (len(_told(seat, first)), len(seat.sb.writes)) == (1, int(entered))
    _firm_keeps(seat)
    _sent(seat, "o2", 12, 16)
    later, _plan, _alerts = _slot(seat, capsys, {}, both(_on(12, "o2", "b1") | other))
    assert len(_told(seat, later)) == emails


def test_a_payer_the_readers_do_not_agree_on_proves_nothing(tmp_path, monkeypatch, capsys):
    """Variation. FALSIFIER: take the first reader's."""
    seat = _kept_by_the_firm_over(tmp_path, monkeypatch)
    told = []
    for fid, day in (("o1", 6), ("o2", 12)):
        _sent(seat, fid, day, 9 + day)
        lists = both(_on(day, fid, "b1"))
        lists[-1]["events"][0] = {**lists[-1]["events"][0], "payer": "Other Mutual"}
        task, _plan, _alerts = _slot(seat, capsys, {"b1": True} if fid == "o1" else {}, lists)
        told.append(len(_told(seat, task)))
    assert told == [1, 1]


def test_a_row_refused_in_quiet_is_not_heard_of_by_another_rows_email(tmp_path, monkeypatch, capsys):
    """Two rows in one run, the firm told of one. FALSIFIER: go by any email the matter sent."""
    other = "We are authorized to offer $20,000 to resolve all claims."
    seat = _seat(tmp_path, monkeypatch)
    _save(seat, "b1", carrier_email(f"{OFFER} Dana Example.", 5), 5)
    _passed(seat)
    _sent(seat, "o1", 6, 15)
    _sent(seat, "o2", 7, 15, other)
    state_mod.dump(seat.state / state_mod.QUIET, {M1: ["o1"]})
    loud = _on(7, "o2") | {"amount": 20_000, "sentence": other, "amount_words": other}
    with monkeypatch.context() as patch:
        patch.setattr(seat.sb, "add_negotiation_rows", lambda *a, **k: {"status": "refused", "reason": "locked"})
        first, plan, _alerts = _slot(seat, capsys, {"b1": True}, both(_on(6, "o1", "b1"), loud))
    assert len(plan["documents"]) == 2 and len(_told(seat, first)) == 1
    _firm_keeps(seat)
    _sent(seat, "o3", 12, 16)
    later, _plan, _alerts = _slot(seat, capsys, {}, both(_on(12, "o3", "b1")))
    assert len(_told(seat, later)) == 1


SHOWN = {"tab": 1, "side": "theirs", "cents": 1_500_000, "kind": "offer", "payer": "sample mutual"}


@pytest.mark.parametrize("key", ["matter_id", *SHOWN])
def test_each_part_of_an_offer_is_needed_to_prove_the_firm_heard_of_it(key):
    """FALSIFIER: leave any one of them out of the comparison, or take one that is missing for a match."""
    hold, asked = {**SHOWN, "matter_id": M1, "files": ["b1"], "told": ["2026-10-06"]}, {"b1": {"heard": []}}
    assert had.told_of([hold], asked, M1, SHOWN, {"b1"})
    assert not had.told_of([hold | {key: "another"}], asked, M1, SHOWN, {"b1"})
    assert not had.told_of([{k: v for k, v in hold.items() if k != key}], asked, M1, SHOWN, {"b1"})
    if key != "matter_id":
        assert had.told_of([], {"b1": {"heard": [SHOWN]}}, M1, SHOWN, {"b1"})
        assert not had.told_of([], {"b1": {"heard": [SHOWN | {key: "another"}]}}, M1, SHOWN, {"b1"})


def test_a_hold_the_firm_was_not_sent_and_an_offer_with_no_amount_prove_nothing():
    """FALSIFIER: go by the offer alone; or take "no amount" twice for one offer."""
    hold, bare = {**SHOWN, "matter_id": M1, "files": ["b1"]}, SHOWN | {"cents": None}
    assert not had.told_of([hold], {"b1": {"heard": []}}, M1, SHOWN, {"b1"})
    assert not had.told_of([hold | bare | {"told": ["2026-10-06"]}], {"b1": {"heard": [bare]}}, M1, bare, {"b1"})


def test_of_the_list_the_first_release_to_ask_kept_only_what_moves_money_is_a_yes(tmp_path):
    state_mod.dump(tmp_path / state_mod.ASKED_BACK, {M1: ["b1", "b2"]})
    state_mod.dump(tmp_path / state_mod.MOVES, {state_mod.SINCE: TODAY, M1: ["b1", "x1"]})
    assert {f: r["yes"] for f, r in state_mod.asked(tmp_path, M1).items()} == {"b1": True, "b2": False}


def test_what_only_smd_was_told_of_a_back_yes_the_firm_has_not_heard(tmp_path, monkeypatch, capsys):
    """FALSIFIER: take any hold that names it for an email the firm got."""
    seat = _kept_by_the_firm_over(tmp_path, monkeypatch)
    _new(seat, "n1", 9, "Please call me.")
    task, _plan, alerts = _slot(seat, capsys, {"b1": True}, both(_offer("b1")))
    assert (alerts, _told(seat, task), ["told" in h for h in _holds(seat)]) == (1, [], [False])
    _sent(seat, "o1", 12, 15)
    task, _plan, _alerts = _slot(seat, capsys, {}, both(_on(12, "o1", "b1")))
    assert len(_told(seat, task)) == 1


def test_the_same_amount_told_from_papers_that_cite_no_back_yes_proves_nothing_of_one_that_does(
    tmp_path, monkeypatch, capsys
):
    """FALSIFIER: go by the amount, and not by the email both cite."""
    seat = _kept_by_the_firm_over(tmp_path, monkeypatch)
    _sent(seat, "o1", 6, 15)
    task, _plan, _alerts = _slot(seat, capsys, {"b1": True}, both(_on(6, "o1")))
    assert len(_told(seat, task)) == 1
    _sent(seat, "o2", 12, 16)
    task, _plan, _alerts = _slot(seat, capsys, {}, both(_on(12, "o2", "b1")))
    assert len(_told(seat, task)) == 1


@pytest.mark.parametrize("other", ["an acceptance", "another plaintiff's"])
@pytest.mark.parametrize("entered", [False, True], ids=["told", "entered"])
def test_another_event_at_the_same_amount_over_one_back_yes_reaches_the_firm(
    tmp_path, monkeypatch, capsys, entered, other
):
    """FALSIFIER: go by the amount alone, and not by whose tab it is for or whether it ends the matter."""
    seat = _seat(tmp_path, monkeypatch)
    seat.sb.tabs[M1][1] = {"name": "Robin Example", "rows": {}, "details": None}
    words = "We accept your demand of $15,000." if other == "an acceptance" else f"{OFFER} Robin Example."
    _save(seat, "b1", carrier_email(f"{OFFER} {words} Dana Example.", 5), 5)
    _passed(seat)
    if not entered:
        _firm_keeps(seat)
    _sent(seat, "o1", 6, 15)
    first, _plan, _alerts = _slot(seat, capsys, {"b1": True}, both(_on(6, "o1", "b1")))
    assert (len(_told(seat, first)), len(seat.sb.writes)) == (1, int(entered))
    _firm_keeps(seat)
    seat.sb.tabs[M1][1] |= {"rows": {0: {"row": 0, "offer_amount": "9000", "offer_date": "2026-09-01"}}}
    seat.sb.tabs[M1][1]["details"] = "Ours."
    _sent(seat, "o2", 12, 16, words)
    said = _on(12, "o2", "b1")
    if other == "an acceptance":
        said |= {"kind": "acceptance", "sentence": words, "amount_words": words}
    else:
        said |= {"tab": 2, "about_words": "Robin Example"}
    later, _plan, _alerts = _slot(seat, capsys, {}, both(said))
    assert len(_told(seat, later)) == 1


def test_a_plan_the_first_release_to_ask_saved_keeps_who_was_asked_before_it(tmp_path, monkeypatch, capsys):
    """Its plan lists this run's alone. FALSIFIER: put it in place of what is kept, and the rest are asked again."""
    whole = enter_apply.apply

    def older(work_kind: Any, task_id: str, plan: dict[str, Any]) -> None:
        for mp in plan["matters"]:
            mp["asked_back"] = ["b1"]
        whole(work_kind, task_id, plan)

    seat = _seat(tmp_path, monkeypatch)
    _old(seat, 3, 2)
    _new(seat, "n1", 9, "Please call me.")
    _slot(seat, capsys, {"b000": False, "b001": False})
    with monkeypatch.context() as patch:
        patch.setattr(enter_apply, "apply", older)
        _new(seat, "n2", 10, "Please call me.")
        _slot(seat, capsys, {})
    assert set(_asked(seat)) == {"b000", "b001", "b1"}
    _new(seat, "n3", 11, "Please call me.")
    _task, plan, _alerts = _slot(seat, capsys, {})
    assert plan["back"] == []


def test_over_what_the_first_release_to_ask_left_a_new_offer_reaches_the_firm_at_once(tmp_path, monkeypatch, capsys):
    """Its yes is in ``moves.json`` as one a run read. FALSIFIER: believe that in the slot that sets it right."""
    seat = _seat(tmp_path, monkeypatch)
    _firm_keeps(seat)
    _save(seat, "b1", carrier_email(f"{OFFER} Dana Example.", 5), 5)
    _passed(seat)
    state_mod.dump(seat.state / state_mod.ASKED_BACK, {M1: ["b1"]})
    state_mod.dump(seat.state / state_mod.MOVES, {state_mod.SINCE: TODAY, M1: ["b1"]})
    _sent(seat, "o1", 12, 15)
    task, _plan, _alerts = _slot(seat, capsys, {}, both(_on(12, "o1", "b1")))
    assert len(_told(seat, task)) == 1 and _asked(seat) == {"b1": True}
    assert set(_state(seat, state_mod.MOVES)) == {"since"}


def test_a_hold_and_check_of_given_papers_shows_a_back_yes_beside_them(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    _save(seat, "b1", carrier_email(f"{OFFER} Dana Example.", 5), 5)
    _passed(seat)
    _new(seat, "n1", 9, "Please call me.")
    _slot(seat, capsys, {"b1": True})
    _new(seat)
    got = view_mod.given_view(seat.work_kind, view_mod.env_of_seat(seat.work_kind), seat.sb, tmp_path / "s", ["o1"])
    assert "b1" in [d["file_id"] for d in got.earlier[M1]]


@pytest.mark.parametrize("days", [(6, 12, 14), (14, 12, 6), (12, 6, 14)])
def test_two_later_papers_that_repeat_what_a_back_yes_shows_tell_the_firm_nothing_more(
    tmp_path, monkeypatch, capsys, days
):
    """Variation: no run ever reads the yes as new; the firm heard of the offer from a new paper that cites it. Another
    figure it shows is another offer. FALSIFIER: go by the day alone, and each later paper is an email; or call the
    whole email heard of, and its other offer is no one's."""
    seat = _seat(tmp_path, monkeypatch)
    _firm_keeps(seat)
    other = "We are authorized to offer $20,000 to resolve all claims."
    _save(seat, "b1", carrier_email(f"{OFFER} {other} Dana Example.", 5), 5)
    _passed(seat)
    told = []
    for n, day in enumerate(days):
        _sent(seat, f"o{n}", day, 15 + n)
        task, _plan, _alerts = _slot(seat, capsys, {"b1": True} if n == 0 else {}, both(_on(day, f"o{n}", "b1")))
        told.append(len(_told(seat, task)))
    assert told == [1, 0, 0]
    _sent(seat, "x1", 16, 19, other)
    said = _on(16, "x1", "b1") | {"amount": 20_000, "sentence": other, "amount_words": other}
    task, _plan, _alerts = _slot(seat, capsys, {}, both(said))
    assert len(_told(seat, task)) == 1


def test_an_offer_only_a_yes_shows_is_smds_once_and_the_firm_hears_nothing(tmp_path, monkeypatch, capsys):
    """The mirror. FALSIFIER: take a yes for a new paper."""
    seat = _seat(tmp_path, monkeypatch)
    _mail(seat, "b1", CARRIER, FIRM, 5, f"{OFFER} Dana Example.")
    _passed(seat)
    _new(seat, "n1", 9, "Please call me.")
    task, _plan, alerts = _slot(seat, capsys, {"b1": True}, both(_offer("b1")))
    assert (alerts, _told(seat, task), seat.sb.writes) == (1, [], [])
    assert [h["reason"] for h in _holds(seat)] == [EARLIER_ONLY]
    _new(seat, "n2", 20, "Thank you.")
    task, _plan, alerts = _slot(seat, capsys, {}, both(_offer("b1")))
    assert (alerts, _told(seat, task), len(_holds(seat))) == (0, [], 1)


def test_an_offer_only_a_yes_shows_whose_day_the_readers_differ_on_reaches_nobody(tmp_path, monkeypatch, capsys):
    """FALSIFIER: ask about what no new paper shows, now that a yes is no paper the firm has heard of."""
    seat = _seat(tmp_path, monkeypatch)
    _mail(seat, "b1", CARRIER, FIRM, 5, f"{OFFER} Dana Example.")
    _passed(seat)
    _new(seat, "n1", 9, "Please call me.")
    days = [f"2026-10-{5 + n:02d}" for n in range(votes.READERS)]
    lists = [listed(_offer("b1") | {"date": day}) for day in days]
    task, _plan, alerts = _slot(seat, capsys, {"b1": True}, lists)
    assert (alerts, _told(seat, task), seat.sb.writes, _holds(seat)) == (0, [], [], [])


def test_a_word_release_beside_a_no_is_in_front_of_nobody_and_beside_a_yes_it_can_be_cited(
    tmp_path, monkeypatch, capsys
):
    """Variation: the earlier emails answer both ways, and the one paper that shows the event is a Word file saved
    beside one of them alone. FALSIFIER: take every paper of the plan, and what no reader was given counts."""
    for answer, held in ((False, 0), (True, 1)):
        seat = _seat(tmp_path / str(answer), monkeypatch)
        _old(seat, 3, 6)
        seat.sb.add_file(
            "w1",
            "Dana Example",
            docx(f"October 3, 2026\nRe: Dana Example\n{SETTLED}\nSample Mutual"),
            "2026-10-03T18:30:00Z",
            ext=".docx",
        )
        _passed(seat)
        _new(seat, "n1", 13, "Please send the tax form.")
        said = event([("w1", 0)], SETTLED, "acceptance", 42500, "2026-10-03", date_words="October 3, 2026")
        _slot(seat, capsys, {"b000": answer, "b001": not answer}, both(said))
        earlier = [h for h in _holds(seat) if h["files"] == ["w1"] and h["reason"] == EARLIER_ONLY]
        assert len(earlier) == held and seat.sb.writes == []


# -- never new, never asked twice ----------------------------------------------------------------------------------------


def test_earlier_emails_are_asked_once_and_never_become_new(tmp_path, monkeypatch, capsys):
    """FALSIFIER: keep a yes as a new email's is, and it leaves the cursor and is planned, read and announced."""
    seat = _seat(tmp_path, monkeypatch)
    _old(seat, 3, 4)
    before = _cursor(seat)
    _new(seat)
    task, _plan, _alerts = _slot(seat, capsys, {"b000": True, "b001": False}, both(_offer("o1")), 700)
    assert _asked(seat) == {"b000": True, "b001": False}  # and not in moves.json: no run read it as new
    assert set(_state(seat, state_mod.MOVES)) == {"since"} and len(seat.notices(task)) == 1
    names = (state_mod.NOT_READ, state_mod.RETRYING, state_mod.QUIET, state_mod.ATTEMPTS)
    assert [_state(seat, n) for n in names] == [{}, {}, {}, {}]
    assert {k: v for k, v in _cursor(seat).items() if k != "o1"} == before
    for n in (16, 17):
        _new(seat, f"o{n}", n, "Please call me.")
        _task, plan, _alerts = _slot(seat, capsys, {})
        assert plan["planned"] == [f"o{n}"] and plan["back"] == []
        assert "b000" in [d["file_id"] for d in plan["earlier"]]


def test_a_yes_whose_matter_waits_for_the_next_slot_rides_then(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    _old(seat, 3)
    _new(seat)
    task = seat.submit()
    seat.take(task)
    plan = seat.plan(task, capsys)
    later = {"documents": [{"file_id": "o1", "later": "over_cap"}], "matters": []}
    rec = seat.record(task, plan, both()) | later | {"looked": {"b000": True}, "look_micros": 9}
    code, out = seat.enter(task, rec, capsys)
    assert code == 0 and seat.sb.writes == [], out
    task, plan, _alerts = _slot(seat, capsys, {}, both(_offer("o1")))
    assert (plan["planned"], [d["file_id"] for d in plan["earlier"]], plan["back"]) == (["o1"], ["b000"], [])
    assert _amounts(seat) == ["15000"] and len(seat.notices(task)) == 1


def test_an_earlier_email_the_record_does_not_name_is_asked_another_day(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    _old(seat, 3, 4)
    _new(seat)
    _slot(seat, capsys, {"b001": False}, both(_offer("o1")), 5)
    _new(seat, "o2", 16, "Please call me.")
    assert _back(_slot(seat, capsys, {})[1]) == ["b000"]


def test_an_answer_about_a_paper_or_another_matters_email_changes_nothing(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch, M2)
    _paper(seat, "rel", NOTE, "2026-10-03T18:20:00Z")
    _old(seat, 3)
    _old(seat, 3, mid=M2, stem="other")
    _new(seat)
    _slot(seat, capsys, {"rel": True, "other000": True, "b000": False}, both(_offer("o1")), 5)
    assert _asked(seat) == {"b000": False} and set(_state(seat, state_mod.MOVES)) == {"since"}


# -- no answer, and no fetch ---------------------------------------------------------------------------------------------


def _three_checks(seat: Seat, capsys: Any, looked: Any, lists: Any = ()) -> list[list[str]]:
    """Three checks of the matter, each on a new paper of its own: the earlier emails each asked about."""
    asked = []
    for n in (11, 12, 13):
        _new(seat, f"n{n}", n, "Please call me.")
        asked.append(_back(_slot(seat, capsys, looked, lists, 5)[1]))
    return asked


@pytest.mark.parametrize("cited", [False, True])
def test_a_third_silence_puts_an_earlier_email_in_front_of_the_next_readers_and_not_before(
    tmp_path, monkeypatch, capsys, cited
):
    """FALSIFIER: count the third silence as this run's yes, and an event is taken from a paper no reader was given; or
    leave it, and it is asked about and paid for at every check for ever."""
    seat = _seat(tmp_path, monkeypatch)
    _mail(seat, "b1", CARRIER, FIRM, 4, SETTLED)
    _passed(seat)
    said = event([("b1", 0)], SETTLED, "acceptance", 42500, "2026-10-04")
    asked = _three_checks(seat, capsys, {"b1": None}, both(said) if cited else ())
    assert asked == [["b1"]] * 3 and EARLIER_ONLY not in [h["reason"] for h in _holds(seat)]
    assert _state(seat, state_mod.ATTEMPTS) == {} and _asked(seat) == {"b1": True}
    if cited:
        return  # a reader that names a paper it was not given is no proof of it
    _new(seat, "n14", 14, "Please call me.")
    _task, plan, _alerts = _slot(seat, capsys, {}, both(said))
    assert plan["back"] == [] and "b1" in [d["file_id"] for d in plan["earlier"]]
    assert [h["reason"] for h in _holds(seat)].count(EARLIER_ONLY) == 1 and seat.sb.writes == []


def test_a_silence_is_counted_and_an_answer_clears_it(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    _old(seat, 3)
    for n, (answer, kept) in enumerate(((None, {"look:b000": 1}), (None, {"look:b000": 2}), (False, {}))):
        _new(seat, f"n{n}", 11 + n, "Please call me.")
        _slot(seat, capsys, {"b000": answer}, (), 5)
        assert _state(seat, state_mod.ATTEMPTS) == kept
    assert _asked(seat) == {"b000": False} and set(_state(seat, state_mod.MOVES)) == {"since"}


def test_an_earlier_email_whose_fetch_keeps_failing_is_let_go_after_three_checks_and_nobody_is_told(
    tmp_path, monkeypatch, capsys
):
    """FALSIFIER: count nothing, and it holds one of the matter's places and is fetched again at every check."""
    seat = _seat(tmp_path, monkeypatch)
    _old(seat, 3, 4)
    _fails(monkeypatch, "b001", Transient("could not be fetched now"))
    fetched, whole = [], doc_text.fetch
    monkeypatch.setattr(
        doc_text, "fetch", lambda s, mid, f, scratch: fetched.append(f["id"]) or whole(s, mid, f, scratch)
    )
    asked = _three_checks(seat, capsys, {"b000": False})
    assert asked == [["b000"], [], []] and "b001" in fetched
    assert _asked(seat) == {"b000": False, "b001": False} and _state(seat, state_mod.ATTEMPTS) == {}
    assert set(_state(seat, state_mod.MOVES)) == {"since"} and "b001" in _cursor(seat)
    fetched.clear()
    _new(seat, "n14", 14, "Please call me.")
    _slot(seat, capsys, {})
    assert "b001" not in fetched and _holds(seat) == [] and seat.client.alerts == []


def test_one_fetched_after_two_failures_is_asked_and_its_tries_are_forgotten(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    _old(seat, 3)
    whole = doc_text.fetch
    _fails(monkeypatch, "b000", Transient("could not be fetched now"))
    for n in (11, 12):
        _new(seat, f"n{n}", n, "Please call me.")
        _slot(seat, capsys, {})
    assert _state(seat, state_mod.ATTEMPTS) == {"look:b000": 2}
    monkeypatch.setattr(doc_text, "fetch", whole)
    _new(seat, "n13", 13, "Please call me.")
    assert _back(_slot(seat, capsys, {"b000": True}, (), 5)[1]) == ["b000"]
    assert _state(seat, state_mod.ATTEMPTS) == {} and _asked(seat) == {"b000": True}


def test_an_earlier_email_that_can_never_be_opened_is_not_tried_again(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    _old(seat, 3, 4)
    _fails(monkeypatch, "b001", doc_text.Unreadable("not_available"))
    _new(seat)
    _slot(seat, capsys, {}, both(_offer("o1")))
    assert _asked(seat) == {"b001": False} and _state(seat, state_mod.ATTEMPTS) == {}


# -- deleted between the plan and the write ------------------------------------------------------------------------------


@pytest.mark.parametrize("kept_reads", [True, False])
def test_a_yes_deleted_before_the_write_finishes_on_the_kept_reads_or_reads_again(
    tmp_path, monkeypatch, capsys, kept_reads
):
    seat = _seat(tmp_path, monkeypatch)
    said = _settlement(seat)
    _new(seat, "n1", 13, "Please send the tax form.")
    task = seat.submit()
    seat.take(task)
    rec = seat.record(task, seat.plan(task, capsys), both(said))
    rec |= {"looked": {"b0": True, "b1": True, "b2": True}, "look_micros": 5}
    seat.sb.files[M1] = [f for f in seat.sb.files[M1] if f["id"] != "b2"]
    if not kept_reads:
        plan_budget.forget(seat.work_kind, task)
    code, out = seat.enter(task, rec, capsys)
    assert code == (0 if kept_reads else 5), out
    assert len(_holds(seat)) == int(kept_reads) and seat.sb.writes == []
    assert bool(_state(seat, state_mod.LOOK_SPEND)) is kept_reads


# -- what the looks cost ---------------------------------------------------------------------------------------------------


def test_the_looks_cost_is_the_days_once_a_task_however_often_it_is_said(tmp_path, monkeypatch, capsys):
    """Variation: the write stops partway and is run again after midnight. FALSIFIER: add it at each try, or to the day
    of the try, and the day's stop counts money nobody spent, or none of what was."""
    seat = _seat(tmp_path, monkeypatch)
    _old(seat, 3)
    _new(seat)
    task = seat.submit()
    seat.take(task)
    rec = seat.record(task, seat.plan(task, capsys), both(_offer("o1"))) | {"looked": {"b000": False}}
    rec["look_micros"] = 400_000
    dry = seat.dry(task, rec, capsys)
    assert _state(seat, state_mod.LOOK_SPEND) == {}
    seat.sb.crash_on = 1
    assert seat.enter(task, rec, capsys, dry=dry)[0] == 3
    assert _state(seat, state_mod.LOOK_SPEND) == {}  # not delivered
    monkeypatch.setattr(view_mod, "today", lambda: "2026-10-21")
    for _ in range(2):
        assert seat.enter(task, rec, capsys, dry=dry)[0] == 0
        assert _state(seat, state_mod.LOOK_SPEND) == {TODAY: {task: 400_000}}
    assert _amounts(seat) == ["15000"] and M1 not in (seat.state / state_mod.LOOK_SPEND).read_text()


def test_each_runs_looks_count_down_the_same_day(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    left = []
    for n in range(3):
        _save(seat, f"e{n}", carrier_email("Hello.", 5), 11 + n)
        left.append(_slot(seat, capsys, {f"e{n}": False}, (), 3_000_000)[1]["look_left_micros"])
    assert left == [7_000_000, 4_000_000, 1_000_000]


@pytest.mark.parametrize("raw", [-1, 1.5, True, "12", None, [1]])
def test_a_cost_that_is_no_whole_number_is_refused(raw: Any) -> None:
    rec = {"job": "t", "asks": votes.ASKS, "seen": "a" * 16, "documents": [], "matters": []}
    assert enter_record.parse(rec, "t", {})["look_micros"] is None
    assert enter_record.parse({**rec, "look_micros": 0}, "t", {})["look_micros"] == 0
    with pytest.raises(Refused):
        enter_record.parse({**rec, "look_micros": raw}, "t", {})


def test_a_record_whose_looks_cost_changed_is_the_same_record() -> None:
    rec = {"job": "t", "asks": votes.ASKS, "seen": "a" * 16, "documents": [], "matters": [], "looked": {"e1": True}}
    one, two = (enter_record.parse({**rec, **more}, "t", {}) for more in ({}, {"look_micros": 9}))
    assert enter_record.digest({}, one) == enter_record.digest({}, two)


# -- new emails left waiting -----------------------------------------------------------------------------------------------


def test_a_new_email_left_unasked_six_checks_is_told_once_and_an_answer_clears_it(tmp_path, monkeypatch, capsys):
    """FALSIFIER: tell it at every check past the sixth, or never, and SMD stops reading the line or has none."""
    seat = _seat(tmp_path, monkeypatch, M2)
    for mid, fid in ((M1, "e1"), (M1, "e2"), (M2, "f1")):
        _save(seat, fid, carrier_email("Hello.", 5), mid=mid)
    told = [_slot(seat, capsys, {"e2": False} if n == 2 else {} if n % 2 else None)[2] for n in range(look.WAITS + 2)]
    assert told == [0] * (look.WAITS - 1) + [1, 0, 0]
    (alert,) = seat.client.alerts
    assert alert["code"] == "review_held" and alert["detail"].endswith(
        "raised review_held: 2 new emails on 2 matters left waiting 6 checks for a first look (waiting emails, not held offers)"
    )
    assert _holds(seat) == [] and _state(seat, state_mod.NOT_READ) == {M1: ["e2"]}
    assert _state(seat, state_mod.ATTEMPTS) == {f"wait:{M1}:e1": 8, f"wait:{M2}:f1": 8}
    _slot(seat, capsys, {"e1": False, "f1": True})
    assert _state(seat, state_mod.ATTEMPTS) == {} and len(seat.client.alerts) == 1


def test_an_email_asked_and_not_answered_is_not_one_left_waiting(tmp_path, monkeypatch, capsys):
    """Variation: it waited four checks, was asked and gave no answer, and then was deleted from the matter."""
    seat = _seat(tmp_path, monkeypatch)
    _save(seat, "e1", carrier_email("Hello.", 5))
    for _ in range(4):
        _slot(seat, capsys, {})
    assert _state(seat, state_mod.ATTEMPTS) == {f"wait:{M1}:e1": 4}
    _slot(seat, capsys, {"e1": None})
    assert _state(seat, state_mod.ATTEMPTS) == {"look:e1": 1}
    _slot(seat, capsys, {})
    seat.sb.files[M1].clear()
    _slot(seat, capsys, {})
    assert f"wait:{M1}:e1" not in _state(seat, state_mod.ATTEMPTS) and seat.client.alerts == []


def test_a_held_offer_and_a_waiting_email_are_told_apart_in_one_line(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    _save(seat, "e1", carrier_email("Hello.", 5))
    state_mod.dump(seat.state / state_mod.ATTEMPTS, {state_mod.wait_key(M1, "e1"): look.WAITS - 1})
    said = _settlement(seat)
    _save(seat, "e1b", carrier_email("Hello.", 5), 12)
    state_mod.dump(seat.state / state_mod.ATTEMPTS, {state_mod.wait_key(M1, "e1b"): look.WAITS - 1})
    _new(seat, "n1", 13, "Please send the tax form.")
    _slot(seat, capsys, {"b0": True, "b1": True, "b2": True}, both(said), 5)
    (alert,) = seat.client.alerts
    assert "1 new email on 1 matter left waiting" in alert["detail"]
    assert alert["detail"].endswith("; 1 event left off; matter 915260")


# -- a release apart ----------------------------------------------------------------------------------------------------------


def test_a_workspace_of_the_release_before_leaves_the_earlier_emails_unasked_and_records_no_cost(
    tmp_path, monkeypatch, capsys
):
    seat = _seat(tmp_path, monkeypatch)
    _old(seat, 3)
    _new(seat)
    _save(seat, "e1", carrier_email("Hello.", 5), 15)
    task, plan, _alerts = _slot(seat, capsys, {"e1": True}, both(_offer("o1")))
    assert _back(plan) == ["b000"] and len(seat.notices(task)) == 1
    assert [_state(seat, n) for n in (state_mod.ASKED_BACK, state_mod.LOOK_SPEND, state_mod.ATTEMPTS)] == [{}, {}, {}]
    assert _state(seat, state_mod.MOVES)[M1] == ["e1"]


def test_a_plan_the_release_before_saved_is_finished_by_this_one(tmp_path, monkeypatch, capsys):
    """The seat was updated between the dry run and the confirm, which writes the plan that was saved."""
    whole, finished = enter_apply.apply, []

    def older(work_kind: Any, task_id: str, plan: dict[str, Any]) -> None:
        finished.append(plan.pop("look_spend"))
        for mp in plan["matters"]:
            finished.append(mp.pop("asked_back"))
        whole(work_kind, task_id, plan)

    monkeypatch.setattr(enter_apply, "apply", older)
    seat = _seat(tmp_path, monkeypatch)
    _new(seat)
    task, _plan, _alerts = _slot(seat, capsys, {}, both(_offer("o1")))
    assert _amounts(seat) == ["15000"] and len(seat.notices(task)) == 1 and finished == [None, {}]
