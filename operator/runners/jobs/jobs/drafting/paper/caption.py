"""The caption's matter facts (design.md section 4, slice 5): the party block
and the case-number lines, read from a filed paper (``caption_of``) and
written into a first draft's frame (``write_caption``; ``draft.py`` is the
caller).

A caption is the blocks before the title (``read._header``) and a title
written in a caption table row. Its party block is the table cell holding
the "v." line (one paragraph a line, as Word holds it, or one paragraph
"A, Plaintiff, v. B, Defendant."), or the run of paragraphs around a "v."
paragraph, from the line after the court's name to the line ending in the
last party's role. Its case-number lines are the lines stating a matter fact
by a label: "Case No.", "Judge", "Dept.", "Action filed", "Trial date".

Written: the frame's party block becomes the values' lines (a cell's
paragraphs added or dropped like their neighbours), each value case line
replaces the frame's line of its label, a frame case line no value has goes,
and a value line the frame has no line for follows the last case line. The
rest of the caption (the attorney's block, the court) stays the frame's.
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import blocks as blocks_mod, carry, ops
from .model import Paper
from .values import Caption

Refused = carry.Refused
_W = blocks_mod._W
_ROW = re.compile(r"^t(\d+)\.r(\d+)$")
_V = re.compile(r"(?i)^vs?\.?$")
_V_IN = re.compile(r"(?i)(?:^|\s)vs?\.(?:\s|$)")
_ROLE = r"(?:cross-?)?(?:plaintiff|defendant|petitioner|respondent|complainant)s?"
_HAS_ROLE = re.compile(rf"(?i)\b{_ROLE}\b")
_ENDS_ROLE = re.compile(rf"(?i)\b{_ROLE}\W*$")
_COURT = re.compile(r"(?i)\bcourt\b|\bcounty\s+of\b")
_LABEL = re.compile(
    r"(?i)^\W*((?:case|cause)\s*(?:no\b|number\b|#)|judge\b|hon(?:orable)?\b|dep(?:artmen)?t\b|assigned\b"
    r"|(?:date\s+)?(?:action|complaint)\s+filed\b|trial(?:\s+date)?\b)"
)
_KEYS = {"cause": "case", "hon": "judge", "honorable": "judge", "department": "dept", "date": "filed"}
_KEYS.update(action="filed", complaint="filed")


@dataclass
class Unit:
    """A caption paragraph, or one cell of a caption table row."""

    bid: str
    #: The cell's place among its row's cells; None for a paragraph.
    cell: int | None
    lines: list[str]


def units(paper: Paper, doc: Any) -> list[Unit]:
    """The caption's paragraphs and table cells, in order, each cell as its
    paragraphs' lines (an empty cell has none)."""
    by = {b.id: b.text for b in paper.blocks}
    body = list(doc.element.body)
    out: list[Unit] = []
    for bid in [*paper.caption.ids, *paper.title.ids]:
        m = _ROW.match(bid)
        if m is None:
            out.append(Unit(bid, None, [by[bid]]))
            continue
        tr = list(body[int(m.group(1))].iterchildren(f"{_W}tr"))[int(m.group(2))]
        for k, tc in enumerate(tr.iter(f"{_W}tc")):
            out.append(Unit(bid, k, [words for _, words in blocks_mod.cell_paragraphs(tc)]))
    return out


def _key(line: str) -> str | None:
    m = _LABEL.match(line)
    if m is None:
        return None
    word = re.match(r"[a-z]+", m.group(1).lower())
    return _KEYS.get(word.group(0), word.group(0)) if word else None


def _stop(u: Unit) -> bool:
    """A unit a paragraph party block never runs into: a cell, the court, a case line."""
    return u.cell is not None or bool(_COURT.search(u.lines[0]) or _key(u.lines[0]))


def party_at(us: list[Unit]) -> tuple[int, int] | None:
    """The units of the party block: (k, k) for a cell or a one-paragraph
    block, else the paragraph run (first, last) around its "v." line."""
    for k, u in enumerate(us):
        joined = " ".join(u.lines)
        bare_v = u.cell is None and bool(u.lines) and bool(_V.match(u.lines[0]))
        if u.cell is not None and any(_V.match(ln) for ln in u.lines):
            return k, k
        if not bare_v and _V_IN.search(joined) and _HAS_ROLE.search(joined):
            return k, k
        if bare_v:
            a = k
            while a > 0 and not _stop(us[a - 1]):
                a -= 1
            z, b = k, k
            while z + 1 < len(us) and z + 1 - k <= 8 and not _stop(us[z + 1]):
                z += 1
                if _ENDS_ROLE.search(us[z].lines[0]):
                    b = z
            return a, b
    return None


