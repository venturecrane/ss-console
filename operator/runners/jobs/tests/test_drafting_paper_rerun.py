"""The paper reader on what the second $0 read of real filed papers surfaced
(2026-11-30), each on an invented fixture."""

from __future__ import annotations

from pathlib import Path

import paper_testkit as kit
from docx import Document

from jobs.drafting.paper import blocks, read
from jobs.drafting.paper.model import Paper, Unread


def _read(path: Path) -> Paper | Unread:
    return read.read(blocks.read_docx(path))


def _append(path: Path, lines: list[str]) -> Path:
    doc = Document(str(path))
    for line in lines:
        doc.add_paragraph(line)
    doc.save(str(path))
    return path


_NOTES_LINE = "Notes for the Attorney - not part of the set, remove this page before service and keep it in the file"
_NOTE = "Confirm the invented repair date with the client and consider 3 more requests about the invented records."


def test_notes_title_with_a_sentence_in_the_same_paragraph(tmp_path: Path) -> None:
    for decl in (False, True):
        path = kit.set_docx(tmp_path / f"n{decl}.docx", kit.SetSpec(declaration=decl))
        got = _read(_append(path, [_NOTES_LINE, _NOTE]))
        assert isinstance(got, Paper), got
        assert len(got.notes.ids) == 2 and len(got.items) == 40
        if decl:
            assert got.declaration is not None
            assert [c.value for c in got.declaration.count_mentions] == [40, 40, 40]


def test_unknown_trailing_prose_after_the_signature_stays_unread(tmp_path: Path) -> None:
    path = kit.set_docx(tmp_path / "s.docx", kit.SetSpec(declaration=False))
    got = _read(_append(path, ["Remember this page " + "of invented prose that is long and names no region " * 2]))
    assert isinstance(got, Unread) and "belongs to no region" in got.why


def test_another_partys_propounded_count_is_prior(tmp_path: Path) -> None:
    doc = Document()
    kit.caption(doc, "PLAINTIFF'S SPECIAL INTERROGATORIES, SET TWO", "TWO")
    for k in range(1, 41):
        doc.add_paragraph(f"SPECIAL INTERROGATORY NO. {k}: State invented fact {k}.")
    doc.add_paragraph("Dated: a day")
    kit.bold(doc, "DECLARATION FOR ADDITIONAL DISCOVERY")
    doc.add_paragraph("I am propounding to Defendant the attached set of 40 special interrogatories.")
    doc.add_paragraph(
        "(A) The complexity of the issues: Defendant propounded forty-nine (49) special interrogatories on "
        "Plaintiff. These 40 special interrogatories ask the same questions back."
    )
    doc.save(str(tmp_path / "d.docx"))
    got = _read(tmp_path / "d.docx")
    assert isinstance(got, Paper), got
    assert got.declaration is not None
    assert [c.value for c in got.declaration.count_mentions] == [40, 40]
    assert [c.value for c in got.declaration.prior_counts] == [49]


def test_no_type_named_anywhere_is_unread(tmp_path: Path) -> None:
    doc = Document()
    kit.caption(doc, "PLAINTIFF'S DISCOVERY TO DEFENDANT, SET ONE", "ONE")
    for k in (1, 2, 3):
        doc.add_paragraph(f"REQUEST NO. {k}: Each invented record of kind {k}.")
    doc.add_paragraph("Dated: a day")
    doc.save(str(tmp_path / "u.docx"))
    got = _read(tmp_path / "u.docx")
    assert isinstance(got, Unread) and got.region == "type" and got.why.startswith("type_unknown")
