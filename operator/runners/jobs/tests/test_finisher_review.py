"""The finisher after its two reviews (2026-11-30): the gate's checks (asks,
deletes, facts by value, insert formatting, word-bounded rows) and the
filing's are test_finisher_flight.py.

Each test names the mutation that makes it fail. Every name, date, figure and
sentence is invented; no test makes a network or model call.
"""

from __future__ import annotations

import io

from typing import Any

import docx
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt

from jobs.drafting.finisher import accept as gate


def _blob(d: Any) -> bytes:
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _doc(paras: list[str]) -> bytes:
    d = docx.Document()
    for t in paras:
        d.add_paragraph(t)
    return _blob(d)


# The gate checks of the first two reviews (asks by sentence, deletes by keyword, values only
# from the email) were replaced on 2026-11-30 (v4): see test_finisher_gate.py.


SUPPLEMENT = [{"i": 1, "quote": "Please add a supplement sentence."}]


# ---- C7: the insert's formatting, and rows on word boundaries --------------------------------
def test_an_insert_copies_only_style_spacing_indent_and_alignment() -> None:
    """MUTATION: deep-copy the template's pPr and attributes and every assertion here fails."""
    d = docx.Document()
    p = d.add_paragraph(style="List Number")
    r = p.add_run("The responding party states that the visit was routine.")
    r.bold, r.underline, r.font.size = True, True, Pt(13)
    ppr = p._p.get_or_add_pPr()
    for tag in ("w:keepNext", "w:pageBreakBefore"):
        ppr.append(OxmlElement(tag))
    p.paragraph_format.space_after = Pt(6)
    p._p.set("{http://schemas.microsoft.com/office/word/2010/wordml}paraId", "1A2B3C4D")
    row = {"ask": 1, "op": "insert", "after": "block:1", "new": "The responding party will supplement."}
    got = gate.accept(_blob(d), "Please add a supplement sentence.", [row], {}, asks=SUPPLEMENT)
    assert isinstance(got, gate.Accepted), got
    new = docx.Document(io.BytesIO(got.docx_bytes)).paragraphs[1]
    kept = [c.tag for c in new._p.pPr]
    assert qn("w:pStyle") in kept and qn("w:spacing") in kept
    assert not {qn("w:keepNext"), qn("w:pageBreakBefore"), qn("w:numPr")} & set(kept)
    assert not [k for k in new._p.attrib if "paraId" in k]
    run = new.runs[0]
    assert not run.bold and not run.underline and run.font.size == Pt(13)


def test_an_insert_after_a_heading_copies_the_body_paragraph_before_it() -> None:
    """MUTATION: template = ``after`` when it is a paragraph, and the heading's style is copied."""
    d = docx.Document()
    d.add_paragraph("The responding party states that the visit was routine.")
    d.add_paragraph("FURTHER RESPONSES", style="Heading 1")
    row = {"ask": 1, "op": "insert", "after": "block:2", "new": "The responding party will supplement."}
    got = gate.accept(_blob(d), "Please add a supplement sentence.", [row], {}, asks=SUPPLEMENT)
    assert isinstance(got, gate.Accepted), got
    assert docx.Document(io.BytesIO(got.docx_bytes)).paragraphs[2].style.name == "Normal"


def test_old_matches_on_word_boundaries_and_overlaps_count() -> None:
    """MUTATION: plain ``re.finditer`` in ``edits.occurrences``: "routine" is
    then also inside "routines" (not unique), and "the the" counts once."""
    blob = _doc(["The visit was routine.", "Other visits were routines.", "It was the the the end."])
    got = gate.prove_rows(blob, [{"region": "block:1", "old": "routine", "new": "brief"}])
    assert isinstance(got, gate.Accepted), got
    got = gate.prove_rows(blob, [{"region": "block:3", "old": "the the", "new": "the"}])
    assert isinstance(got, gate.Refused) and got.codes == ["old_not_unique"], got


# The filing (a flight, its recovery, the crash matrix): test_finisher_flight.py.
