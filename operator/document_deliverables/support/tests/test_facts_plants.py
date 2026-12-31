"""The planted errors of the facts checker (facts_plants.py). Every value is invented."""

from __future__ import annotations

import json
from pathlib import Path

from document_deliverables.support import facts_plants, prepare_reads
from document_deliverables.support import facts_question as fq
from document_deliverables.support import result_sweep as rs
from document_deliverables.support import verify_statements as vs
from document_deliverables.support.check_questions import Material, Unit


def _unit(lines: list[str], pages: list[str]) -> Unit:
    sts = [vs.Statement("L.docx", "body", n, 1, t, "", vs.valued(t)) for n, t in enumerate(lines, 1)]
    material = [Material("text", f"r.pdf | page {n}", p) for n, p in enumerate(pages, 1)]
    return Unit("L.docx#0#0", fq.text_of(sts), material, {"file": "L.docx", "lines": sts})


def test_up_to_two_sentences_of_one_value_are_planted_with_values_no_handed_page_prints() -> None:
    unit = _unit(["Seen May 2, 2025.", "Paid $310.00 and $95.00.", "Billed $1,200.00.", "Seen June 9, 2025."],
                 ["Seen May 2, 2025.", "Billed 1,200.00. Seen June 9, 2025."])  # fmt: skip
    (copy,) = facts_plants.plant_units(None, unit, "seed-1") or []  # type: ignore[arg-type]
    assert copy.context["planted"] == [1, 3]  # the two-amount sentence is never planted
    pages = " ".join(m.text for m in unit.material)
    for n in copy.context["planted"]:
        st = copy.context["lines"][n - 1]
        assert st.text != unit.context["lines"][n - 1].text
        assert not (rs.cents(st.text) & rs.cents(pages)) and not (rs.dates(st.text) & rs.dates(pages))
    assert copy.key.endswith(":plant") and copy.material == unit.material


def test_nothing_plantable_is_no_copy() -> None:
    assert facts_plants.plant_units(None, _unit(["No value here."], ["Page."]), "s") is None  # type: ignore[arg-type]


def test_caught_and_the_rate_are_recorded_as_counts_only(tmp_path: Path) -> None:
    assert facts_plants.caught([1, 3], [{"n": 3}, {"n": 2}]) == [3]
    assert facts_plants.rate(9, 12) == 0.75 and facts_plants.rate(0, 0) is None
    assert facts_plants.record(tmp_path, "facts", 0, 0, read=False) is None  # no copy read this run
    assert facts_plants.record(tmp_path, "facts", 0, 0) == {"code": "checker_catch_rate", "at": [0, 0, 0, 0]}
    assert facts_plants.record(tmp_path, "facts", 9, 12, 1, 40) == {"code": "checker_catch_rate", "at": [9, 12, 1, 40]}
    lines = (tmp_path / prepare_reads.RUNS / facts_plants.RATE).read_text().splitlines()
    assert len(lines) == 2 and set(json.loads(lines[1])) == {"at", "question", "caught", "planted", "false_flags",
                                                              "sentences"}  # fmt: skip
