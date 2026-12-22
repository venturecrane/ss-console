"""Every sentence a filed Word file prints is asked (facts_tables ``conserve``): body paragraphs, a short sentence,
and every sentence of a table cell, a cell of prose kept as its own lines with its row as context, nothing cut.
Every name, value and page here is invented."""

from __future__ import annotations

from pathlib import Path

import pytest

from packs.law_ca.tests import revise_support as docs
from workrunner_adapters import check_dry, facts_question, facts_sections, facts_tables
from workrunner_adapters.check_questions import Ctx
from workrunner_adapters.tests.check_support import bill, file_of, home_of, world

__all__ = ["world"]

LONG = ("Seen for continued lumbar pain with guarded range of motion and tenderness over the lower back on exam. "
        "The account shows $640.00 billed on May 2, 2025. Therapy was advised.")  # fmt: skip
SHORT = "Paid $75.00."


def _cell(text: str) -> str:
    return docs.cell(docs.para(docs.run(text)))


def _file() -> bytes:
    body = docs.para(docs.run("The visits follow. Each is listed below.")) + docs.para(docs.run(SHORT))
    table = docs.table([_cell("Provider"), _cell("Billed"), _cell("Notes")],
                       [_cell("Harbor Imaging"), _cell("$640.00"), _cell(LONG)],
                       [_cell("Quarry Clinic"), _cell("$310.00"), _cell("Seen once.")])  # fmt: skip
    return docs.docx(body + table + docs.para(docs.run("Ok.")))


def _ctx(home: Path, data: bytes) -> Ctx:
    from workrunner_adapters.result_check import prepared
    from workrunner_adapters.result_cites import Saved

    good = {"bills": [bill("$640.00", "acct.pdf", 1), bill("$75.00", "acct.pdf", 2)]}
    return Ctx(home, {"id": "r"}, {}, [file_of(data)], Saved(home, prepared(home)), good, {})


def test_every_sentence_is_asked_and_a_prose_cell_keeps_each_sentence_whole(tmp_path: Path) -> None:
    home = home_of(tmp_path, {"acct.pdf": ["Harbor Imaging billed 640.00 on 05/02/2025.", "Paid 75.00."]})
    ctx = _ctx(home, _file())
    units = facts_question.units(ctx, ctx.files[0])
    lines = [st for u in units for st in u.context["lines"]]
    texts = [st.text for st in lines]
    assert facts_sections.conserved(ctx, ctx.files[0])["dropped"] == {}
    c = facts_sections.conserved(ctx, ctx.files[0])
    assert c["in_units"] == c["sentences"] and c["sentences"] >= 9
    assert SHORT in texts and "Ok." in texts  # a short sentence is asked, not dropped for its length
    assert "The account shows $640.00 billed on May 2, 2025." in texts  # past 120 characters of its cell, whole
    assert "Therapy was advised." in texts
    (row,) = [st for st in lines if st.part == "table 1 row 2"]
    assert row.text == "Provider: Harbor Imaging; Billed: $640.00"  # the row's values, the prose cell its own lines
    prose = [st for st in lines if st.part == "table 1 row 2, Notes"]
    assert len(prose) == 3 and all(st.before == row.text for st in prose)
    assert any("Quarry Clinic" in t and "Seen once." in t for t in texts)  # a short cell is a value of its row
    unit = next(u for u in units if row in u.context["lines"])
    assert "(table 1 row 2, Notes) Therapy was advised." in unit.text  # its row is shown beside it, once
    assert facts_sections.unasked(ctx) == []
    facts_question.close(ctx)


def test_a_sentence_no_line_asks_is_a_note_never_silent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    real = facts_tables.statements
    monkeypatch.setattr(facts_tables, "statements", lambda *a, **k: real(*a, **k)[1:])  # lose one sentence
    home = home_of(tmp_path, {"acct.pdf": ["Paid 75.00."]})
    ctx = _ctx(home, _file())
    facts_question.units(ctx, ctx.files[0])
    (note,) = facts_sections.unasked(ctx)
    assert note["code"] == "checker_unasked" and note["dropped"] == {"not_in_a_line": 1}
    assert note["at"][1] - note["at"][0] == 1
    out = check_dry.conserved_line("Letter.docx", facts_sections.conserved(ctx, ctx.files[0]))
    assert out.endswith("dropped 1 (not_in_a_line 1)")
    facts_question.close(ctx)


def test_the_measure_finds_a_sentence_inside_a_cell_of_several(tmp_path: Path) -> None:
    home = home_of(tmp_path, {"acct.pdf": ["Harbor Imaging billed 640.00 on 05/02/2025.", "Paid 75.00."]})
    ctx = _ctx(home, _file())
    units = facts_question.units(ctx, ctx.files[0])
    key = [{"line": 1, "sentence": "The account  shows $640.00 billed on May 2, 2025.", "file": "acct.pdf", "page": 1},
           {"line": 2, "sentence": SHORT, "file": "acct.pdf", "page": 2}]  # fmt: skip
    one, two = check_dry.keyed(ctx, units, key)
    assert one.startswith("key 1 in_section y source_among_leads y")
    assert two.startswith("key 2 in_section y source_among_leads y")
    facts_question.close(ctx)
