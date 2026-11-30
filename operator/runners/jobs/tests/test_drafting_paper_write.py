"""The paper writer and the propounded-set revise ops (design.md slice 3).

Every name, party and fact is invented. One test per layout reason the
filed-set reviser failed on (2026-11-26): each op is run on an invented set in
that layout, written into its own Word file in place, the file re-read, and
the firm's layout found in the result.
"""

from __future__ import annotations

import io
import json
from dataclasses import dataclass
from pathlib import Path

import docx
import paper_testkit as kit
import pytest

from jobs.drafting.paper import blocks, learn, ops, read, revise_rehearse, write
from jobs.drafting.paper.model import Paper
from jobs.drafting.paper.profile import StyleProfile


@dataclass
class Layout:
    n: int = 6
    #: "plain": unnumbered, curly quotes, comma inside; "numbered": "1. " and straight quotes, comma outside.
    defs: str = "plain"
    inline: bool = True
    counts: int = 4
    lists: str = "written"  # "written" | "ranges"
    signature: str = "table"
    #: A request that cites another.
    cite: bool = False
    spelled: bool = False
    label: str = "SPECIAL INTERROGATORY"
    title: str = "PLAINTIFF'S SPECIAL INTERROGATORIES, SET ONE"
    declaration: bool = True
    #: A paragraph of the set's own after its last request (a production set's time and place).
    trailer: bool = False


def _defs(doc, lay: Layout) -> None:
    kit.bold(doc, "DEFINITIONS")
    doc.add_paragraph("The following definitions apply to each interrogatory below.")
    if lay.defs == "plain":
        doc.add_paragraph("“INCIDENT,” means the invented collision involving the vehicle on the invented road.")
        doc.add_paragraph("“VEHICLE” or “VEHICLES,” means any invented car.")
        doc.add_paragraph("“YOU,” means Defendant RIVER CO.")
    else:
        doc.add_paragraph('1. "INCIDENT", means the invented collision involving the witness.')
        doc.add_paragraph('2. "PERSON(S)", means any invented person.')
        doc.add_paragraph('3. "YOU", means Defendant RIVER CO.')


def _items(doc, lay: Layout) -> None:
    for k in range(1, lay.n + 1):
        words = f"State each fact about invented topic {k}."
        if lay.cite and k == lay.n:
            words = f"For each fact stated in response to Special Interrogatory No. {lay.n - 1}, IDENTIFY the source."
        if lay.inline:
            doc.add_paragraph(f"{lay.label} NO. {k}: {words}")
        else:
            kit.bold(doc, f"{lay.label} NO. {k}:")
            doc.add_paragraph(words)
    if lay.trailer:
        doc.add_paragraph("Produce each invented document at the invented office on the invented date.")


def _lst(nums: list[int], lay: Layout) -> str:
    if lay.lists == "ranges" and len(nums) >= 3:
        return f"{nums[0]}-{nums[-1]}"
    return ", ".join(map(str, nums))


def _declaration(doc, lay: Layout) -> None:
    n = lay.n
    kit.bold(doc, "DECLARATION FOR ADDITIONAL DISCOVERY")
    doc.add_paragraph("I, Alex Example, declare: I am an attorney for Plaintiff.")
    said = [
        f"I am propounding to Defendant RIVER CO. the attached set of {n} special interrogatories.",
        f"Code of Civil Procedure section 2030.050: {n}",
        f"This set consists of {n} interrogatories.",
        f"I have a total of {n} interrogatories in this set for these reasons:",
    ]
    if lay.spelled:
        said[0] = (
            f"I am propounding to Defendant RIVER CO. the attached set of {ops.spelled(n)} ({n}) special interrogatories."
        )
    for line in said[: lay.counts]:
        doc.add_paragraph(line)
    doc.add_paragraph(f"(A) The complexity of the invented issues: Nos. {_lst([1, 2, 3], lay)}.")
    doc.add_paragraph("(C) The expedience of this method: No. 2 asks about the invented scene.")
    doc.add_paragraph(f"(E) The need for invented facts: Nos. {_lst(list(range(4, n + 1)), lay)}.")
    doc.add_paragraph(
        "I declare under penalty of perjury that the foregoing is true and correct, executed on an invented date."
    )


def firm_set(path: Path, lay: Layout | None = None) -> Path:
    lay = lay or Layout()
    doc = docx.Document()
    kit.caption(doc, lay.title, "ONE")
    _defs(doc, lay)
    _items(doc, lay)
    kit.closing(doc, kit.SetSpec(signature=lay.signature))
    if lay.declaration:
        _declaration(doc, lay)
    doc.save(str(path))
    return path


