"""A filed document's planted errors must really be caught (check_agent.py, check_tally.py): a planted copy gets the
same rounds as its real section, a missed plant is read once more, and missed twice the filing waits as for an
unreachable model, on a rerun too. Every name, amount, date and file here is invented."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from workrunner_adapters import check_call, prepare_reads
from workrunner_adapters import result_sweep as rs
from workrunner_adapters.check_questions import Unit
from workrunner_adapters.tests.check_support import Confirm, Model, bill, doc, file_of, home_of, numbered, run, world

__all__ = ["world"]

PAGES = {"ledger.pdf": ["Statement of Quill Dental. Charged 418.25 on intake. Charged 77.10 on review."]}
LETTER = (
    "Quill Dental charged $418.25 at intake.",
    "A plain line of the letter.",
    "Quill Dental charged $77.10 later.",
)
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
    return run(home, [file_of(doc(*LETTER)), file_of(doc(*LETTER), "Other.docx")], model, GOOD)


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
    assert notes == [] and skipped == []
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
