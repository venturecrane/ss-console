"""The paper writer's table cells: a caption cell of several paragraphs, and a
row with an empty cell (2026-11-30, run 2 on real papers held almost every
draft at its caption).

Every name and number is invented.
"""

from __future__ import annotations

import io
from pathlib import Path

import docx
import pytest
from docx.enum.text import WD_ALIGN_PARAGRAPH

from jobs.drafting.paper import blocks, write

_PARTY = ["PAT SAMPLE,", "Plaintiff,", "v.", "RIVER CO.,", "Defendant."]


def _caption(path: Path, empty: bool = False) -> Path:
    """A caption table: the party cell (one paragraph a line, "v." centred),
    an empty middle cell when asked, and the case number cell."""
    doc = docx.Document()
    doc.add_paragraph("INVENTED LAW OFFICE")
    t = doc.add_table(rows=1, cols=3 if empty else 2)
    cell = t.rows[0].cells[0]
    cell.paragraphs[0].text = _PARTY[0]
    for line in _PARTY[1:]:
        p = cell.add_paragraph(line)
        if line == "v.":
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    t.rows[0].cells[-1].paragraphs[0].text = "Case No. 00CV000000"
    doc.add_paragraph("SPECIAL INTERROGATORIES, SET ONE")
    for n in (1, 2):
        doc.add_paragraph(f"SPECIAL INTERROGATORY NO. {n}:")
        doc.add_paragraph(f"Describe invented subject {n}.")
    doc.save(str(path))
    return path


def _row(path: Path | bytes) -> tuple[str, list[list[str]], list[str]]:
    """The caption row's id and text as read, each cell's paragraphs, and
    each party paragraph's alignment."""
    doc = docx.Document(io.BytesIO(path) if isinstance(path, bytes) else str(path))
    row = next(b for b in blocks.from_document(doc) if b.in_table)
    cells = doc.tables[0].rows[0].cells
    paras = [[p.text for p in c.paragraphs if p.text] for c in cells]
    aligns = [str(p.alignment) for p in cells[0].paragraphs]
    return row.text, paras, aligns


def _write(path: Path, text: str) -> bytes:
    paper = _paper(path)
    row = next(b for b in paper.blocks if b.in_table)
    out = write.write(paper, [write.SetText(row.id, text)], path)
    assert out.problems == []
    return out.blob


def _paper(path: Path):
    from jobs.drafting.paper import read
    from jobs.drafting.paper.model import Paper

    got = read.read(blocks.read_docx(path), None)
    assert isinstance(got, Paper), got
    return got


def test_a_cell_of_several_paragraphs_reads_as_its_lines_joined_by_a_space(tmp_path: Path) -> None:
    text, _, _ = _row(_caption(tmp_path / "c.docx"))
    assert text == "PAT SAMPLE, Plaintiff, v. RIVER CO., Defendant. | Case No. 00CV000000"


def test_an_unchanged_cell_of_several_paragraphs_is_never_touched(tmp_path: Path) -> None:
    src = _caption(tmp_path / "c.docx")
    blob = _write(src, "PAT SAMPLE, Plaintiff, v. RIVER CO., Defendant. | Case No. 11CV111111")
    filed = docx.Document(str(src)).tables[0].rows[0].cells[0]._tc.xml
    assert docx.Document(io.BytesIO(blob)).tables[0].rows[0].cells[0]._tc.xml == filed
    assert _row(blob)[1][1] == ["Case No. 11CV111111"]


def test_a_changed_cell_is_set_paragraph_by_paragraph(tmp_path: Path) -> None:
    src = _caption(tmp_path / "c.docx")
    lines = ["LEE INVENTED,", "Plaintiff,", "v.", "HILL INVENTED LLC,", "Defendant."]
    blob = _write(src, "\n".join(lines) + " | Case No. 00CV000000")
    text, paras, aligns = _row(blob)
    assert paras[0] == lines and aligns[2] == "CENTER (1)"
    assert text == "LEE INVENTED, Plaintiff, v. HILL INVENTED LLC, Defendant. | Case No. 00CV000000"
    # one line for the cell: its words shared among the cell's own paragraphs
    blob = _write(src, " ".join(lines) + " | Case No. 00CV000000")
    assert _row(blob)[1][0] == lines


def test_a_cell_gains_and_loses_paragraphs_like_its_neighbours(tmp_path: Path) -> None:
    src = _caption(tmp_path / "c.docx")
    more = ["LEE INVENTED,", "an invented person,", "Plaintiff,", "v.", "HILL INVENTED LLC,", "Defendant."]
    _, paras, aligns = _row(_write(src, "\n".join(more) + " | Case No. 00CV000000"))
    assert paras[0] == more and aligns.index("CENTER (1)") == 3
    fewer = ["LEE INVENTED, Plaintiff,", "v.", "HILL INVENTED LLC, Defendant."]
    _, paras, aligns = _row(_write(src, "\n".join(fewer) + " | Case No. 00CV000000"))
    assert paras[0] == fewer and aligns[1] == "CENTER (1)"


def test_an_empty_cell_counts_and_can_be_written(tmp_path: Path) -> None:
    src = _caption(tmp_path / "c.docx", empty=True)
    party = "\n".join(_PARTY)
    # the row as read: only the cells that hold words
    assert _row(_write(src, f"{party} | Case No. 22CV222222"))[1] == [_PARTY, [], ["Case No. 22CV222222"]]
    # every cell, the empty one included, and the empty one written
    got = _row(_write(src, f"{party} | Dept. 9 | Case No. 22CV222222"))
    assert got[1] == [_PARTY, ["Dept. 9"], ["Case No. 22CV222222"]]
    assert got[0] == "PAT SAMPLE, Plaintiff, v. RIVER CO., Defendant. | Dept. 9 | Case No. 22CV222222"
    assert _row(_write(src, f"{party} |  | Case No. 33CV333333"))[1][2] == ["Case No. 33CV333333"]
    paper = _paper(src)
    row = next(b for b in paper.blocks if b.in_table)
    with pytest.raises(write.WriteRefused, match="gives 4 cells for its 3"):
        write.write(paper, [write.SetText(row.id, f"{party} | a | b | c")], src)
