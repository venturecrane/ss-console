"""The two row ops that change which paragraphs the document has: a new
paragraph inserted after a block, and a block deleted.

WHY (2026-11-30). The $0 replay applied 22 of 22 real hand finals as text rows,
but 219 of their paragraphs were ADDED or REMOVED, which a replace row cannot
say, so only 1 of 22 finals was reproduced. These two ops say it.

* ``insert``: a new paragraph right after block ``after`` (rows naming the same
  block go in row order). It is a copy of a paragraph's formatting and nothing
  else: the template's paragraph properties (less any section break it carries)
  and its first run's run properties, around one run holding the new words.
  The template is block ``like`` when named, else ``after`` when it is a
  paragraph, else the nearest paragraph block before it (then after it).
* ``delete``: block ``region`` removed whole. ``old`` must be the block's whole
  text (spacing aside), so a wrong number deletes nothing; a block holding a
  section break is refused (``block_holds_section``): its removal would change
  the page layout of everything before it.

The proof is the same as for every row (``firmbase.xmlproof.prove_body``): an
inserted element is one the edit made (``Edit.added``), a deleted one is counted
(``Edit.removed``), and every other element must be unchanged.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass
from typing import Any

from . import edits as ed_mod
from .edits import Edit, Para, Reason, Spot

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"


@dataclass(frozen=True)
class Place:
    """Where an insert or a delete lands: its block (0-based in ``filed_blocks``)
    and, for an insert, the paragraph block it copies its formatting from."""

    edit: int
    op: str
    block: int
    like: int | None = None


def _is_p(el: Any) -> bool:
    return el.tag == f"{_W}p"


def _template(tops: list[Any], block: int) -> int | None:
    if _is_p(tops[block]):
        return block
    before = [b for b in range(block - 1, -1, -1) if _is_p(tops[b])]
    after = [b for b in range(block + 1, len(tops)) if _is_p(tops[b])]
    return (before or after or [None])[0]


def locate(
    edits: list[Edit], tops: list[Any], paras: list[Para], spots: list[Spot]
) -> tuple[list[Place], list[Reason]]:
    """Each insert and delete placed, or refused by name."""
    places: list[Place] = []
    why: list[Reason] = []
    for i, e in enumerate(edits):
        if e.op == "replace":
            continue
        block = ed_mod.region_block(e.region, tops, paras)
        if block is None:
            why.append(Reason("region_unknown", i, f"{e.region[:80]!r} names no one block"))
            continue
        if e.op == "delete":
            text = ed_mod.block_text(paras, block)
            if " ".join(e.old.split()) != " ".join(text.split()):
                why.append(Reason("delete_text_mismatch", i, f"{e.old[:80]!r} is not the whole text of {e.region}"))
            elif tops[block].find(f".//{_W}sectPr") is not None:
                why.append(Reason("block_holds_section", i, f"{e.region} carries a section break"))
            else:
                places.append(Place(i, "delete", block))
            continue
        like = _template(tops, block) if e.like is None else ed_mod.region_block(e.like, tops, paras)
        if like is None or not _is_p(tops[like]):
            why.append(Reason("template_not_paragraph", i, f"{(e.like or e.region)[:80]!r} names no paragraph to copy"))
            continue
        places.append(Place(i, "insert", block, like))
    gone = [p for p in places if p.op == "delete"]
    for a in gone:
        if any(b.block == a.block and b.edit < a.edit for b in gone):
            why.append(Reason("edits_overlap", a.edit, f"block {a.block + 1} is deleted twice"))
        for s in spots:
            if s.para.block == a.block:
                why.append(
                    Reason(
                        "edits_overlap", s.edit, f"row {s.edit} edits block {a.block + 1}, which row {a.edit} deletes"
                    )
                )
    return places, why


def new_paragraph(template: Any, text: str) -> Any:
    """A paragraph formatted as ``template``, holding ``text`` in one run."""
    p = copy.deepcopy(template)
    first = next((r for r in template.iter(f"{_W}r") if r.find(f"{_W}t") is not None), None)
    rpr = first.find(f"{_W}rPr") if first is not None else None
    for c in list(p):
        if c.tag != f"{_W}pPr":
            p.remove(c)
    ppr = p.find(f"{_W}pPr")
    if ppr is not None:
        for s in ppr.findall(f"{_W}sectPr"):
            ppr.remove(s)
    r = p.makeelement(f"{_W}r", {})
    if rpr is not None:
        r.append(copy.deepcopy(rpr))
    t = r.makeelement(f"{_W}t", {})
    t.text = text
    t.set(_XML_SPACE, "preserve")
    r.append(t)
    p.append(r)
    return p


def apply(ed: Any, edits: list[Edit], places: list[Place], tops: list[Any]) -> None:
    """Every insert (in row order after its block), then every delete."""
    last: dict[int, Any] = {}
    for pl in sorted((p for p in places if p.op == "insert"), key=lambda p: p.edit):
        el = new_paragraph(tops[pl.like], edits[pl.edit].new)
        last.get(pl.block, tops[pl.block]).addnext(el)
        ed.added.add(el)
        last[pl.block] = el
    for pl in places:
        if pl.op == "delete":
            tops[pl.block].getparent().remove(tops[pl.block])
            ed.removed += 1


def expected(paras: list[Para], edits: list[Edit], spots: list[Spot], places: list[Place]) -> list[str]:
    """The body's paragraph texts once every row is made, from the base alone."""
    gone = {p.block for p in places if p.op == "delete"}
    adds: dict[int, list[str]] = {}
    for pl in sorted((p for p in places if p.op == "insert"), key=lambda p: p.edit):
        adds.setdefault(pl.block, []).append(edits[pl.edit].new)
    out: list[str] = []
    for k, x in enumerate(paras):
        if x.block in gone:
            pass
        else:
            t = x.text
            for s in sorted((s for s in spots if s.para is x), key=lambda s: -s.start):
                t = t[: s.start] + edits[s.edit].new + t[s.end :]
            out.append(t)
        nxt = paras[k + 1].block if k + 1 < len(paras) else None
        if x.block >= 0 and nxt != x.block:  # the last paragraph of its block
            out += adds.get(x.block, [])
    return out


__all__ = ["Place", "apply", "expected", "locate", "new_paragraph"]
