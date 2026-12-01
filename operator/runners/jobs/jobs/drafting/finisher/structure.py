"""The two row ops that change which paragraphs the document has: a new
paragraph inserted after a block, and a block deleted.

WHY (2026-11-30). The $0 replay applied 22 of 22 real hand finals as text rows,
but 219 of their paragraphs were ADDED or REMOVED, which a replace row cannot
say, so only 1 of 22 finals was reproduced. These two ops say it.

* ``insert``: a new paragraph right after block ``after`` (rows naming the same
  block go in row order). It copies a paragraph's look and nothing else: the
  template's style, spacing, indent and alignment (never its numbering,
  keep-with-next, page break, section break or Word paragraph ids) and its
  first run's character formatting less bold and underline, around one run
  holding the new words. The template is block ``like`` when named, else the
  nearest body paragraph at or before ``after`` that is not a heading (then
  the nearest after it).
* ``delete``: block ``region`` removed whole. ``old`` must be the block's whole
  text (spacing aside), so a wrong number deletes nothing; a block holding a
  section break is refused (``block_holds_section``): its removal would change
  the page layout of everything before it. A table, the caption and the
  signature or attorney block are never deleted, and a block that states a
  fact only when its ask names a removal (``protect``).

The proof is the same as for every row (``firmbase.xmlproof.prove_body``): an
inserted element is one the edit made (``Edit.added``), a deleted one is counted
(``Edit.removed``), and every other element must be unchanged.
"""

from __future__ import annotations

import copy
import re
from dataclasses import dataclass
from typing import Any

from .. import newfacts
from . import edits as ed_mod
from .edits import Edit, Para, Reason, Spot

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"
#: What an inserted paragraph keeps of its template's paragraph properties:
#: its style, spacing, indent and alignment, and nothing else (no numbering,
#: keep-with-next, page break before, or section break).
_KEEP_PPR = {f"{_W}pStyle", f"{_W}spacing", f"{_W}ind", f"{_W}jc"}
#: Run properties an inserted paragraph never copies from its template's first run.
_DROP_RPR = {f"{_W}b", f"{_W}bCs", f"{_W}u"}
_HEADING_STYLE = re.compile(r"(?i)^(?:heading|title|subtitle)")
#: The blocks a delete row never removes: the caption, and the signature or attorney block.
_CAPTION = re.compile(
    r"(?i)\b(?:case\s+no|superior\s+court|district\s+court|court\s+of|plaintiffs?|defendants?|petitioners?|"
    r"respondents?|cross-complainants?|v\.|vs\.)(?![a-z])"
)
_SIGNATURE = re.compile(
    r"(?i)(?:\battorneys?\s+for\b|\bdated:|\brespectfully\s+submitted\b|/s/|\bstate\s+bar\s+no|\bbar\s+no\.|\besq\.)"
)
#: The caption is read in the document's first blocks only.
CAPTION_BLOCKS = 15
_DELETE_WORD = re.compile(r"(?i)\b(?:remove|delete|drop|strike|cut|omit|eliminate|take\s+out|get\s+rid\s+of)\b")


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


def _heading(p: Any) -> bool:
    ppr = p.find(f"{_W}pPr")
    if ppr is None:
        return False
    style = ppr.find(f"{_W}pStyle")
    name = style.get(f"{_W}val", "") if style is not None else ""
    return bool(_HEADING_STYLE.match(name)) or ppr.find(f"{_W}outlineLvl") is not None


def _template(tops: list[Any], block: int) -> int | None:
    """The nearest body paragraph at or before ``block`` that is not a heading,
    else the nearest one after it."""
    body = [b for b in range(len(tops)) if _is_p(tops[b]) and not _heading(tops[b])]
    before = [b for b in body if b <= block]
    after = [b for b in body if b > block]
    return before[-1] if before else (after[0] if after else None)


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
    """A paragraph formatted as ``template`` (its style, spacing, indent and
    alignment; its first run's character formatting less bold and underline),
    holding ``text`` in one run. None of the template's attributes is copied:
    Word's w14 paragraph ids are unique per paragraph."""
    p = template.makeelement(template.tag, {})
    tppr = template.find(f"{_W}pPr")
    if tppr is not None:
        ppr = p.makeelement(f"{_W}pPr", {})
        for c in tppr:
            if c.tag in _KEEP_PPR:
                ppr.append(copy.deepcopy(c))
        if len(ppr):
            p.append(ppr)
    first = next((r for r in template.iter(f"{_W}r") if r.find(f"{_W}t") is not None), None)
    rpr = first.find(f"{_W}rPr") if first is not None else None
    r = p.makeelement(f"{_W}r", {})
    if rpr is not None:
        rpr = copy.deepcopy(rpr)
        for c in [c for c in rpr if c.tag in _DROP_RPR]:
            rpr.remove(c)
        r.append(rpr)
    t = r.makeelement(f"{_W}t", {})
    t.text = text
    t.set(_XML_SPACE, "preserve")
    r.append(t)
    p.append(r)
    return p


def _states_facts(text: str) -> bool:
    f = newfacts.read(text)
    return bool(f.dates or f.month_days or f.money or f.numbers or f.names)


def protect(
    edits: list[Edit], places: list[Place], tops: list[Any], paras: list[Para], asks: list[str]
) -> list[Reason]:
    """A delete never removes a table, the caption or the signature or
    attorney block (``delete_protected``), and removes a block that states a
    fact (a date, amount, number or name) only when the words of the ask it
    serves name a deletion ("remove", "delete", "strike", ...):
    ``delete_states_facts``."""
    why: list[Reason] = []
    for pl in (p for p in places if p.op == "delete"):
        text = ed_mod.block_text(paras, pl.block)
        what = None
        if not _is_p(tops[pl.block]):
            what = "a table"
        elif pl.block < CAPTION_BLOCKS and _CAPTION.search(text):
            what = "the caption"
        elif _SIGNATURE.search(text):
            what = "the signature or attorney block"
        if what is not None:
            why.append(Reason("delete_protected", pl.edit, f"block {pl.block + 1} is {what}; it is never deleted"))
            continue
        n = edits[pl.edit].ask
        asked = asks[n - 1] if n is not None and 0 < n <= len(asks) else ""
        if _states_facts(text) and not _DELETE_WORD.search(asked):
            detail = f"block {pl.block + 1} states facts and its ask does not ask for a removal"
            why.append(Reason("delete_states_facts", pl.edit, detail))
    return why


def first_words(places: list[Place], paras: list[Para], n: int = 8) -> list[str]:
    """Each deleted block's first words, for the attorney notes."""
    return [" ".join(ed_mod.block_text(paras, p.block).split()[:n]) for p in places if p.op == "delete"]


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


__all__ = ["Place", "apply", "expected", "first_words", "locate", "new_paragraph", "protect"]
