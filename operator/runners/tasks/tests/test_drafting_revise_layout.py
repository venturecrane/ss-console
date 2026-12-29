"""Revise mode keeps the FILED brief's layout (drafting/revise/layout.py).

The $0 rehearsal on a real request (2026-11-04) found a revision could read a
firm-styled brief as having no headings, prove a flattened base, drop the
pleading paper and the chart look the attorney accepted, re-insert a marker
into a section he had filled, and leave notes describing a brief that did
not file. Each test here fails on the code before this module.

Every name, number and sentence is invented (Example / Exampletown), and no
test makes a model call: the doorways are scripted.
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import docx
import pytest
from docx.oxml.ns import qn
from tasks.drafting import pleading, render
from tasks.drafting.revise import prior
from test_drafting_revise import BRIEF

CLS = "mediation_brief"
CHART_LOOK = {"table_header_fill": "D9E2F3", "table_border_pt": 1}


@pytest.fixture
def fmt(tmp_path: Path) -> dict[str, Any]:
    from drafting_testkit import make_inputs
    from tasks.drafting import firm as firm_mod

    return firm_mod.load(str(make_inputs(tmp_path / "inputs"))).data["format"]


def _render(md: str, out: Path, fmt: dict[str, Any], paper: str = "plain", **lay: Any) -> Path:
    f = copy.deepcopy(fmt)
    f.setdefault("layout", {}).setdefault(CLS, {}).update(lay)
    path = render.render(md, CLS, out, f)[0]
    if paper == "pleading":
        pleading.apply_for(path, f, CLS)
    return path


def _plain_render(fmt: dict[str, Any]):
    return lambda md, out: _render(md, out, fmt)


def firm_styled(path: Path) -> Path:
    """The filed brief as the firm's own styles carry it: "Brief Heading" /
    "Brief Body", the headings' bold in the style, not in the runs."""
    d = docx.Document(str(path))
    users: dict[str, list[Any]] = {}
    for p in d.paragraphs:
        users.setdefault(p.style.name, []).append(p)
    for old, new in (("Document Heading 1", "Brief Heading"), ("Document Body", "Brief Body")):
        st = d.styles[old]
        st.name, st.style_id = new, new.replace(" ", "")
        if new == "Brief Heading":
            st.font.bold = True
        for p in users.get(old, []):
            p.style = st
            if new == "Brief Heading":
                for r in p.runs:
                    r.bold = None
    d.save(str(path))
    return path


NAVY = "1F3864"


def accepted_chart(path: Path) -> Path:
    """The damages chart as the attorney accepted it: a navy header in white
    text, columns 2:1:1 (not equal), cell margins, the amount columns
    right-aligned, and no keep-with-next on its rows."""
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import parse_xml
    from docx.shared import RGBColor
    from tasks.drafting.revise import charts

    d = docx.Document(str(path))
    t = d.tables[1]
    widths = [4320, 2160, 2160]
    grid = t._tbl.find(qn("w:tblGrid"))
    for col, w in zip(grid, widths):
        col.set(qn("w:w"), str(w))
    ns = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    charts.put(
        t._tbl.tblPr,
        "tblCellMar",
        parse_xml(
            f'<w:tblCellMar {ns}><w:left w:w="144" w:type="dxa"/><w:right w:w="144" w:type="dxa"/></w:tblCellMar>'
        ),
        charts.TBLPR,
    )
    for r_i, row in enumerate(t.rows):
        for c_i, c in enumerate(row.cells):
            pr = c._tc.get_or_add_tcPr()
            charts.put(pr, "tcW", parse_xml(f'<w:tcW {ns} w:w="{widths[c_i]}" w:type="dxa"/>'), charts.TCPR)
            if r_i == 0:
                charts.put(
                    pr, "shd", parse_xml(f'<w:shd {ns} w:val="clear" w:color="auto" w:fill="{NAVY}"/>'), charts.TCPR
                )
            for p in c.paragraphs:
                p.paragraph_format.keep_with_next = False
                if c_i > 0:
                    p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
                for r in p.runs:
                    if r_i == 0:
                        r.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
    d.save(str(path))
    return path


# ---- D1 + D4: a firm-styled filed brief reads back with its headings ------------------------


def test_a_headings_bold_from_its_style_is_bold(tmp_path, fmt) -> None:
    """FALSIFIER (D4): emphasis read off the runs alone calls a style-bold
    heading plain, so the firm's brief never proves."""
    filed = firm_styled(_render(BRIEF, tmp_path / "filed.docx", fmt))
    seen = dict(prior.printed(filed))
    assert seen["I. INTRODUCTION"] == (("I. INTRODUCTION", True, False),)
    rec = prior.resolve(filed, [], _plain_render(fmt), tmp_path)
    assert rec["source"] == "filed"