def _read(path: Path, profile: StyleProfile | None = None) -> Paper:
    got = read.read(blocks.read_docx(path), profile)
    assert isinstance(got, Paper), got
    return got


def _written(tmp_path: Path, source: Path, paper: Paper, rev: ops.Revised) -> Paper:
    """The revision written into the filed file, proven, and read back."""
    w = write.write(paper, rev.edits, source)
    assert w.problems == []
    out = tmp_path / "out.docx"
    w.save(out)
    back = _read(out)
    assert [b.text for b in back.blocks] == [b.text for b in rev.paper.blocks]
    return back


def _texts(p: Paper, ids: list[str]) -> list[str]:
    by = {b.id: b.text for b in p.blocks}
    return [by[i] for i in ids]


def _def_text(p: Paper, term: str) -> str:
    d = next(d for d in p.definitions if d.term == term)
    return _texts(p, d.ids)[0]


def _decl(p: Paper) -> list[str]:
    assert p.declaration is not None
    return _texts(p, p.declaration.ids)


# ---- the writer -----------------------------------------------------------------------------------------
def test_write_with_no_edits_is_the_filed_xml(tmp_path: Path) -> None:
    src = firm_set(tmp_path / "s.docx")
    w = write.write(_read(src), [], src)
    assert w.problems == []
    filed = docx.Document(str(src))
    again = docx.Document(io.BytesIO(w.blob))
    assert [p._p.xml for p in filed.paragraphs] == [p._p.xml for p in again.paragraphs]


def test_set_text_changes_only_the_characters_that_differ(tmp_path: Path) -> None:
    src = firm_set(tmp_path / "s.docx", Layout(inline=False))
    paper = _read(src)
    head = paper.items[1].ids[0]
    w = write.write(paper, [write.SetText(head, "SPECIAL INTERROGATORY NO. 12:")], src)
    assert w.problems == []
    para = next(p for p in docx.Document(io.BytesIO(w.blob)).paragraphs if p.text.endswith("NO. 12:"))
    assert [(r.text, r.bold) for r in para.runs] == [("SPECIAL INTERROGATORY NO. 12:", True)]


def test_write_refuses_a_table_row_and_a_paper_from_another_file(tmp_path: Path) -> None:
    src = firm_set(tmp_path / "s.docx")
    paper = _read(src)
    row = next(b.id for b in paper.blocks if b.in_table and b.text.startswith("Dated"))
    with pytest.raises(write.WriteRefused, match="table row"):
        write.write(paper, [write.SetText(row, "Dated: another invented date")], src)
    other = firm_set(tmp_path / "o.docx", Layout(n=7))
    with pytest.raises(write.WriteRefused, match="not read from this file"):
        write.write(paper, [], other)


def test_write_refuses_a_block_that_is_not_there(tmp_path: Path) -> None:
    src = firm_set(tmp_path / "s.docx")
    paper = _read(src)
    with pytest.raises(write.WriteRefused, match="no block"):
        write.write(paper, [write.Remove("p999")], src)


# ---- the 2026-11-26 layout reasons, one each ---------------------------------------------------------------
def test_reason_unnumbered_definitions_under_a_bold_title(tmp_path: Path) -> None:
    src = firm_set(tmp_path / "s.docx")
    paper = _read(src)
    rev = ops.define(paper, "ROAD", '"ROAD" means the invented highway.')
    back = _written(tmp_path, src, paper, rev)
    assert [d.term for d in back.definitions] == ["INCIDENT", "ROAD", "VEHICLE", "YOU"]
    assert all(d.number is None for d in back.definitions)
    assert _texts(back, back.definitions_region.ids)[0] == "DEFINITIONS"


def test_reason_term_with_the_comma_inside_curly_quotes(tmp_path: Path) -> None:
    src = firm_set(tmp_path / "s.docx")
    paper = _read(src)
    back = _written(tmp_path, src, paper, ops.define(paper, "ROAD", "means the invented highway."))
    assert _def_text(back, "ROAD") == "“ROAD,” means the invented highway."


def test_reason_declaration_states_the_count_four_times_with_subset_lists(tmp_path: Path) -> None:
    src = firm_set(tmp_path / "s.docx", Layout(n=40))
    paper = _read(src)
    back = _written(
        tmp_path, src, paper, ops.add(paper, ["Describe the invented brakes.", "State the invented speed."])
    )
    assert back.declaration is not None
    assert [c.value for c in back.declaration.count_mentions] == [42, 42, 42, 42]
    lists = {r.reason: r.numbers for r in back.declaration.reason_lists}
    assert lists["A"] == [1, 2, 3] and lists["C"] == [2] and lists["E"] == list(range(4, 43))


