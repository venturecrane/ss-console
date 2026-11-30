"""The first-draft set writer and its rebuild proof, fixed for what run 2 on
real filed papers held or got wrong (2026-11-30): party names outside the
caption, the prior-sets sentence, a frame of another type, a definitions
region with no term read, a request's later paragraphs, and the comma
placement a set's plurals outvoted.

Every name, party and fact is invented.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import docx
import pytest
from test_drafting_paper_draft import (
    RFA,
    RFP,
    SROG,
    Filing,
    _bio,
    _corpus,
    _frame,
    _profile,
    _read,
    _style,
    _values,
    filed,
)

from jobs.drafting.paper import draft, ops, rebuild
from jobs.drafting.paper.model import Paper
from jobs.drafting.paper.style import style_of


def _words(blob: bytes) -> str:
    doc = docx.Document(_bio(blob))
    cells = [p.text for t in doc.tables for row in t.rows for c in row.cells for p in c.paragraphs]
    return "\n".join([*(p.text for p in doc.paragraphs), *cells])


# ---- 4: the frame's parties, wherever they stand ----------------------------------------------------------
def test_the_frames_party_is_replaced_wherever_it_stands(tmp_path: Path) -> None:
    frame, prof = _frame(tmp_path, Filing(declaration=False))
    doc = docx.Document(str(frame))
    intro = next(p for p in doc.paragraphs if p.text.startswith("The following definitions"))
    intro.runs[0].text = "The following definitions apply to each request to DEFENDANT RIVER2 CO. below."
    case = doc.tables[0].rows[0].cells[1].paragraphs[0]
    case.runs[0].text = "Case No. 02CV00002RIVER2 CO."
    doc.add_paragraph("PROOF OF SERVICE")
    doc.add_paragraph("I served the foregoing on Defendant River2 Co. and on RIVER2 CO. by invented mail.")
    doc.save(str(frame))
    got = draft.new_set(SROG, frame, prof, _values(30), _style(frame))
    words = _words(got.written.blob)
    assert "RIVER2" not in words.upper()
    assert "apply to each request to DEFENDANT HILL INVENTED LLC below." in words
    assert "Case No. 02CV00002HILL INVENTED LLC" in words
    assert "on Defendant HILL INVENTED LLC and on HILL INVENTED LLC by invented mail." in words


def test_a_value_party_holding_the_frames_name_is_left_whole(tmp_path: Path) -> None:
    frame, prof = _frame(tmp_path, Filing(declaration=False))
    values = _values(30, parties={"propounding": "Plaintiff LEE INVENTED", "responding": "Defendant RIVER2 CO. TWO"})
    words = _words(draft.new_set(SROG, frame, prof, values, _style(frame)).written.blob)
    assert "RESPONDING PARTY: Defendant RIVER2 CO. TWO" in words and "TWO TWO" not in words


def test_a_frame_party_whose_role_the_values_do_not_give_holds(tmp_path: Path) -> None:
    frame, prof = _frame(tmp_path, Filing(declaration=False))
    values = _values(30, parties={"propounding": "Plaintiff LEE INVENTED"})
    with pytest.raises(ops.Refused, match="draft_values: the frame names the responding party"):
        draft.new_set(SROG, frame, prof, values, _style(frame))


# ---- 5: the prior-sets sentence follows the values ----------------------------------------------------------
def _prior(p: Paper) -> list[int]:
    assert p.declaration is not None
    return [c.value for c in p.declaration.prior_counts]


def test_the_frames_prior_sets_sentence_goes_when_the_values_have_none(tmp_path: Path) -> None:
    frame, prof = _frame(tmp_path, Filing(prior=12))
    got = draft.new_set(SROG, frame, prof, _values(40), _style(frame)).paper
    assert _prior(got) == []
    assert "previously propounded" not in " ".join(b.text for b in got.blocks)


def test_the_values_prior_sets_sentence_is_written_in_a_frame_without_one(tmp_path: Path) -> None:
    frame, prof = _frame(tmp_path, Filing())
    text = (
        "I have previously propounded a total of 20 special interrogatories to this party, of which 20 were not form."
    )
    values = _values(40)
    values["declaration"].update(prior=[20, 20], prior_propounded=20, prior_text=text)
    got = draft.new_set(SROG, frame, prof, values, _style(frame)).paper
    assert _prior(got) == [20, 20]
    values["declaration"].pop("prior_text")
    with pytest.raises(ops.Refused, match="draft_values: the values give prior sets and no sentence"):
        draft.new_set(SROG, frame, prof, values, _style(frame))


def test_a_prior_sets_filing_rebuilds_in_a_frame_without_them(tmp_path: Path) -> None:
    folder = tmp_path / "corpus"
    paths = _corpus(folder, Filing(), sizes=(38, 40))
    filed(paths[1], Filing(n=40, seed=2, set_no="TWO", prior=12))
    lines, code = rebuild.run(folder, SROG, _profile(paths, SROG))
    assert code == 0, "\n".join(lines)


# ---- 6: the frame is a propounded set of the type ----------------------------------------------------------
def test_a_frame_of_another_type_is_never_chosen(tmp_path: Path) -> None:
    folder = tmp_path / "corpus"
    folder.mkdir()
    paths = [
        filed(folder / "a.docx", Filing(seed=1)),
        filed(folder / "b.docx", Filing(type=RFA, seed=2)),
        filed(folder / "c.docx", Filing(seed=3, set_no="TWO")),
    ]
    papers: dict[str, Paper | ops.Unread] = {p.name: _read(p) for p in paths}
    names = [p.name for p in paths]
    templates: dict[str, str | None] = dict.fromkeys(names, "t1")
    assert rebuild._frame_for(0, names, templates, papers, (True, True), SROG) == "c.docx"
    assert rebuild._frame_for(0, names, templates, papers, (True, True), RFP) is None


# ---- 7: a definitions region with no term read holds -------------------------------------------------------
def test_a_definitions_region_with_no_term_read_holds(tmp_path: Path) -> None:
    folder = tmp_path / "corpus"
    paths = _corpus(folder, Filing())
    doc = docx.Document(str(paths[0]))
    for p in doc.paragraphs:
        if p.text.startswith("“"):
            p.runs[0].text = "The term " + p.text.replace("“", "").replace("”", "")
    doc.save(str(paths[0]))
    assert not _read(paths[0]).definitions
    lines, code = rebuild.run(folder, SROG, _profile(paths, SROG))
    held = [ln for ln in lines if ln.startswith("filing0.docx")]
    assert code == 2 and "HELD rebuild_definitions: the definitions region holds" in held[0], "\n".join(lines)


# ---- 8: a request's later paragraphs are recorded and written ----------------------------------------------
def test_the_last_requests_later_paragraph_is_recorded_and_written(tmp_path: Path) -> None:
    folder = tmp_path / "corpus"
    f = Filing(type=RFP, declaration=False, inline=False, trailer=True)
    paths = _corpus(folder, f)
    doc = docx.Document(str(paths[0]))
    last = next(p for p in doc.paragraphs if p.text.startswith("Produce each invented document"))
    last.runs[0].text = "The DOCUMENTS shall be produced at invented office 1 on invented date 1."
    doc.save(str(paths[0]))
    values = rebuild.recorded(_read(paths[0]))
    assert values["items"][-1].endswith("\nThe DOCUMENTS shall be produced at invented office 1 on invented date 1.")
    lines, code = rebuild.run(folder, RFP, _profile(paths, RFP))
    assert code == 0, "\n".join(lines)


# ---- 9: the comma a term opening takes is the majority of the set's one-term definitions --------------------
def test_the_comma_placement_is_the_majority_of_the_one_term_definitions(tmp_path: Path) -> None:
    path = filed(tmp_path / "s.docx", replace(Filing(), plural=False))
    doc = docx.Document(str(path))
    you = next(p for p in doc.paragraphs if p.text.startswith("“YOU"))
    for term in ("PERSON(S)", "WITNESS(ES)", "DOCUMENT(S)"):
        new = you.insert_paragraph_before(f"“{term}”, means any invented {term.split('(')[0].lower()}.")
        new.style = you.style
    doc.save(str(path))
    paper = _read(path)
    assert sorted(d.punct for d in paper.definitions) == ["inside", "inside", "outside", "outside", "outside"]
    assert style_of(paper).punct == "inside"
