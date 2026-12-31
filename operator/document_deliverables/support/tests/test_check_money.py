"""The checking agent's money and endings (check_agent.py, check_bound.py, check_spend.py): the two send-backs end
however the writer rewords, a malformed answer's retry never takes a later section's first call, and a call cut short
stays charged. Every name, amount, date and file here is invented."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from document_deliverables.support import check_agent, check_spend, facts_question, prepare_reads, verify_reader
from document_deliverables.support.check_questions import NoRoom, Unit
from document_deliverables.support.tests.check_support import (
    Confirm,
    Model,
    bill,
    doc,
    file_of,
    home_of,
    numbered,
    run,
    world,
)

__all__ = ["world"]

BILLS = "harbor.pdf"
BILL_PAGE = "Harbor Imaging statement. Billed 2,975.00. Paid 1,840.00. Balance 1,135.00."
GOOD = {"bills": [bill(a, BILLS, 1) for a in ("$1,840.00", "$1,135.00", "$2,975.00")]}


def _honest(unit: Unit, _r: int) -> dict[str, Any]:
    """A checker that finds a billed sentence wrong only when it states one of the page's paid or balance amounts."""
    out = []
    for n, t in numbered(unit.text).items():
        for said, prints in (("$1,840.00", "Paid 1,840.00"), ("$1,135.00", "Balance 1,135.00")):
            if said in t:
                out.append({"n": n, "verdict": "wrong", "what": "amount", "file": BILLS, "page": 1, "prints": prints,
                            "has": said})  # fmt: skip
    return {"findings": out, "asks": []}


def _ends(home: Path, sentence: str, model: Model) -> str:
    found, notes, _s = run(home, [file_of(doc(sentence))], model, GOOD)
    if found:
        return found[0]["say"].rsplit("Sent back", 1)[1].strip()
    return "stands" if any(n["code"] == facts_question.STANDS for n in notes) else "clear"


def test_a_reworded_sentence_keeps_its_count_and_stands_after_two(tmp_path: Path, world: Confirm) -> None:
    home, model = home_of(tmp_path, {BILLS: [BILL_PAGE]}), Model(_honest)
    words = ["the study", "that study", "this study", "the scan", "the imaging"]
    says = [_ends(home, f"Harbor Imaging billed $1,840.00 for {w}.", model) for w in words]
    assert says == ["1 of 2.", "2 of 2.", "stands", "stands", "stands"]


def test_a_corrected_value_clears_the_count_and_another_fact_on_the_page_has_its_own(
    tmp_path: Path, world: Confirm
) -> None:
    home, model = home_of(tmp_path, {BILLS: [BILL_PAGE]}), Model(_honest, catches=True)
    assert _ends(home, "Harbor Imaging billed $1,840.00 for the study.", model) == "1 of 2."
    assert _ends(home, "Harbor Imaging billed $1,135.00 for that study.", model) == "1 of 2."  # another dispute
    assert _ends(home, "Harbor Imaging billed $2,975.00 for the study.", model) == "clear"  # what the page prints
    assert _ends(home, "Harbor Imaging billed $1,840.00 for the scan.", model) == "1 of 2."  # cleared, counts anew


def test_a_refusal_not_confirmed_for_want_of_room_keeps_its_count(
    tmp_path: Path, world: Confirm, monkeypatch: pytest.MonkeyPatch
) -> None:
    home, model = home_of(tmp_path, {BILLS: [BILL_PAGE]}), Model(_honest)
    assert _ends(home, "Harbor Imaging billed $1,840.00 for the study.", model) == "1 of 2."
    real = facts_question._read
    monkeypatch.setattr(facts_question, "_read", lambda *a, **k: None)  # no room for the confirming read
    assert _ends(home, "Harbor Imaging billed $1,840.00 for that study.", model) == "clear"  # a note, not refused
    monkeypatch.setattr(facts_question, "_read", real)
    assert _ends(home, "Harbor Imaging billed $1,840.00 for this study.", model) == "2 of 2."  # the count was kept


