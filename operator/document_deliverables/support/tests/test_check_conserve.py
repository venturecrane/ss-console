"""Every sentence a filed Word file prints is asked (facts_tables ``conserve``): body paragraphs, a short sentence,
and every sentence of a table cell, a cell of prose kept as its own lines with its row as context, nothing cut.
Every name, value and page here is invented."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest

from packs.law_ca.tests import revise_support as docs
from document_deliverables.support import check_dry, facts_question, facts_sections, facts_tables
from document_deliverables.support.check_questions import Ctx
from document_deliverables.support.tests.check_support import bill, file_of, home_of, world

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
    from document_deliverables.support.result_check import prepared
    from document_deliverables.support.result_cites import Saved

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
    out = check_dry.conserved_line(1, facts_sections.conserved(ctx, ctx.files[0]))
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


BOXED = "Paid $75.00 to Harbor on May 2, 2025."  # 37 characters, in a text box only


def _boxed_file() -> bytes:
    """A body paragraph anchoring a text box (Word's own copy and its fallback copy), a nested table, and a header."""
    box = f"<w:txbxContent>{docs.para(docs.run(BOXED))}</w:txbxContent>"
    anchor = (f"<w:p><w:r><mc:AlternateContent><mc:Choice Requires=\"wps\"><w:drawing>{box}</w:drawing></mc:Choice>"
              f"<mc:Fallback><w:pict>{box}</w:pict></mc:Fallback></mc:AlternateContent></w:r>"
              f"<w:r><w:t>See the note.</w:t></w:r></w:p>")  # fmt: skip
    inner = docs.table([_cell("Quarry Clinic"), _cell("Seen once on June 3, 2025.")])
    outer = docs.table([_cell("Visits"), docs.cell(docs.para(docs.run("Listed:")), inner)])
    data = docs.docx(docs.para(docs.run("The visits follow.")) + anchor + outer)
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as z, zipfile.ZipFile(out, "w") as w:
        for item in z.infolist():
            w.writestr(item, z.read(item.filename))
        w.writestr("word/header1.xml", f"<w:hdr {docs.NS}>{docs.para(docs.run('Case No. 24-0071.'))}</w:hdr>")
    return out.getvalue()


def test_a_text_box_a_nested_table_and_a_header_are_asked_each_once_in_its_own_part(tmp_path: Path) -> None:
    home = home_of(tmp_path, {"acct.pdf": ["Paid 75.00 on 05/02/2025.", "Paid 75.00."]})
    ctx = _ctx(home, _boxed_file())
    lines = [st for u in facts_question.units(ctx, ctx.files[0]) for st in u.context["lines"]]
    by = {st.text: st.part for st in lines}
    assert by[BOXED] == "textbox" and by["See the note."] == "body"  # the anchor says only its own words
    assert sum(BOXED in st.text for st in lines) == 1  # Word's fallback copy is not asked again
    assert by["Case No. 24-0071."] == "header"
    assert any("Seen once on June 3, 2025." in st.text for st in lines)  # the nested table, in its outer cell
    c = facts_sections.conserved(ctx, ctx.files[0])
    assert c["dropped"] == {} and c["in_units"] == c["sentences"]
    facts_question.close(ctx)


def test_a_revision_s_unchanged_text_is_counted_and_a_file_asked_nothing_is_a_note(tmp_path: Path) -> None:
    home = home_of(tmp_path, {"acct.pdf": ["Paid 75.00."]})
    same = _file()
    ctx = Ctx(home, {"id": "r"}, {}, [file_of(same, base=same)], _ctx(home, same).saved, {}, {})
    assert facts_question.units(ctx, ctx.files[0]) == []
    (note,) = facts_sections.unasked(ctx)
    assert note["not_asked"] == "nothing_read" and note["excluded"]["unchanged_from_base"] == note["at"][1] > 0
    assert check_dry.files_lines(ctx) == ["file#1 not_asked nothing_read"]
    key = [{"line": 7, "sentence": SHORT, "file": "acct.pdf", "page": 1}]
    (line,) = check_dry.keyed(ctx, [], key)
    assert line.endswith("seed none where body file#1 flat_match y excluded unchanged_from_base")
    (gone,) = check_dry.keyed(ctx, [], [{"line": 8, "sentence": "Never printed.", "file": "acct.pdf", "page": 1}])
    assert gone.endswith("where nowhere flat_match n")
    facts_question.close(ctx)


def test_each_key_line_says_why_its_page_was_or_was_not_seeded(tmp_path: Path) -> None:
    pages = ["Cover.", "Harbor Imaging statement. Billed 640.00 on 05/02/2025."]
    home = home_of(tmp_path, {"acct.pdf": pages, "notes.pdf": [f"Routine page {i}." for i in range(6)]})
    data = docs.docx(docs.para(docs.run("Harbor Imaging billed $610.00 on May 2, 2025.")))
    ctx = Ctx(
        home, {"id": "r"}, {}, [file_of(data)], _ctx(home, data).saved, {"bills": [bill("$610.00", "acct.pdf", 1)]}, {}
    )
    units = facts_question.units(ctx, ctx.files[0])
    (line,) = check_dry.keyed(ctx, units, [{"line": 1, "sentence": "Harbor Imaging billed $610.00 on May 2, 2025.",
                                            "file": "acct.pdf", "page": 2}])  # fmt: skip
    assert "source_in_seeded y" in line and line.endswith("seed seeded")  # its lead in the same file hid nothing
    facts_question.close(ctx)


CARRIED = "Harbor Imaging billed $640.00 on May 2, 2025."  # the example's fact, carried into this matter's letter


def test_the_firm_s_own_text_is_left_out_only_when_it_states_no_fact(tmp_path: Path) -> None:
    from document_deliverables.support import facts_parts

    signer = "Very truly yours, Dana Wexley."
    data = docs.docx("".join(docs.para(docs.run(t)) for t in ["Plaintiff responds as follows.", CARRIED, signer,
                                                            "A new sentence of this matter."]))  # fmt: skip
    example = "\n".join(["Plaintiff responds as follows.", CARRIED, *["Routine form words."] * 20, signer])
    other = "\n".join(["Another firm form.", *["Other routine words."] * 20, signer])  # the firm's second example
    every = facts_parts.paragraphs(data)
    lines = facts_tables.statements("L.docx", data, every, [example, other], {}, every)
    texts = [st.text for st in lines]
    assert CARRIED in texts and "A new sentence of this matter." in texts  # asked although the example holds it
    assert "Plaintiff responds as follows." not in texts and not any("Wexley" in t for t in texts)  # no fact: out
    c = facts_tables.conserve(every, every, [example, other], lines)
    assert c["excluded"] == {"firm_text": 2} and c["asked_despite_match"] == 1 and c["dropped"] == {}
    assert check_dry.conserved_line(1, c).endswith("(firm_text 2 asked_despite_match 1)")
    own = facts_tables.own_names([example, other])
    assert facts_tables.states_fact("Seen by Corwin Abernathy.", own)  # a name the firm's blocks do not print
    assert not facts_tables.states_fact("Signed, Dana Wexley.", own)  # the signer's own name


def test_a_name_is_the_firm_s_own_only_when_every_example_prints_it_in_its_blocks() -> None:
    from document_deliverables.support import facts_parts

    carried = "Re: Our client Peter Quillfeather and his claim against Ravager Freight."
    head = ["Smallwood Law", "100 Main Street", "Phoenix"]
    one = "\n".join(
        [*head, carried, *[f"Routine form words {i}." for i in range(40)], "Very truly yours,", "Dana Wexley"]
    )
    two = "\n".join([*head, "Re: Our client Avery Lindqvist.", *[f"Form {i}." for i in range(40)], "Dana Wexley"])
    data = docs.docx("".join(docs.para(docs.run(t)) for t in [carried, "Smallwood Law", "A new sentence."]))
    every = facts_parts.paragraphs(data)
    for firm in ([one], [one, two]):  # one example: no name exempt; two: the carried client is in only one
        lines = facts_tables.statements("L.docx", data, every, firm, {}, every)
        assert carried in [st.text for st in lines]
        c = facts_tables.conserve(every, every, firm, lines)
        assert c["dropped"] == {} and c["asked_despite_match"] >= 1
    own = facts_tables.own_names([one, two])  # a list of the firm's texts alone: the filed file is never a source
    assert "wexley" in own and not {"quillfeather", "ravager", "lindqvist"} & own
    assert facts_tables.own_names([one]) == frozenset()  # a single example exempts nothing by its position


def test_a_row_s_leads_include_the_page_its_own_claim_cites_however_few_values_it_shares(tmp_path: Path) -> None:
    from document_deliverables.support.tests.check_support import claim

    pages = ["Cover.", "Harbor Imaging billed 640.00 on 05/02/2025.", "Harbor Imaging billed 640.00 on 05/02/2025.",
             "Routine.", "Harbor Imaging visit of 05/02/2025."]  # fmt: skip
    home = home_of(tmp_path, {"acct.pdf": pages})
    full = "Harbor Imaging billed $640.00 on May 2, 2025."
    good = {"claims": [claim(full, "acct.pdf", 2), claim(full, "acct.pdf", 3),
                       claim("Harbor Imaging was seen on May 2, 2025.", "acct.pdf", 5)]}  # fmt: skip
    table = docs.table([_cell("Provider"), _cell("Date"), _cell("Billed")],
                       [_cell("Harbor Imaging"), _cell("05/02/2025"), _cell("$640.00")])  # fmt: skip
    data = docs.docx(table)
    ctx = Ctx(home, {"id": "r"}, {}, [file_of(data)], _ctx(home, data).saved, good, {})
    (row,) = [st for st in facts_sections.statements(ctx, ctx.files[0]) if st.part == "table 1 row 2"]
    got = facts_sections.own_leads(ctx, row)
    assert ("acct.pdf", 5) in got and {("acct.pdf", 2), ("acct.pdf", 3)} <= set(got)  # the writer's stated sources
    facts_question.close(ctx)


def test_a_row_keeps_its_most_shared_page_beside_its_own_and_every_call_holds_its_lines_leads(tmp_path: Path,
                                                                                            monkeypatch: pytest.MonkeyPatch) -> None:  # fmt: skip
    from document_deliverables.support.tests.check_support import claim

    pages = ["Cover.", "Billed 640.00.", "Harbor Imaging visit of 05/02/2025.", "Routine."]  # page 2: no other value
    home = home_of(tmp_path, {"acct.pdf": pages})
    good = {"bills": [bill("$640.00", "acct.pdf", 2)], "claims": [claim("Seen on May 2, 2025.", "acct.pdf", 3)]}
    rows = [[_cell("Provider"), _cell("Date"), _cell("Billed"), _cell("Notes")]]
    rows += [[_cell(f"Harbor Imaging {i}"), _cell("05/02/2025"), _cell("$640.00"), _cell(LONG)] for i in range(40)]
    data = docs.docx(docs.table(*rows))
    ctx = Ctx(home, {"id": "r"}, {}, [file_of(data)], _ctx(home, data).saved, good, {})
    (row, *_r) = [st for st in facts_sections.statements(ctx, ctx.files[0]) if st.part == "table 1 row 2"]
    got = facts_sections.own_leads(ctx, row)
    assert ("acct.pdf", 3) in got and ("acct.pdf", 2) in got  # its own claim's page, and the bill's beside it
    monkeypatch.setattr(facts_question, "SECTION_CHARS", 900)  # cut small: many sections, every line keeps its leads
    units = facts_question.units(ctx, ctx.files[0])
    assert len({u.context["section"] for u in units}) > 3
    assert facts_sections.missing_own(ctx, units) == 0
    broken = [type(u)(u.key, u.text, u.material[1:], u.context) for u in units]  # a call short of a lead is counted
    assert facts_sections.missing_own(ctx, broken) > 0
    facts_question.close(ctx)