# ---- D2: the base proof compares the layout, and fails closed --------------------------------
def test_a_flattened_base_does_not_prove(tmp_path, fmt) -> None:
    """FALSIFIER (D2): words and emphasis alone prove a base with every
    heading flattened to a body line."""
    filed = firm_styled(_render(BRIEF, tmp_path / "filed.docx", fmt))
    flat = "\n".join(ln[2:] if ln.startswith("# ") else ln for ln in BRIEF.splitlines()) + "\n"
    diffs = prior.prove(flat, filed, _plain_render(fmt), tmp_path)
    assert any(d.startswith("headings") for d in diffs), diffs


def test_a_base_that_drops_the_pleading_paper_does_not_prove(tmp_path, fmt) -> None:
    filed = _render(BRIEF, tmp_path / "filed.docx", fmt, "pleading")
    diffs = prior.prove(BRIEF, filed, _plain_render(fmt), tmp_path)
    assert any(d.startswith("paper") for d in diffs), diffs


def test_a_base_that_drops_the_chart_look_does_not_prove(tmp_path, fmt) -> None:
    filed = _render(BRIEF, tmp_path / "filed.docx", fmt, **CHART_LOOK)
    diffs = prior.prove(BRIEF, filed, _plain_render(fmt), tmp_path)
    assert any(d.startswith("tables") for d in diffs), diffs


# ---- D3: every first-page key is a checklist key, and checked for real -----------------------
FRONT = (
    "Alpha Example, Esq.\nExample & Example, LLP\n\nAttorneys for Plaintiff\nGAMMA EXAMPLE\n\n"
    "**SUPERIOR COURT OF THE STATE OF CALIFORNIA**\n**COUNTY OF EXAMPLETOWN**\n\n"
    "| GAMMA EXAMPLE, Plaintiff, v. DELTA EXAMPLE, Defendant. | Case No. CV-0001 |\n| --- | --- |\n"
    "| | Mediation Date: 11/17/26 |\n\n"
)
SIGNATURE = (
    "\n\nDated: __________\n\n**ASHTON EXAMPLE, LLP**\n\nBy: ______________________________\n"
    "Alpha Example, Esq.\nAttorneys for Plaintiff\nGAMMA EXAMPLE\n"
)
FULL = FRONT + BRIEF.split("\n\n", 2)[2] + SIGNATURE
V7_KEYS = {
    "front_court_gap_lines": 2,
    "caption_rule_below": "left",
    "signature_date_beside": True,
    "signature_single_spaced": True,
    "signature_gap_lines": 2,
}


# ---- the second rehearsal: N1..N6 ---------------------------------------------------------------


def test_n2_the_revise_stops_are_known_reason_codes() -> None:
    """FALSIFIER (N2): an unlisted code records as "unexpected"."""
    from tasks.drafting.outcome import REASON

    assert REASON.match("revise_layout_lost: x") and REASON.match("revise_unchanged: x")


def test_n3_a_chart_that_loses_its_widths_colour_or_alignment_does_not_prove(tmp_path, fmt) -> None:
    """FALSIFIER (N3): a chart compared on fill and borders alone reads the
    same with equal columns, black header text and left-aligned amounts."""
    filed = accepted_chart(_render(BRIEF, tmp_path / "filed.docx", fmt))
    diffs = prior.prove(BRIEF, filed, _plain_render(fmt), tmp_path)
    assert any(d.startswith("tables") for d in diffs), diffs


def _inplace() -> Any:
    from tasks.drafting.revise import inplace

    return inplace


def test_n5_a_border_ask_writes_tblborders_in_schema_order(tmp_path, fmt) -> None:
    """FALSIFIER (N5): a tblBorders appended after tblLook is out of the
    CT_TblPr sequence (Word repairs or refuses the file)."""
    filed = _render(BRIEF, tmp_path / "filed.docx", fmt)
    d = docx.Document(str(filed))
    for t in d.tables:  # a chart as some firms keep it: no borders of its own, a tblLook
        for b in t._tbl.tblPr.findall(qn("w:tblBorders")):
            t._tbl.tblPr.remove(b)
    d.save(str(filed))
    ed = _inplace().open_filed(filed)
    _inplace().edit_layout(ed, {"table_border_pt": 1})
    out = tmp_path / "out.docx"
    _inplace().save(ed, out)
    order = ("tblStyle", "tblW", "jc", "tblInd", "tblBorders", "shd", "tblLayout", "tblCellMar", "tblLook")
    for t in docx.Document(str(out)).tables[1:]:
        tags = [c.tag.rsplit("}", 1)[-1] for c in t._tbl.tblPr]
        seen = [x for x in tags if x in order]
        assert "tblBorders" in seen and seen == sorted(seen, key=order.index), tags


def _format_key(quote: str, **params) -> dict:
    return {"items": [{"id": "c1", "quote": quote, "kind": "formatting", "target": "document", "params": params}]}