def test_a_malformed_first_answer_s_retry_waits_for_every_first_call(
    tmp_path: Path, world: Confirm, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(facts_question, "SECTION_CHARS", 60)
    monkeypatch.setattr(prepare_reads, "side_ceiling", lambda home: 0.021)  # room for exactly both first calls
    seen: list[str] = []

    def rule(unit: Unit, _r: int) -> Any:
        seen.append(unit.key)
        return "not json" if unit.key == "Letter.docx#0#0" and seen.count(unit.key) == 1 else {"findings": []}

    model = Model(rule)
    first = "Harbor Imaging billed $1,840.00 for the study."
    _f, notes, _s = run(home_of(tmp_path, {BILLS: [BILL_PAGE]}),
                        [file_of(doc(first, "A second paragraph of the letter, Harbor Imaging, $1,840.00 paid."))],
                        model, GOOD)  # fmt: skip
    calls = [k for _m, k, *_r in model.calls]
    assert calls[:2] == ["Letter.docx#0#0", "Letter.docx#1#0"]  # the second section's first call before any retry
    assert {"code": "checker_partial", "at": [1, 2]} in notes  # the retry had no room: the first section unread


class _Purse:
    def __init__(self, left: float) -> None:
        self.left, self.charged, self.committed = left, 0.0, 0.0

    @property
    def spent(self) -> float:  # no ledger rows: only what was charged
        return self.charged

    def fits(self, cost: float) -> bool:
        return self.spent + self.committed + cost <= self.left + 1e-9

    def charge(self, cost: float) -> None:
        self.charged += cost


def _bare_run(purse: _Purse) -> check_agent.Run:
    return check_agent.Run(None, None, "m", "", None, lambda *a, **k: "", 1e18, lambda: 0.0, purse=purse)  # type: ignore[arg-type]


def test_a_call_cut_short_after_it_may_have_been_billed_stays_charged() -> None:
    purse = _Purse(0.03)
    run = _bare_run(purse)

    def stalled() -> str:
        raise verify_reader.Unavailable("ReadTimeout")  # a deadline or stall after the request went out

    def refused() -> str:
        raise verify_reader.Unavailable("no_client_key", permanent=True)  # refused before any answer

    with pytest.raises(verify_reader.Unavailable):
        run.guarded(stalled, _cost=0.02)
    assert purse.spent == pytest.approx(0.02) and purse.committed == 0.0
    with pytest.raises(NoRoom):  # what is left is not there any more
        run.guarded(lambda: "x", _cost=0.02)
    with pytest.raises(verify_reader.Unavailable):
        run.guarded(refused, _cost=0.01)
    assert purse.spent == pytest.approx(0.02)  # a refusal before any answer is not billed
    assert check_spend.billed(TimeoutError()) and not check_spend.billed(verify_reader.Unavailable("x", permanent=True))


CARE = "Visit note. Discussed surgery and injections at length."


def _action(unit: Unit, _r: int) -> dict[str, Any]:
    return {"findings": [{"n": n, "verdict": "wrong", "what": "action", "file": "notes.pdf", "page": 1,
                          "prints": "Discussed surgery and injections"}
                         for n, t in numbered(unit.text).items() if "recommended" in t or "advised" in t]}  # fmt: skip


def test_a_claim_with_no_value_is_its_own_dispute_and_a_rewording_of_it_is_not(tmp_path: Path, world: Confirm) -> None:
    home, model = home_of(tmp_path, {"notes.pdf": [CARE]}), Model(_action)
    good = {"claims": [{"text": "Dr. Quill", "file": "notes.pdf", "page": 1, "quote": "Visit note"}]}

    def ends(*lines: str) -> str:
        found, notes, _s = run(home, [file_of(doc(*lines))], model, good)
        if found:
            return found[0]["say"].rsplit("Sent back", 1)[1].strip()
        return "stands" if any(n["code"] == facts_question.STANDS for n in notes) else "clear"

    assert ends("Intro.", "Dr. Quill recommended surgery.") == "1 of 2."
    assert ends("Intro two.", "Dr. Quill advised surgery.") == "2 of 2."  # reworded, the same claim
    assert ends("Dr. Quill recommended injections.") == "1 of 2."  # another claim on the same words: sent back


def test_a_new_wrong_value_at_each_revision_still_ends_and_a_corrected_one_clears_both(
    tmp_path: Path, world: Confirm
) -> None:
    home = home_of(tmp_path, {BILLS: [BILL_PAGE]})

    def paid(unit: Unit, _r: int) -> dict[str, Any]:
        return {"findings": [{"n": n, "verdict": "wrong", "what": "amount", "file": BILLS, "page": 1,
                              "prints": "Paid 1,840.00"} for n, t in numbered(unit.text).items()
                             if "billed" in t and "1,840" not in t]}  # fmt: skip

    model = Model(paid)
    out = []
    for v in ["1,850", "1,860", "1,870"]:
        found, notes, _s = run(home, [file_of(doc(f"Harbor Imaging billed ${v}.00 for the study."))], model,
                               {"bills": [bill(f"${v}.00", BILLS, 1)]})  # fmt: skip
        out.append(found[0]["say"].rsplit("Sent back", 1)[1].strip() if found else
                   "stands" if any(n["code"] == facts_question.STANDS for n in notes) else "clear")  # fmt: skip
    assert out == ["1 of 2.", "2 of 2.", "stands"]
    from document_deliverables.support import check_bound

    run(home, [file_of(doc("Harbor Imaging billed $1,840.00 for the study."))], model, GOOD)  # what the page prints
    assert check_bound.seen(home) == {}


def test_a_page_holding_none_of_the_claims_words_still_keeps_two_claims_apart() -> None:
    from document_deliverables.support import facts_dispute

    f = {"what": "action", "prints": "Discussed physical therapy"}
    keys = {facts_dispute.dispute_key("v", BILLS, "p1", f, f"Dr. Quill recommended {w}.") for w in ["surgery", "rest"]}
    assert len(keys) == 2


class _Rows:
    """A purse whose ledger rows are set by hand: ``rows`` is what they priced."""

    def __init__(self) -> None:
        self.rows, self.charged, self.committed, self.left = 0.0, 0.0, 0.0, 1.0

    @property
    def spent(self) -> float:
        return self.rows + self.charged

    def fits(self, cost: float) -> bool:
        return self.spent + self.committed + cost <= self.left + 1e-9

    def charge(self, cost: float) -> None:
        self.charged += cost


def _rows_run(purse: _Rows) -> check_agent.Run:
    return check_agent.Run(None, None, "m", "", None, None, float("inf"), lambda: 0.0, purse=purse)  # type: ignore[arg-type]


def test_calls_that_overlap_are_each_charged_when_no_row_priced_them() -> None:
    purse = _Rows()
    run = _rows_run(purse)
    a, b = run._hold(0.001), run._hold(0.001)  # both running at once, as the read's threads do
    run._release(0.001, a, True)
    run._release(0.001, b, True)  # the first one's charge is not a row that priced this one
    assert purse.charged == pytest.approx(0.002) and purse.committed == 0


def test_one_row_priced_beside_two_calls_settles_only_one_of_them() -> None:
    purse = _Rows()
    run = _rows_run(purse)
    a, b = run._hold(0.001), run._hold(0.001)
    purse.rows += 0.0004  # one row lands while both run
    run._release(0.001, a, True)
    run._release(0.001, b, True)
    assert purse.charged == pytest.approx(0.001)