def test_reason_signature_table_after_the_last_request(tmp_path: Path) -> None:
    src = firm_set(tmp_path / "s.docx", Layout(n=40))
    paper = _read(src)
    back = _written(tmp_path, src, paper, ops.add(paper, ["Describe the invented brakes."]))
    last = back.items[-1]
    assert last.number == 41 and _texts(back, last.ids) == [
        "SPECIAL INTERROGATORY NO. 41: Describe the invented brakes."
    ]
    first_close = next(b for b in back.blocks if b.id == back.closing.ids[0])
    assert first_close.in_table and first_close.text.startswith("Dated")


def test_reason_no_and_nos_agreement_with_the_verb(tmp_path: Path) -> None:
    src = firm_set(tmp_path / "s.docx", Layout(n=40))
    paper = _read(src)
    grown = _written(tmp_path, src, paper, ops.follow_up(paper, 2, "State the invented witness's name."))
    assert "(C) The expedience of this method: Nos. 2 and 3 ask about the invented scene." in _decl(grown)
    assert grown.items[2].number == 3 and _texts(grown, grown.items[3].ids)[0].startswith(
        "SPECIAL INTERROGATORY NO. 4:"
    )
    cut = ops.cut(paper, [1])
    back = _written(tmp_path, src, paper, cut)
    assert "(A) The complexity of the invented issues: Nos. 1, 2." in _decl(back)
    assert "(C) The expedience of this method: No. 1 asks about the invented scene." in _decl(back)


def test_reason_written_out_and_range_lists(tmp_path: Path) -> None:
    written = firm_set(tmp_path / "w.docx", Layout(n=40))
    paper = _read(written)
    back = _written(tmp_path, written, paper, ops.cut(paper, [5]))
    assert any(t.startswith("(E) The need for invented facts: Nos. 4, 5, 6, 7,") for t in _decl(back))
    ranged = firm_set(tmp_path / "r.docx", Layout(n=40, lists="ranges"))
    paper = _read(ranged)
    back = _written(tmp_path, ranged, paper, ops.cut(paper, [5]))
    assert "(E) The need for invented facts: Nos. 4-39." in _decl(back)
    assert "(A) The complexity of the invented issues: Nos. 1-3." in _decl(back)


def test_reason_x_or_xs_plural(tmp_path: Path) -> None:
    src = firm_set(tmp_path / "s.docx")
    paper = _read(src)
    back = _written(tmp_path, src, paper, ops.define(paper, "WITNESS(ES)", "means any invented person who saw it."))
    assert _def_text(back, "WITNESS") == "“WITNESS” or “WITNESSES,” means any invented person who saw it."
    assert next(d for d in back.definitions if d.term == "WITNESS").plural == "WITNESSES"


def test_reason_capitals_inside_definitions(tmp_path: Path) -> None:
    src = firm_set(tmp_path / "s.docx", Layout(defs="numbered"))
    paper = _read(src)
    back = _written(tmp_path, src, paper, ops.define(paper, "WITNESS", "means any invented person who saw it."))
    assert _def_text(back, "INCIDENT") == '1. "INCIDENT", means the invented collision involving the WITNESS.'
    assert _def_text(back, "WITNESS") == '3. "WITNESS", means any invented person who saw it.'
    assert _def_text(back, "YOU") == '4. "YOU", means Defendant RIVER CO.'
    assert [d.number for d in back.definitions] == [1, 2, 3, 4]


# ---- the profile decides where the neighbour would not ----------------------------------------------------
def _profile(tmp_path: Path, lay: Layout) -> StyleProfile:
    folder = tmp_path / "corpus"
    folder.mkdir(exist_ok=True)
    paths = [firm_set(folder / f"{k}.docx", Layout(**{**lay.__dict__, "n": 40 + k})) for k in range(3)]
    return learn.learn("special_interrogatories", paths)


def test_profile_ranges_turn_a_grown_list_into_a_range(tmp_path: Path) -> None:
    prof = _profile(tmp_path, Layout(lists="ranges"))
    src = firm_set(tmp_path / "s.docx", Layout(n=40, lists="ranges"))
    paper = _read(src, prof)
    rev = ops.follow_up(paper, 2, "State the invented witness's name.", prof)
    back = _written(tmp_path, src, paper, rev)
    assert "(C) The expedience of this method: Nos. 2-3 ask about the invented scene." in _decl(back)
    assert "(A) The complexity of the invented issues: Nos. 1-4." in _decl(back)


