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
from test_drafting_revise import BRIEF

CLS = "mediation_brief"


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


# ---- the second rehearsal: N1..N6 ---------------------------------------------------------------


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
    ed.doc.save(str(out))
    order = ("tblStyle", "tblW", "jc", "tblInd", "tblBorders", "shd", "tblLayout", "tblCellMar", "tblLook")
    for t in docx.Document(str(out)).tables[1:]:
        tags = [c.tag.rsplit("}", 1)[-1] for c in t._tbl.tblPr]
        seen = [x for x in tags if x in order]
        assert "tblBorders" in seen and seen == sorted(seen, key=order.index), tags
