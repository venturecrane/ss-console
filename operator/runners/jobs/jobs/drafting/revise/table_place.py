"""A table keeps its place on the page when the page margins move.

WHY (2026-12-03, measured on a hand fix). A letter's letterhead is often a
body table. Word places a table from the left margin (``w:tblInd``), so a
wider left margin pushes the letterhead right. The hand fix shifted the
table's indent back by exactly the margin added; it did not scale anything.
This does the same in code: when a section's left margin grows by ``d``
(twips), each of its tables' indent drops by ``d``; a floating table anchored
to the margin or the text moves its ``tblpX`` back by ``d``. A table sized as
a share of the text width (``w:tblW`` type ``pct``) is given the width it had,
so its right edge stays put when the right margin moves.

One small module on purpose: the letterhead reader (``paper/letterhead.py``)
may later name which tables are the letterhead; the shift itself stays here.
Body tables only: a table in a header part is not moved (that part is held as
filed by the proof, ``xmlproof.parts_differ``).
"""

from __future__ import annotations

from typing import Any

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
#: Children of ``w:tblPr`` that come after ``w:tblInd`` in the schema's order.
_AFTER_IND = tuple(
    f"{_W}{t}" for t in ("tblBorders", "shd", "tblLayout", "tblCellMar", "tblLook", "tblCaption", "tblDescription")
)


def _twips(el: Any, attr: str, default: int = 0) -> int:
    try:
        return int(float(el.get(f"{_W}{attr}"))) if el is not None and el.get(f"{_W}{attr}") is not None else default
    except ValueError:
        return default


def section_tables(body: Any) -> list[tuple[Any, list[Any]]]:
    """Each section's properties with the body tables laid out under them, in order."""
    out: list[tuple[Any, list[Any]]] = []
    tables: list[Any] = []
    for child in body:
        if child.tag == f"{_W}tbl":
            tables.append(child)
        elif child.tag == f"{_W}p":
            sp = child.find(f"{_W}pPr/{_W}sectPr")
            if sp is not None:
                out.append((sp, tables))
                tables = []
        elif child.tag == f"{_W}sectPr":
            out.append((child, tables))
            tables = []
    return out


def _tblpr(tbl: Any) -> Any:
    from docx.oxml import OxmlElement

    pr = tbl.find(f"{_W}tblPr")
    if pr is None:
        pr = OxmlElement("w:tblPr")
        tbl.insert(0, pr)
    return pr


def _set_indent(pr: Any, w: int) -> None:
    from docx.oxml import OxmlElement

    ind = pr.find(f"{_W}tblInd")
    if ind is None:
        ind = OxmlElement("w:tblInd")
        after = next((c for c in pr if c.tag in _AFTER_IND), None)
        if after is None:
            pr.append(ind)
        else:
            after.addprevious(ind)
    ind.set(f"{_W}w", str(w))
    ind.set(f"{_W}type", "dxa")


def keep_place(tbl: Any, d_left: int, old_text_width: int | None) -> None:
    """``tbl`` back where it was after its section's left margin grew by
    ``d_left`` twips, and as wide as it was when its width is a share of the
    text width (``old_text_width`` in twips, None when not known)."""
    pr = _tblpr(tbl)
    floating = pr.find(f"{_W}tblpPr")
    if floating is not None:
        if floating.get(f"{_W}horzAnchor") != "page":
            floating.set(f"{_W}tblpX", str(_twips(floating, "tblpX") - d_left))
    elif d_left:
        _set_indent(pr, _twips(pr.find(f"{_W}tblInd"), "w") - d_left)
    width = pr.find(f"{_W}tblW")
    if width is not None and width.get(f"{_W}type") == "pct" and old_text_width:
        raw = str(width.get(f"{_W}w") or "0")
        share = float(raw[:-1]) / 100 if raw.endswith("%") else float(raw) / 5000
        width.set(f"{_W}w", str(round(share * old_text_width)))
        width.set(f"{_W}type", "dxa")


def left_edges(body: Any) -> list[int | None]:
    """Each body table's left edge from the page's left edge, in twips; None
    for a table whose place is not fixed by the margin (anchored to the page)."""
    out: list[int | None] = []
    for sp, tables in section_tables(body):
        left = _twips(sp.find(f"{_W}pgMar"), "left")
        for tbl in tables:
            pr = tbl.find(f"{_W}tblPr")
            floating = pr.find(f"{_W}tblpPr") if pr is not None else None
            if floating is not None:
                anchored = floating.get(f"{_W}horzAnchor") == "page"
                out.append(None if anchored else left + _twips(floating, "tblpX"))
            else:
                out.append(left + _twips(pr.find(f"{_W}tblInd") if pr is not None else None, "w"))
    return out


def moved(base_body: Any, new_body: Any) -> list[str]:
    """Each table whose left edge moved on the page; empty when every one kept its place."""
    a, b = left_edges(base_body), left_edges(new_body)
    if len(a) != len(b):
        return [f"{len(a)} table(s) filed, {len(b)} now"]
    return [f"table {i + 1} moved {(y or 0) - (x or 0)} twips" for i, (x, y) in enumerate(zip(a, b)) if x != y]


__all__ = ["keep_place", "left_edges", "moved", "section_tables"]