def test_profile_plural_form_wins_over_the_default(tmp_path: Path) -> None:
    prof = _profile(tmp_path, Layout(defs="numbered"))
    src = firm_set(tmp_path / "s.docx", Layout(n=40, defs="numbered"))
    paper = _read(src, prof)
    back = _written(tmp_path, src, paper, ops.define(paper, "WITNESS(ES)", "means any invented person.", prof))
    assert _def_text(back, "WITNESS") == '3. "WITNESS(ES)", means any invented person.'


# ---- the other ops and the holds ------------------------------------------------------------------------------
def test_two_block_items_and_a_citation_follow_the_new_numbering(tmp_path: Path) -> None:
    src = firm_set(tmp_path / "s.docx", Layout(n=40, inline=False, cite=True))
    paper = _read(src)
    rev = ops.follow_up(paper, 1, "State the invented time.")
    back = _written(tmp_path, src, paper, rev)
    assert _texts(back, back.items[1].ids) == ["SPECIAL INTERROGATORY NO. 2:", "State the invented time."]
    assert "Special Interrogatory No. 40," in _texts(back, back.items[-1].ids)[1]
    assert any("former No. 2 is now No. 3" in s for s in rev.said)


def test_a_cut_of_a_cited_request_holds(tmp_path: Path) -> None:
    paper = _read(firm_set(tmp_path / "s.docx", Layout(n=40, cite=True)))
    with pytest.raises(ops.Refused, match="cites No. 39"):
        ops.cut(paper, [39])


def test_crossing_35_holds(tmp_path: Path) -> None:
    paper = _read(firm_set(tmp_path / "s.docx", Layout(n=36)))
    with pytest.raises(ops.Refused, match="under 35"):
        ops.cut(paper, [36])


def test_reword_and_spelled_count(tmp_path: Path) -> None:
    src = firm_set(tmp_path / "s.docx", Layout(n=40, spelled=True))
    paper = _read(src)
    rev = ops.run(
        paper, [{"op": "reword", "n": 3, "text": "Describe the invented lights."}, {"op": "cut", "numbers": [40]}]
    )
    back = _written(tmp_path, src, paper, rev)
    assert _texts(back, back.items[2].ids) == ["SPECIAL INTERROGATORY NO. 3: Describe the invented lights."]
    assert any("thirty-nine (39) special interrogatories" in t for t in _decl(back))


RFP = Layout(
    label="REQUEST FOR PRODUCTION",
    title="PLAINTIFF'S REQUESTS FOR PRODUCTION, SET ONE",
    declaration=False,
    inline=False,
    trailer=True,
)


def test_a_new_request_goes_before_the_sets_own_closing_paragraph(tmp_path: Path) -> None:
    src = firm_set(tmp_path / "s.docx", RFP)
    paper = _read(src)
    back = _written(tmp_path, src, paper, ops.add(paper, ["All invented photographs."]))
    assert _texts(back, back.items[-1].ids) == [
        "REQUEST FOR PRODUCTION NO. 7:",
        "All invented photographs.",
        "Produce each invented document at the invented office on the invented date.",
    ]
    with pytest.raises(ops.Refused, match="the set's own"):
        ops.cut(paper, [6])


def test_already_defined_is_left_as_written(tmp_path: Path) -> None:
    paper = _read(firm_set(tmp_path / "s.docx"))
    rev = ops.define(paper, "vehicle", "means a car.")
    assert rev.edits == [] and "already defined" in rev.said[0]


# ---- the rehearse entry --------------------------------------------------------------------------------------
def test_revise_rehearse_prints_a_region_diff_against_the_hand_version(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    src = firm_set(tmp_path / "s.docx", Layout(n=40))
    hand = tmp_path / "hand.docx"
    paper = _read(src)
    write.write(paper, ops.cut(paper, [5]).edits, src).save(hand)
    opsf = tmp_path / "ops.json"
    argv = ["--doc", str(src), "--ops", str(opsf), "--out", str(tmp_path / "o.docx"), "--expect", str(hand)]
    opsf.write_text(json.dumps([{"op": "cut", "numbers": [5]}]))
    assert revise_rehearse.main(argv) == 0
    out = capsys.readouterr().out
    assert "items: same" in out and "declaration: same" in out
    opsf.write_text(json.dumps([{"op": "cut", "numbers": [6]}]))
    assert revise_rehearse.main(argv) == 1
    assert "items: differ" in capsys.readouterr().out
    opsf.write_text(json.dumps([{"op": "cut", "numbers": [1, 2, 3]}]))
    assert revise_rehearse.main(argv) == 2
    assert "HELD: revise_declaration" in capsys.readouterr().out
