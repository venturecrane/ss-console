"""The parties a first draft names, written where its frame named another
matter's (design.md section 4, slice 5; ``draft.py`` is the caller).

The identification lines give the frame's party wording; the frame may name
a party again elsewhere: in its title ("PLAINTIFF X'S ... TO DEFENDANT Y, SET
ONE") and in its declaration ("I am propounding to Defendant Y ..."), each a
``PLACES`` key the values may give their own wording for. A place the values
give nothing for takes the identification line's party when the frame's
wording there is that party's; a place naming a party any other way holds
(``draft_party``). Every block the draft keeps from the frame then has the
frame's party names, wherever they stand ("DEFENDANT X" in the body or the
proof of service, a name run into the case number), replaced as whole names
by the values' party of the same role (``Parties.replace``); a frame party
whose role the values do not give holds (``draft_values``). A title written
in a caption table row is only its own cell for the ``PLACES`` search
(``title_span``): the row's parties line is caption.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from . import carry, ops, vocab
from .model import Paper
from .style import IdentLine, ident_lines

Refused = carry.Refused
_ROLE = re.compile(
    r"(?i)^\s*(?:the\s+)?(?:cross-?)?(?:plaintiff|defendant|complainant|petitioner|respondent)s?\b[\s,]*"
)
#: Where a frame names a party outside its identification lines: (region, the
#: wording, the role whose party it is).
PLACES: dict[str, tuple[str, re.Pattern[str], str]] = {
    "title.propounding": ("title", re.compile(r"^\W*(.+?)['’][Ss]\s"), "propounding"),
    "title.responding": ("title", re.compile(r"(?i)\bTO\s+(.+?)(?=,\s|\s+SET\b|\.?\s*$)"), "responding"),
    "declaration.responding": (
        "declaration",
        re.compile(
            r"(?i)\bpropound\w*\s+(?:\w+\s+){0,3}?to\s+(?!this\b|that\b|said\b|such\b|each\b|the\b)"
            r"(.+?)(?=,\s|\s+the\s|\s+a\s|\.\s+(?-i:[A-Z(])|\.?\s*$)"
        ),
        "responding",
    ),
}


def title_span(text: str) -> tuple[int, int]:
    """Where a title block's own title is: the whole paragraph, or in a
    caption table row ("A, Plaintiff, v. B, Defendant | PLAINTIFF'S SPECIAL
    INTERROGATORIES, SET ONE") the cell naming the type; the rest is caption."""
    at = 0
    for cell in text.split(" | "):
        if any(w in vocab.norm(cell) for _, words in vocab.TYPES for w in words):
            return at, at + len(cell)
        at += len(cell) + 3
    return 0, len(text)


def _span(paper: Paper, bid: str, text: str) -> tuple[int, int]:
    return title_span(text) if bid in paper.title.ids else (0, len(text))


def bare(name: str) -> str:
    """A party's name without the role before it: "RIVER CO." of "Defendant RIVER CO."."""
    return _ROLE.sub("", name, count=1).strip()


def named_in(paper: Paper, text: Any = None) -> dict[str, tuple[str, int, int]]:
    """Where ``paper`` names a party outside its identification lines: per
    ``PLACES`` key, (block, start, end) of the first such wording."""
    by = {b.id: b.text for b in paper.blocks}
    get = text or by.__getitem__
    regions = {"title": paper.title.ids, "declaration": paper.declaration.ids if paper.declaration else []}
    out: dict[str, tuple[str, int, int]] = {}
    for key, (region, rx, _role) in PLACES.items():
        for bid in regions[region]:
            text = get(bid)
            a, b = _span(paper, bid, text)
            m = rx.search(text[a:b])
            if m:
                out[key] = (bid, a + m.start(1), a + m.end(1))
                break
    return out


def _whole(name: str) -> str:
    """``name`` as a whole name: no letter just before it, no letter or digit just after."""
    return rf"(?<![A-Za-z]){re.escape(name)}(?![A-Za-z0-9])"


def _cased_like(old: str, new: str) -> str:
    return new.upper() if old.isupper() and not new.isupper() else new


class Parties:
    """The frame's party wording and the values' in its place."""

    def __init__(self, ctx: ops._Ctx, parties: Mapping[str, str], named: Mapping[str, str]) -> None:
        self.ctx, self.parties, self.named = ctx, parties, named
        self.lines = ident_lines(ctx.paper)
        self.frame = {ln.role: ln.value for ln in self.lines if ln.role in ("propounding", "responding") and ln.value}
        self.swaps: list[tuple[str, str]] = []

    def party(self, line: IdentLine) -> str:
        new = self.parties.get(str(line.role))
        if not new:
            raise Refused("draft_values", f"the frame names the {line.role} party and the values do not")
        if line.value and line.value != new:
            self.swaps += [(line.value, new), (line.value.upper(), new.upper())]
            if bare(line.value) and bare(line.value) != line.value:
                self.swaps += [(bare(line.value), bare(new)), (bare(line.value).upper(), bare(new).upper())]
        return new

    def places(self, region: str) -> None:
        """Each place in ``region`` the frame names a party (``PLACES``), the
        values' wording; each found again after the one before it is written."""
        for key in [k for k, (r, _rx, _role) in PLACES.items() if r == region]:
            found = named_in(self.ctx.paper, self.ctx.text).get(key)
            if found is None:
                continue
            bid, a, b = found
            text = self.ctx.text(bid)
            old, role = text[a:b], PLACES[key][2]
            new = self.named.get(key)
            if new is None and _ROLE.sub("", old).strip(" ,") == "":
                continue  # only the role ("PLAINTIFF'S"): no party named
            frame = self.frame.get(role, "")
            if new is None and frame and old.casefold() in (frame.casefold(), bare(frame).casefold()):
                new = _cased_like(
                    old,
                    self.parties.get(role, "")
                    if old.casefold() == frame.casefold()
                    else bare(self.parties.get(role, "")),
                )
            if not new:
                raise Refused("draft_party", f"the frame's {key} names {old!r} and the values give no {key}")
            if old.casefold() != new.casefold():
                self.swaps.append((old, new))
            self.ctx.set(bid, text[:a] + new + text[b:])

    def replace(self, text: str) -> str:
        """``text`` with each of the frame's party names, as a whole name
        (any case, a digit before it allowed: "00CV000000DEFENDANT X"), the
        values' party of its role, cased as the frame's was. A name inside
        one of the values' own names is theirs and stays."""
        mine = [w for v in self.parties.values() for w in (v, bare(v)) if w]
        held = [(m.start(), m.end()) for w in mine for m in re.finditer(_whole(w), text, re.I)]
        found: list[tuple[int, int, str]] = []
        for old, new in sorted(self.swaps, key=lambda s: -len(s[0])):
            for m in re.finditer(_whole(old), text, re.I):
                a, b = m.span()
                inside = any(x <= a and b <= y for x, y in held)
                if not inside and not any(a < y and x < b for x, y, _ in found):
                    found.append((a, b, _cased_like(m.group(0), new)))
        for a, b, new in sorted(found, reverse=True):
            text = text[:a] + new + text[b:]
        return text

    def swap(self, bid: str) -> None:
        """Block ``bid`` with the frame's party names replaced (``replace``)."""
        self.ctx.set(bid, self.replace(self.ctx.text(bid)))


__all__ = ["PLACES", "Parties", "bare", "named_in", "title_span"]
