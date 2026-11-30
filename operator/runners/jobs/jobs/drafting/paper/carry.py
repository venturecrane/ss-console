"""A revised set's numbers carried through its declaration and its notes for
the attorney (``ops.py`` holds the ops that call this).

Every count of this set and every list of its item numbers is rewritten to
the new numbering: each list expanded, each kept item mapped to its new
number, a removed item dropped, a new request added to every list its parent
is in (``propounded_decl._carry``), then written again in the list's style
(written out or ranges: the set's own, else the firm's profile, else the
neighbouring list), with "No."/"Nos." and the verb after it in the number the
list now has (``propounded_decl._number``, ``_verb``).

The declaration's count is rewritten wherever a sentence that is not about
earlier sets states it, and its words beside it ("forty (40)"). The notes
page is the attorney's and its sentences are never reworded: only a count of
this set's requests ("40 special interrogatories") and its item-number lists
move, so they do not point at the wrong requests.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol

from ..counts import STATUTORY_LIMIT
from ..revise import propounded_decl as pdecl
from ..revise.propounded import Held
from ..revise.propounded_numbers import crosses
from . import catalog, decl
from .model import Block, Paper

#: The types section 2030.030 / 2033.030 limits to 35 without a declaration:
#: the PI catalog's (``catalog.py``), their one home.
LIMITED = catalog.LIMITED


class Refused(ValueError):
    """The op would leave a paper code cannot vouch for: held, nothing filed."""

    def __init__(self, code: str, why: str) -> None:
        super().__init__(f"{code}: {why}")
        self.code, self.why = code, why


class Doc(Protocol):
    """What the carry reads and writes: ``ops._Ctx``."""

    paper: Paper
    by_id: dict[str, Block]
    said: list[str]

    def text(self, bid: str) -> str: ...

    def set(self, bid: str, text: str) -> None: ...

    def want(self, name: str) -> str | int | bool | None: ...


_ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
_ONES += "seventeen eighteen nineteen"
_TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()


def spelled(n: int) -> str:
    """``n`` (0 to 199) in words, as a declaration writes it: "forty-one"."""
    ones = _ONES.split()
    if n >= 100:
        return "one hundred" + (f" {spelled(n - 100)}" if n > 100 else "")
    if n < 20:
        return ones[n]
    return _TENS[n // 10] + (f"-{ones[n % 10]}" if n % 10 else "")


def _cased(like: str, words: str) -> str:
    if like.isupper():
        return words.upper()
    return words[0].upper() + words[1:] if like[:1].isupper() else words


_EDIT = tuple[int, int, str]
#: The set's noun or its short form after a count on the notes page: "68
#: interrogatories", "these 68 special interrogatories", "12 requests for admission", "68 items".
_NOUN = r"\s+(?:[A-Za-z]+\s+){0,2}?(?:interrogator(?:y|ies)|requests?|admissions?|items?)\b"


def lists(text: str) -> list[re.Match[str]]:
    return [m for m in decl._LIST.finditer(text) if not decl._NOT_ITEMS.search(text[: m.start()])]


@dataclass
class Carry:
    ctx: Doc
    old: int
    new: int
    numbers: Mapping[int, int]
    kids: Mapping[int, list[int]]
    have: set[int]
    #: Rewrite only a count beside the set's noun or its short form ("40
    #: special interrogatories", "40 interrogatories"): the notes page, whose
    #: other numbers are the attorney's.
    strict: bool = False

    def lists(self, notes: bool = False) -> list[tuple[str, str]]:
        """(noun, body) of every list in the declaration (or the notes page), as filed."""
        d = self.ctx.paper.declaration
        ids = self.ctx.paper.notes.ids if notes else d.ids if d else []
        out: list[tuple[str, str]] = []
        for bid in ids:
            out += [(m.group(1), m.group(2)) for m in lists(self.ctx.by_id[bid].text)]
        return out

    def joined_like(self) -> str | None:
        """A list of several numbers written out on this page (the notes page
        first when carrying it, then the declaration): how the set joins one."""
        pages = [True, False] if self.strict else [False]
        for b in (b for notes in pages for _n, b in self.lists(notes)):
            if len(decl.expand(b)) > 2 and not decl._RANGE.search(b):
                return b
        return None

    def style_body(self, body: str) -> tuple[str, bool]:
        """A body whose separators show the style the rewritten list takes, and
        whether that style is ranges: this list's own, else the set's (or
        the firm's) recorded style, else its neighbours'."""
        style = self.ctx.want("declaration.list_style")
        mine = len(decl.expand(body)) > 1
        if mine:
            return body, bool(decl._RANGE.search(body))
        ranged: dict[bool, list[str]] = {True: [], False: []}
        for _noun, b in self.lists():
            if len(decl.expand(b)) > 1:
                ranged[bool(decl._RANGE.search(b))].append(b)
        if style is None:
            style = "ranges" if ranged[True] and not ranged[False] else "written"
        if style != "ranges":
            return body, False  # a single number grown, written out, reads "4 and 5"
        return (ranged[True] or ["1-3"])[0], True

    def written(self, nums: list[int], body: str) -> str:
        """``nums`` in the style ``body`` shows; a ranged set's run of two is a
        range too, since a list written out is not its layout."""
        tmpl, is_ranged = self.style_body(body)
        like = self.joined_like() if len(decl.expand(body)) == 1 and len(nums) > 2 else None
        if like is not None and not is_ranged:
            tmpl = like  # one number become three or more joins as the set's other lists do: "17, 18, 19"
        out = pdecl._compress(nums, tmpl)
        dash = pdecl._RANGE_SEP.search(tmpl)
        if is_ranged and dash and len(nums) == 2 and nums[1] == nums[0] + 1:
            return f"{nums[0]}{dash.group(0)}{nums[1]}"
        return out

    def noun(self, noun: str, one: bool) -> str:
        """The noun before a list that now has one number or several: the
        set's (or firm's) recorded noun, else a neighbour list's of that size,
        else the noun put in that number (``propounded_decl._number``)."""
        got = self.ctx.want("declaration.list_noun_one" if one else "declaration.list_noun_many")
        if isinstance(got, str):
            return got
        same = [n for n, b in self.lists() if (len(decl.expand(b)) == 1) == one]
        return same[0] if same else pdecl._number(noun, one)

    def list_edit(self, text: str, m: re.Match[str]) -> _EDIT:
        if self.strict and not set(decl.expand(m.group(2))) <= self.have:
            return m.start(2), m.end(2), m.group(2)  # a note's number of something else: the attorney's
        try:
            carried = pdecl._carry(m.group(2), self.numbers, self.kids, self.have)
        except Held as h:
            raise Refused(h.code, h.why) from h
        return self.put(text, m, decl.expand(carried))

    def put(self, text: str, m: re.Match[str], nums: list[int]) -> _EDIT:
        """The list ``m`` written as ``nums``: in the list style, the noun
        before it and the verb after it in the number it now has."""
        was, now = len(decl.expand(m.group(2))) == 1, len(nums) == 1
        body = self.written(nums, m.group(2))
        if was == now:
            return m.start(2), m.end(2), body
        out = self.noun(m.group(1), now) + text[m.end(1) : m.start(2)] + body
        v = pdecl._VERB.match(text, m.end(2))
        verb = pdecl._verb(v.group(1), now) if v else None
        if v is None or verb is None:
            return m.start(1), m.end(2), out
        return m.start(1), v.end(1), out + text[m.end(2) : v.start(1)] + verb

    def _counted(self, sent: str) -> list[tuple[int, int]]:
        """Where ``sent`` states this set's count."""
        if self.strict:
            return [(m.start(), m.end()) for m in re.finditer(rf"(?<![\d.]){self.old}(?=\)?{_NOUN})", sent)]
        found = re.finditer(rf"(?<![\d.]){self.old}(?!\d|\.\d)", sent)
        return [(m.start(), m.end()) for m in found if not decl._is_limit(sent, m.start(), m.end())]

    def count_edits(self, text: str, skip: list[tuple[int, int]]) -> list[_EDIT]:
        """This set's count, wherever a sentence that is not about earlier
        sets states it, and its words beside it ("forty (40)")."""
        out: list[_EDIT] = []
        if self.old == self.new:
            return out
        for at, sent, prior in decl._sentences(text):
            if prior and not self.strict:  # on the notes page "we served these 68 interrogatories" is this set
                continue
            for a, b in self._counted(sent):
                if not any(x <= at + a < y for x, y in skip):
                    out.append(self.spelled_edit(text, at + a, at + b))
        return out

    def spelled_edit(self, text: str, a: int, b: int) -> _EDIT:
        words = re.search(rf"({re.escape(spelled(self.old))})\s*\($", text[:a], re.I)
        if words and text[b : b + 1] == ")":
            return words.start(1), b, _cased(words.group(1), spelled(self.new)) + text[words.end(1) : a] + str(self.new)
        if pdecl._SPELLED.search(text[max(0, a - 40) : b + 40]):
            raise Refused("revise_declaration", f"this set's count is written in words beside {self.old}")
        return a, b, str(self.new)

    def block(self, text: str) -> str:
        edits = [self.list_edit(text, m) for m in lists(text)]
        edits += self.count_edits(text, [(a, b) for a, b, _ in edits])
        for a, b, words in sorted(edits, reverse=True):
            text = text[:a] + words + text[b:]
        return text


