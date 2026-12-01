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
  text (spacing aside), so a wrong number deletes nothing.

PROTECTED BY STRUCTURE (``protect``, 2026-11-30 v4). A delete of a table, of a
paragraph that ends a section (its removal changes the page layout of all
before it), or of a block inside a region the existing readers return, and an
insert landing between two blocks of one such region, is ``delete_protected``.
The regions are read, never guessed: the caption (``frontpage._front``: the
paragraphs before the caption table and the table, when a court line is among
them), the last signature block (``briefpage._block``: "Dated:" through the
name lines under "By:"), and the paper reader's caption, title, declaration,
verification, service and index (``paper.read``). A document no reader reads
has nothing protected but its tables and section breaks. The keyword rules
this replaces ("Plaintiff" or "Case No." in the first 15 blocks, "Esq." or
"Dated:" anywhere, a fact-stating block deleted only when its ask said
"remove") refused real good finals on two review rounds.

The proof is the same as for every row (``firmbase.xmlproof.prove_body``): an
inserted element is one the edit made (``Edit.added``), a deleted one is counted
(``Edit.removed``), and every other element must be unchanged.
"""

from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field
from typing import Any, Callable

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
#: A paper block id's body position: "p12", "t7.r0", "p3.x1".
_BODY_AT = re.compile(r"^[pt](\d+)")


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


# ---- the protected regions, as the existing readers read them -------------------------------
def _caption(doc: Any) -> dict[str, list[Any]]:
    """The caption: the paragraphs before the caption table and the table, as
    ``frontpage._front`` reads them, only when a court line is among them (the
    reader's own test before it treats the table as the caption)."""
    from .. import frontpage

    paras, table = frontpage._front(doc)
    if table is None or not any(p.text.strip() and frontpage._COURT.search(p.text) for p in paras):
        return {}
    return {"caption": [p._p for p in paras] + [table]}


def _signature(doc: Any) -> dict[str, list[Any]]:
    """The last signature block as ``briefpage._block`` reads it: from its
    "Dated:" line (or the "By:" line holding it) through the name lines."""
    from .. import briefpage

    got = briefpage._block(doc)
    if got is None:
        return {}
    paras, dated, by = got
    start = by if dated < 0 else dated
    end = by + len(briefpage._name_lines(paras, by))
    return {"signature block": [p._p for p in paras[start : end + 1]]}


#: The paper reader's regions a delete or insert never touches.
PAPER_REGIONS = ("caption", "title", "verification", "service", "index")


def _paper(doc: Any) -> dict[str, list[Any]]:
    """The paper reader's protected regions (``paper.read``), by body element;
    nothing when it does not read the document."""
    from ..paper import blocks as pblocks, read as pread
    from ..paper.model import Paper

    got = pread.read(pblocks.from_document(doc))
    if not isinstance(got, Paper):
        return {}
    at = dict(enumerate(doc.element.body.iterchildren()))
    ids = {name: list(getattr(got, name).ids) for name in PAPER_REGIONS}
    ids["declaration"] = list(got.declaration.ids) if got.declaration is not None else []
    out: dict[str, list[Any]] = {}
    for name, bids in ids.items():
        m = [_BODY_AT.match(b) for b in bids]
        els = [at[int(x.group(1))] for x in m if x is not None and int(x.group(1)) in at]
        if els:
            out[name] = els
    return out


#: (name, reader) for every region reader; a reader that raises reads nothing, and is named.
READERS: tuple[tuple[str, Callable[[Any], dict[str, list[Any]]]], ...] = (
    ("caption", _caption),
    ("signature", _signature),
    ("paper", _paper),
)


@dataclass
class Regions:
    """Each block (0-based) a reader put in a protected region, and its name;
    the readers that raised."""

    of: dict[int, str] = field(default_factory=dict)
    failed: list[str] = field(default_factory=list)

    def report(self) -> dict[str, list[int]]:
        out: dict[str, list[int]] = {}
        for b, name in sorted(self.of.items()):
            out.setdefault(name, []).append(b + 1)
        return out


def regions(doc: Any, tops: list[Any]) -> Regions:
    """The protected regions the existing readers return. A block no reader
    places is protected by nothing: there is no guess."""
    where = {el: i for i, el in enumerate(tops)}
    found = Regions()
    for name, read in READERS:
        try:
            got = read(doc)
        except Exception:  # noqa: BLE001 - a reader that cannot read protects nothing, and is named
            found.failed.append(name)
            continue
        for region, els in got.items():
            for el in els:
                if el in where:
                    found.of.setdefault(where[el], region)
    return found


def _names(text: str) -> set[str]:
    """The names a block states: ``newfacts``' names and every capitalised word
    opening a sentence or a line ("By: Alma" opens one)."""
    from .. import newfacts
    from .facts import initial_words

    got = {w for w, _raw in newfacts.read(text).names}
    return got | {newfacts._word(w) for w in initial_words(text)}


def _replaced(spots: list[Spot], edits: list[Edit], paras: list[Para], found: Regions) -> list[Reason]:
    """``delete_protected`` for replace rows in a protected region that leave
    the block with no words, or take out a name the block had (round 5: a
    signature line blanked by a replace row went through)."""
    from .facts import _words

    why: list[Reason] = []
    for b in sorted({s.para.block for s in spots if s.para.block in found.of}):
        rows = sorted({s.edit for s in spots if s.para.block == b})
        before = ed_mod.block_text(paras, b)
        after = "\n".join(after_text(x, edits, spots) for x in paras if x.block == b)
        where = f"block {b + 1} is in the {found.of[b]}"
        if _words(before) and not _words(after):
            why.append(Reason("delete_protected", rows[0], f"{where}; a replace never empties it"))
            continue
        lost = sorted(_names(before) - _names(after))
        if lost:
            why.append(Reason("delete_protected", rows[0], f"{where}; a replace never takes out its name {lost[0]!r}"))
    return why


def protect(
    places: list[Place],
    tops: list[Any],
    found: Regions,
    *,
    spots: list[Spot] = (),  # type: ignore[assignment]
    edits: list[Edit] = (),  # type: ignore[assignment]
    paras: list[Para] = (),  # type: ignore[assignment]
) -> list[Reason]:
    """``delete_protected``: a delete of a table, of a paragraph ending a
    section or of a block in a protected region; an insert between two blocks
    of one region; a replace row (``spots``) in a protected region that leaves
    its block with no words or takes out a name it had."""
    why: list[Reason] = _replaced(list(spots), list(edits), list(paras), found) if spots else []
    for pl in places:
        if pl.op == "delete":
            what = None
            if not _is_p(tops[pl.block]):
                what = "a table"
            elif tops[pl.block].find(f".//{_W}sectPr") is not None:
                what = "a paragraph ending a section"
            elif pl.block in found.of:
                what = f"in the {found.of[pl.block]}"
            if what is not None:
                why.append(Reason("delete_protected", pl.edit, f"block {pl.block + 1} is {what}; it is never deleted"))
            continue
        here = found.of.get(pl.block)
        if here is not None and found.of.get(pl.block + 1) == here:
            detail = f"an insert after block {pl.block + 1} lands inside the {here}"
            why.append(Reason("delete_protected", pl.edit, detail))
    return why


def first_words(places: list[Place], paras: list[Para], edits: list[Edit], n: int = 8) -> dict[str, list[Any]]:
    """Each inserted paragraph's and each deleted block's first words, for the notes."""
    ins = [
        {"after": p.block + 1, "first_words": " ".join(edits[p.edit].new.split()[:n])}
        for p in sorted(places, key=lambda p: p.edit)
        if p.op == "insert"
    ]
    dels = [
        {"block": p.block + 1, "first_words": " ".join(ed_mod.block_text(paras, p.block).split()[:n])}
        for p in places
        if p.op == "delete"
    ]
    return {"inserted": ins, "deleted": dels}


def apply(ed: Any, edits: list[Edit], places: list[Place], tops: list[Any]) -> None:
    """Every insert (in row order after its block), then every delete."""
    last: dict[int, Any] = {}
    for pl in sorted((p for p in places if p.op == "insert"), key=lambda p: p.edit):
        assert pl.like is not None  # locate() builds every insert Place with its template block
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
        if x.block not in gone:
            out.append(after_text(x, edits, spots))
        nxt = paras[k + 1].block if k + 1 < len(paras) else None
        if x.block >= 0 and nxt != x.block:  # the last paragraph of its block
            out += adds.get(x.block, [])
    return out


def after_text(x: Para, edits: list[Edit], spots: list[Spot]) -> str:
    """Paragraph ``x``'s text with every replace row on it made."""
    t = x.text
    for s in sorted((s for s in spots if s.para is x), key=lambda s: -s.start):
        t = t[: s.start] + edits[s.edit].new + t[s.end :]
    return t


__all__ = [
    "PAPER_REGIONS",
    "READERS",
    "Place",
    "Regions",
    "after_text",
    "apply",
    "expected",
    "first_words",
    "locate",
    "new_paragraph",
    "protect",
    "regions",
]