def _case_at(us: list[Unit], party: tuple[int, int] | None) -> list[tuple[int, int]]:
    """Each case line as (unit, line), outside the party block."""
    skip = range(party[0], party[1] + 1) if party else range(0)
    return [(i, j) for i, u in enumerate(us) if i not in skip for j, ln in enumerate(u.lines) if _key(ln)]


def _doc(source: Path | bytes) -> Any:
    import docx

    return docx.Document(io.BytesIO(source) if isinstance(source, bytes) else str(source))


def caption_of(source: Path | bytes, paper: Paper) -> Caption | None:
    """The caption facts of ``paper``, read from ``source``, the file it was
    read from; None when it shows neither a party block nor a case line."""
    us = units(paper, _doc(source))
    at = party_at(us)
    party: list[str] = []
    if at is not None:
        party = us[at[0]].lines if us[at[0]].cell is not None else [us[i].lines[0] for i in range(at[0], at[1] + 1)]
    case = [us[i].lines[j] for i, j in _case_at(us, at)]
    return Caption(tuple(party), tuple(case)) if party or case else None


class _Caption:
    """The frame's caption, changed: cells by their new lines, paragraphs through ``ctx``."""

    def __init__(self, ctx: ops._Ctx, us: list[Unit], removes: list[str]) -> None:
        self.ctx, self.us, self.removes = ctx, us, removes
        self.cells: dict[int, list[str]] = {}

    def paragraphs(self, run: list[int], lines: list[str]) -> None:
        """Paragraph units ``run`` made ``lines``: set, the rest dropped or added after the last."""
        ids = [self.us[i].bid for i in run]
        for bid, line in zip(ids, lines, strict=False):
            self.ctx.set(bid, line)
        self.removes += ids[len(lines) :]
        after = ids[min(len(lines), len(ids)) - 1]
        for line in lines[len(ids) :]:
            after = self.ctx.insert(after, ids[-1], line)

    def case(self, at: list[tuple[int, int]], values: list[str]) -> None:
        """Each value line in place of the frame's line of its label."""
        left = list(values)

        def take(line: str) -> str | None:
            k = next((k for k, v in enumerate(left) if _key(v) == _key(line)), None)
            return None if k is None else left.pop(k)

        last = at[-1][0]
        for i in dict.fromkeys(i for i, _ in at):
            u = self.us[i]
            rows = {j for ii, j in at if ii == i}
            if u.cell is None:
                got = take(u.lines[0])
                if got:
                    self.ctx.set(u.bid, got)
                else:
                    self.removes.append(u.bid)
                continue
            new = [got for j, ln in enumerate(u.lines) if (got := take(ln) if j in rows else ln)]
            self.cells[i] = new
        if not left:
            return
        u = self.us[last]
        if u.cell is None:
            after = u.bid
            for line in left:
                after = self.ctx.insert(after, u.bid, line)
        else:
            cell = self.cells[last]
            k = max((j for j, ln in enumerate(cell) if _key(ln)), default=len(cell) - 1)
            self.cells[last] = [*cell[: k + 1], *left, *cell[k + 1 :]]

    def rows(self) -> None:
        """Each changed row's text: every cell, a cell's paragraphs one a line."""
        for bid in dict.fromkeys(self.us[i].bid for i in self.cells):
            mine = [k for k, u in enumerate(self.us) if u.bid == bid]
            self.ctx.set(bid, " | ".join("\n".join(self.cells.get(k, self.us[k].lines)) for k in mine))


def write_caption(ctx: ops._Ctx, blob: bytes, cap: Caption | None, removes: list[str]) -> None:
    """The values' caption facts written into the frame's caption; holds
    (``draft_caption``) when the frame shows no place for a fact the values give."""
    if cap is None:
        return
    us = units(ctx.paper, _doc(blob))
    at = party_at(us)
    out = _Caption(ctx, us, removes)
    if cap.party:
        if at is None:
            raise Refused("draft_caption", "the frame's caption shows no party block to write the values' in")
        if us[at[0]].cell is not None:
            out.cells[at[0]] = list(cap.party)
        else:
            out.paragraphs(list(range(at[0], at[1] + 1)), list(cap.party))
    if cap.case:
        case = _case_at(us, at)
        if not case:
            raise Refused("draft_caption", "the frame's caption shows no case-number line to write the values' in")
        out.case(case, list(cap.case))
    out.rows()


__all__ = ["Unit", "caption_of", "party_at", "units", "write_caption"]
