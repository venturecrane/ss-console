"""A filed document's planted errors must really be caught (check_agent.py, check_tally.py): a planted copy gets the
same rounds as its real section, a missed plant is read once more, and missed twice the filing waits as for an
unreachable model, on a rerun too. Every name, amount, date and file here is invented."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

import pytest

from document_deliverables.support import check_call, prepare_reads, verify_wait
from document_deliverables.support import result_sweep as rs
from document_deliverables.support.check_questions import Unit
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

PAGES = {"ledger.pdf": ["Statement of Quill Dental. Charged 418.25 on intake. Charged 77.10 on review."]}
LETTER = (
    "Quill Dental charged $418.25 at intake.",
    "A plain line of the letter.",
    "Quill Dental charged $77.10 later.",
)
OTHER = ("Quill Dental charged $77.10 later.", "Another plain line.", "Quill Dental charged $418.25 at intake.")
GOOD = {"bills": [bill("$418.25", "ledger.pdf", 1), bill("$77.10", "ledger.pdf", 1)]}
_AMOUNT = re.compile(r"\$[\d,]+\.\d\d")


def _unprinted(unit: Unit) -> dict[int, str]:
    """Each sentence's amount no handed page prints."""
    pages = " ".join(m.text for m in unit.material if not m.label.startswith("search for "))
    out = {}
    for n, t in numbered(unit.text).items():
        for said in _AMOUNT.findall(t):
            if rs.cents(said) - rs.cents(pages):
                out[n] = said
    return out


def follows_the_brief(unit: Unit, _r: int) -> dict[str, Any]:
    """A reader that does as the brief says: a sentence whose amount no handed page prints is asked about first
    ("search"), and flagged "unsupported" only once a search for it came back "(no page prints it)"."""
    searched = {m.label for m in unit.material if m.text == "(no page prints it)"}
    findings, asks = [], []
    for n, said in _unprinted(unit).items():
        if any(label.startswith(f"search for {said!r}") for label in searched):
            findings.append({"n": n, "verdict": "unsupported", "what": "amount"})
        else:
            asks.append({"n": n, "search": {"value": said, "kind": "amount", "near": "charged"}})
    return {"findings": findings, "asks": asks}


def never_flags(_unit: Unit, _r: int) -> dict[str, Any]:
    return {"findings": [], "asks": []}


def catches_only_the_second_copy(unit: Unit, _r: int) -> dict[str, Any]:
    planted = unit.context.get("planted") or []
    flags = [{"n": n, "verdict": "unsupported", "what": "amount"} for n in planted] if ":again" in unit.key else []
    return {"findings": flags, "asks": []}


def _go(home: Path, model: Model) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    return run(home, [file_of(doc(*LETTER)), file_of(doc(*OTHER), "Other.docx")], model, GOOD)