def carry(ctx: Doc, variant: str, new: int, numbers: Mapping[int, int], kids: Mapping[int, list[int]]) -> None:
    """The declaration and the notes page carried to ``new`` requests, numbered by ``numbers``."""
    old = len(ctx.paper.items)
    d = ctx.paper.declaration
    if variant in LIMITED and crosses(old, new):
        way = "over" if new > STATUTORY_LIMIT else "under"
        raise Refused("revise_declaration", f"the set goes from {old} to {new}, {way} {STATUTORY_LIMIT}")
    if d is None and variant in LIMITED and new > STATUTORY_LIMIT:
        raise Refused("revise_declaration", f"the set has {new} and no declaration code can read")
    have = {it.number for it in ctx.paper.items}
    work = Carry(ctx, old, new, numbers, kids, have)
    for bid in d.ids if d else []:
        ctx.set(bid, work.block(ctx.text(bid)))
    if d is not None and old != new:
        ctx.said.append(f"the declaration's count of this set is now {new} (was {old})")
    _notes(ctx, Carry(ctx, old, new, numbers, kids, have, strict=True))


def _notes(ctx: Doc, work: Carry) -> None:
    ids = ctx.paper.notes.ids
    moved = False
    for bid in ids:
        was = ctx.text(bid)
        ctx.set(bid, work.block(was))
        moved = moved or ctx.text(bid) != was
    if ids:
        head = "the notes for the attorney: its item numbers and count follow the new numbering; " if moved else (
            "the notes for the attorney: "
        )  # fmt: skip
        ctx.said.append(head + "its sentences were not changed and may need your review")