def _rate_lines(home: Path) -> list[dict[str, Any]]:
    path = home / prepare_reads.RUNS / "check-rate.jsonl"
    return [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []


def _keys(model: Model) -> list[str]:
    return [k for _m, k, _t, _l, _p in model.calls]


def test_a_reader_that_asks_before_it_flags_catches_its_plant(tmp_path: Path, world: Confirm) -> None:
    home = home_of(tmp_path, PAGES)
    model = Model(follows_the_brief, catches=False)
    found, notes, _s = _go(home, model)
    assert found == [] and "facts_not_verified" not in json.dumps(found)
    (rate,) = [n for n in notes if n["code"] == "checker_catch_rate"]
    caught, planted, _false, _sentences = rate["at"]
    assert caught == planted >= 1  # the plant's second round saw "(no page prints it)" and flagged it
    assert any(k.endswith(":plant:r2") for k in _keys(model)) and not any(":again" in k for k in _keys(model))


def test_a_reader_that_never_flags_a_plant_holds_the_filing_after_one_second_copy(tmp_path: Path,
                                                                                   world: Confirm) -> None:  # fmt: skip
    home = home_of(tmp_path, PAGES)
    model = Model(never_flags, catches=False)
    found, notes, skipped = _go(home, model)
    assert [(f["code"], f["file"], f["fixable"]) for f in found] == [
        ("facts_not_verified", "Letter.docx", False),
        ("facts_not_verified", "Other.docx", False),
    ]
    assert skipped == [] and not [n for n in notes if n["code"] == "verify_unreached"]
    keys = _keys(model)
    firsts = {k.removesuffix(":plant") for k in keys if k.endswith(":plant")}
    again = [k for k in keys if k.endswith(":again")]
    assert firsts and sorted(again) == sorted(f"{k}:again" for k in firsts)  # exactly one more copy per section
    (line,) = _rate_lines(home)
    assert line["caught"] == 0 and line["planted"] >= 2  # the miss is on the record


def test_a_reader_that_misses_the_first_copy_and_catches_the_second_passes(tmp_path: Path, world: Confirm) -> None:
    home = home_of(tmp_path, PAGES)
    found, notes, _s = _go(home, Model(catches_only_the_second_copy, catches=False))
    assert found == []
    (rate,) = [n for n in notes if n["code"] == "checker_catch_rate"]
    assert 0 < rate["at"][0] < rate["at"][1]  # the first copies missed, the second caught


@pytest.mark.parametrize("second", ["same reader", "a reader that now catches"])
def test_a_rerun_on_unchanged_files_never_turns_a_miss_into_a_pass(tmp_path: Path, world: Confirm,
                                                                    second: str) -> None:  # fmt: skip
    home = home_of(tmp_path, PAGES)
    assert {f["code"] for f in _go(home, Model(never_flags, catches=False))[0]} == {"facts_not_verified"}
    again = Model(never_flags, catches=False) if second == "same reader" else Model(follows_the_brief, catches=True)
    found, _n, _s = _go(home, again)
    assert {f["code"] for f in found} == {"facts_not_verified"}
    assert again.calls == []  # every answer from the cache: the same verdict at no cost
    assert len(_rate_lines(home)) == 1  # only fresh reads are counted


def test_a_plant_whose_later_round_has_no_room_is_unread_never_a_miss(tmp_path: Path, world: Confirm,
                                                                      monkeypatch: pytest.MonkeyPatch) -> None:  # fmt: skip
    monkeypatch.setattr(check_call, "project", lambda unit, *a, **k: 100.0 if unit.key.endswith(":plant:r2") else 0.01)
    home = home_of(tmp_path, PAGES)
    model = Model(follows_the_brief, catches=False)
    found, notes, _s = _go(home, model)
    assert found == []
    assert not any(":again" in k for k in _keys(model)) and not any(k.endswith(":plant:r2") for k in _keys(model))
    (line,) = _rate_lines(home)
    assert line["reason"] == "no_room" and line["planted"] == 0 and line["unplanted"] >= 1
    assert [n["at"] for n in notes if n["code"] == "checker_catch_rate"] == [[0, 0, 0, 0]]


def test_a_wrong_fact_is_said_alone_and_the_fixed_document_still_holds_on_its_missed_plant(tmp_path: Path,
                                                                                          world: Confirm) -> None:  # fmt: skip
    home = home_of(tmp_path, PAGES)

    def rule(unit: Unit, _r: int) -> dict[str, Any]:  # finds the real wrong amount, never a plant
        if "planted" in unit.context:
            return {"findings": []}
        return {"findings": [{"n": n, "verdict": "wrong", "what": "amount", "file": "ledger.pdf", "page": 1,
                              "prints": "Charged 418.25", "has": "another role"}
                             for n, t in numbered(unit.text).items() if "$418.00" in t]}  # fmt: skip

    wrong = [file_of(doc("Quill Dental charged $418.00 at intake.", "Quill Dental charged $77.10 later."))]
    found, _n, _s = run(home, wrong, Model(rule), GOOD)
    assert [f["code"] for f in found] == ["fact_differs_from_page"]  # only what the lead is to fix, nothing to leave
    assert not (home / verify_wait.MARK).exists()
    fixed = [file_of(doc("Quill Dental charged $418.25 at intake.", "Quill Dental charged $77.10 later."))]
    found, _n, _s = run(home, fixed, Model(rule), GOOD)
    assert [f["code"] for f in found] == ["facts_not_verified"]  # the fix filed nothing: the miss still holds
    mark = home / verify_wait.MARK
    old = mark.stat().st_mtime - verify_wait.WAIT_S - 5
    os.utime(mark, (old, old))
    found, notes, skipped = run(home, fixed, Model(rule), GOOD)
    assert found == [] and "verify_unreached" in [n["code"] for n in notes] and skipped == ["verify"]


def test_a_capped_long_document_reads_as_many_real_sections_as_with_no_plant(tmp_path: Path, world: Confirm,
                                                                             monkeypatch: pytest.MonkeyPatch) -> None:  # fmt: skip
    from document_deliverables.support import check_tally, facts_question

    monkeypatch.setattr(facts_question, "SECTION_CHARS", 60)
    monkeypatch.setattr(prepare_reads, "side_ceiling", lambda home: 0.2)
    letter = [file_of(doc(*[f"Quill Dental charged $418.25 at intake, visit {i}." for i in range(25)]))]

    def real(model: Model) -> set[str]:
        return {k.split(":")[0] for k in _keys(model) if ":plant" not in k and ":again" not in k}

    with_plants = Model(never_flags)
    found, notes, _s = run(home_of(tmp_path / "a", PAGES), letter, with_plants, GOOD)
    plain = Model(never_flags)
    with monkeypatch.context() as m:
        m.setattr(check_tally, "plants", lambda run, units: [])
        m.setattr("document_deliverables.support.check_agent._plants", lambda run, units: [])
        run(home_of(tmp_path / "b", PAGES), letter, plain, GOOD)
    assert real(with_plants) == real(plain) and len(real(plain)) < 25  # capped, and no real read given up
    assert found == []  # a proof with no room is never a refusal or a hold
    (rate,) = [n for n in notes if n["code"] == "checker_catch_rate"]
    assert rate["at"] == [0, 0, 0, 0] and rate.get("unread", 0) >= 1  # said, never silent


def test_a_planted_value_another_file_prints_is_never_planted(tmp_path: Path, world: Confirm,
                                                              monkeypatch: pytest.MonkeyPatch) -> None:  # fmt: skip
    from document_deliverables.support import facts_plants
    from document_deliverables.support import verify_statements as vs

    home = home_of(tmp_path, {**PAGES, "elsewhere.pdf": ["A later bill: charged 905.40 in full."]})
    made: list[list[str]] = []

    def plants(st: Any, page: str, seed: Any) -> list[str]:
        got = [st.text.replace("$418.25", "$905.40"), st.text.replace("$418.25", "$612.30")]
        made.append(got)
        return got if "$418.25" in st.text else []

    monkeypatch.setattr(vs, "plants", plants)
    model = Model(never_flags)
    run(home, [file_of(doc("Quill Dental charged $418.25 at intake."))], model, GOOD)
    planted = [t for _m, k, t, _l, _p in model.calls if k.endswith(":plant")]
    assert made and planted and "$612.30" in planted[0] and "$905.40" not in planted[0]  # another file prints it
    monkeypatch.setattr(vs, "plants", lambda st, page, seed: [st.text.replace("$418.25", "$905.40")])
    model = Model(never_flags)
    run(home_of(tmp_path / "b", {**PAGES, "elsewhere.pdf": ["Charged 905.40."]}),
        [file_of(doc("Quill Dental charged $418.25 at intake."))], model, GOOD)  # fmt: skip
    assert not any(k.endswith(":plant") for k in _keys(model))  # no value the search cannot reach: not planted
    assert facts_plants.plant_units(None, Unit("k", "", [], {"lines": []}), "s") is None


def test_a_value_printed_only_on_a_scan_is_never_planted(tmp_path: Path, world: Confirm,
                                                         monkeypatch: pytest.MonkeyPatch) -> None:  # fmt: skip
    from document_deliverables.support import verify_pictures as vp
    from document_deliverables.support import verify_statements as vs

    monkeypatch.setattr(vs, "plants", lambda st, page, seed: [st.text.replace("$418.25", "$905.40"),
                                                              st.text.replace("$418.25", "$612.30")])  # fmt: skip
    model = Model(never_flags)
    home = home_of(tmp_path, {**PAGES, "scan.pdf": [""]})
    out = home / "pages" / "id-1" / "1.txt"  # the lead's own reading of the scan, as row_tools ``save`` writes it
    out.parent.mkdir(parents=True)
    out.write_text(f"=== scan.pdf | page 1 | {vp.LEAD_MARK} ===\nA later bill: charged 905.40 in full.\n")
    run(home, [file_of(doc("Quill Dental charged $418.25 at intake."))],
        model, GOOD)  # fmt: skip
    planted = [t for _m, k, t, _l, _p in model.calls if k.endswith(":plant")]
    assert planted and "$612.30" in planted[0] and "$905.40" not in planted[0]  # opened, never searched: checked too
    blind = Model(never_flags)
    _f, notes, _s = run(home_of(tmp_path / "b", {"ledger.pdf": [*PAGES["ledger.pdf"], ""]}),
                        [file_of(doc("Quill Dental charged $418.25 at intake."))], blind, GOOD)  # fmt: skip
    assert not any(":plant" in k for k in _keys(blind)) and _f == []  # a page no one read: unknown, not planted
    assert [n["at"] for n in notes if n["code"] == "checker_catch_rate"] == [[0, 0, 0, 0]]


def test_the_replys_refusals_stand_alone_beside_a_missed_plant(tmp_path: Path, world: Confirm) -> None:
    from document_deliverables.support import reply_question
    from document_deliverables.support.tests import test_reply_question as rq

    home = home_of(tmp_path, PAGES)
    letter = [file_of(doc(*LETTER))]
    asking = {"form": "new_document", "message": rq.DELIVERED}
    found, _n, _s = run(home, letter, Model(rq.reader), GOOD, result=asking, row={"matter_id": "m-1"})
    assert {f["code"] for f in found} == {reply_question.ASKS}  # the reply's asks, said alone
    clean = {"form": "new_document", "message": rq.CLEAN}
    found, _n, _s = run(home, letter, Model(rq.reader), GOOD, result=clean, row={"matter_id": "m-1"})
    assert {f["code"] for f in found} == {"facts_not_verified"}  # the reply fixed, the missed plant still holds
