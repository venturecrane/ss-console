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
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Protocol

from ..counts import STATUTORY_LIMIT
from ..revise import propounded_decl as pdecl
from ..revise.propounded import Held
from ..revise.propounded_numbers import crosses
from . import decl, target as tg, vocab
from .model import Block, Paper

#: The types section 2030.030 / 2033.030 limits to 35 without a declaration.
LIMITED = frozenset({"special_interrogatories", "requests_for_admission"})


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

    def want(self, name: str) -> str | int | float | bool | None: ...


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
        nums = decl.expand(carried)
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


# ---- a change made in a filed response document (one path, step 2) ------------------------------
# A firm's change to a filed set of responses is made IN that file: each named
# response's paragraphs rewritten (:func:`build`), the file edited paragraph by
# paragraph (``inplace.edit_content``), and the result proven before the first
# upload (:func:`prove`). Every part no change names is carried byte for byte,
# held to the paper reader's own fingerprints (``fingerprint.of_file``); a
# touched part is held to the mode its asks allow (``target.ASK_KINDS``).


#: The part named for tracked changes in a file whose parts cannot be read.
WHOLE = "the whole file"


@dataclass(frozen=True)
class Filed:
    """A filed response document as the paper reader reads it: its item
    numbers, and the parts holding Word tracked changes not yet accepted."""

    #: None when the paper reader does not read the file (``unread`` says why).
    numbers: tuple[str, ...] | None
    revised: tuple[str, ...] = ()
    unread: str = ""


def read_filed(path: Path) -> Filed:
    """The filed file as a paper. Tracked changes do not stop the read: they
    are named by part, and a change that touches one holds (:func:`prove`). A
    file the paper reader does not read keeps today's proof (the XML unchanged
    beyond the paragraphs rewritten), unless it carries tracked changes: then
    no part can be said to be free of them (``WHOLE``)."""
    from . import blocks as blocks_mod, fingerprint, read as read_mod

    blocks = blocks_mod.read_docx(path)
    rev = {b.id for b in blocks if b.revised}
    got = read_mod.read([replace(b, revised=False) for b in blocks])
    if not isinstance(got, Paper):
        return Filed(None, (WHOLE,) if rev else (), f"{got.region}: {got.why}"[:200])
    parts = [k for k, ids in fingerprint.units(got).items() if rev & set(ids)]
    if rev - {i for ids in fingerprint.units(got).values() for i in ids}:
        parts.append("outside every part")
    return Filed(tuple(it.key for it in got.items), tuple(parts))


def build(doc: tg.Document, bodies: Mapping[str, list[str]], index_edits: Mapping[int, str] | None = None) -> str:
    """The document's markdown with each named response's paragraphs replaced
    by ``bodies[number]`` (its heading's own words stay as filed unless the
    response is headed inline, when the first paragraph is the heading's) and
    each index block in ``index_edits`` rewritten."""
    edits = dict(index_edits or {})
    by = doc.by_number()
    put: dict[int, list[str]] = {}
    drop: set[int] = set()
    for number, new in bodies.items():
        own = by[number].editable
        if not own:
            continue
        put[own[0]] = [b for b in new if b.strip()]
        drop |= set(own[1:])
        if by[number].inline and (not put[own[0]] or not tg.plain(put[own[0]][0])):
            raise ValueError(f"response {number}: an inline heading cannot lose its words")
    out: list[str] = []
    for i, b in enumerate(doc.blocks):
        if i in drop:
            continue
        out += put[i] if i in put else [edits.get(i, b)]
    return "\n\n".join(out) + "\n"


#: ``changed``'s words for a change to a fixed part (caption, front, closing): the job's ``region_change``.
OUTSIDE = "words outside the responses changed"


def _outside(d: tg.Document, skip_index: bool, skip_notes: bool = False) -> list[str]:
    """Every block outside the responses' own words and restated requests."""
    mine = {i for r in d.responses for i in [r.head, *r.body, *r.request]}
    if skip_index and d.index is not None:
        mine |= set(d.index.blocks)
    if skip_notes:
        mine |= set(tg.notes_blocks(d))
    return [tg.plain(x) for i, x in enumerate(d.blocks) if i not in mine]


def _asked(d: tg.Document, r: tg.Response) -> list[str]:
    return [tg.plain(d.blocks[i]) for i in r.request]


def changed(
    before: str, after: str, set_type: str | None, index_ok: bool, notes_ok: bool = False
) -> tuple[list[str], list[str]]:
    """(the responses whose words differ, what outside them differs). ``notes_ok``:
    the notes for the attorney may differ (:func:`notes_edits` wrote them again)."""
    a, b = tg.read(before, set_type), tg.read(after, set_type)
    an, bn = a.by_number(), b.by_number()
    if list(an) != list(bn):
        return sorted(set(an) ^ set(bn)), ["the responses no longer number as filed"]
    diff = [n for n in an if tg.plain(a.text_of(an[n])) != tg.plain(b.text_of(bn[n]))]
    why = []
    if [_asked(a, an[n]) for n in an] != [_asked(b, bn[n]) for n in bn]:
        why.append("a request as restated changed")
    if _outside(a, index_ok, notes_ok) != _outside(b, index_ok, notes_ok):
        why.append(OUTSIDE)
    if not index_ok and a.index_lines() != b.index_lines():
        why.append("the index changed with no index plan")
    return diff, why


def notes_edits(doc: tg.Document, lines: list[str]) -> dict[int, str]:
    """The paper's notes for the attorney written again from the change made:
    ``lines`` (``notes_book.unit_lines``, the job's own notes) under the notes'
    title as filed, then the notes as filed before this revision, word for word.
    Edits for :func:`build`; none when the paper has no notes or nothing changed."""
    at = tg.notes_blocks(doc)
    said = [ln.removeprefix("- ") for ln in lines if ln.strip() and not ln.startswith("#")]
    if not at or not said:
        return {}
    head = doc.blocks[at[0]]
    if len(at) == 1:
        return {at[0]: "\n\n".join([head, *said])}
    return {at[0]: "\n\n".join([head, *said, "Notes as filed before this revision:"])}


@dataclass(frozen=True)
class Firm:
    """The firm's own words a change may add as an objection: its phrase book's
    entries (``rulebook.book``) filled exactly as the makers fill them
    (``book.text`` with ``item``, the response's own word for what it answers,
    ``types.ITEM_WORD``), and its rules' phrases and the stage's written
    sentences (``phrases``). Never a pattern: a slot that took any short run of
    words let "objects to this request and will produce nothing on the ground
    ..." pass as the book's objection (r22, 2026-12-02). No book: nothing may be
    added as an objection."""

    book: Any = None
    phrases: frozenset[str] = frozenset()
    item: str = ""

    def _key(self, sentence: str) -> str | None:
        """The key of the book entry this sentence is, word for word as the
        makers write it; an ``{exhibit}`` slot takes exhibit letters only."""
        from ..rulebook.book import bare, exhibit_pattern

        if self.book is None:
            return None
        want = bare(sentence)
        for k in self.book.entries:
            filled = self.book.text(k, self.item, "{exhibit}")
            if "{exhibit}" in filled:
                if exhibit_pattern(filled).fullmatch(want):
                    return k
            elif bare(filled) == want:
                return k
        return None

    def kind(self, sentence: str) -> str:
        """The book entry's kind for ``sentence``, ``phrase`` for a rule's phrase
        or a sentence the stage wrote, else ""."""
        from ..rulebook.book import bare

        key = self._key(sentence)
        if key:
            return str(self.book.entries[key].kind)
        return "phrase" if bare(sentence) in self.phrases else ""

    def names(self, sentence: str) -> tuple[str, ...]:
        key = self._key(sentence)
        return tuple(self.book.entries[key].names) if key else ()


def _sentences(text: str, firm: Firm) -> list[str]:
    """``text``'s sentences as the makers see them (``rulebook.parts``: a
    transition running into its answer is two), each split at its full stops
    (``revise.sections``) unless the firm's own words span the stop ("Code Civ.
    Proc. Section ...")."""
    from ..revise import sections
    from ..rulebook import parts

    out: list[str] = []
    for _at, piece in parts.sentences(" ".join(tg.plain(text).split())):
        bits = sections.sentences(piece) or [piece]
        i = 0
        while i < len(bits):
            j = next((j for j in range(len(bits), i + 1, -1) if firm.kind(" ".join(bits[i:j]))), i + 1)
            out.append(" ".join(bits[i:j]))
            i = j
    return out


def _bare(s: str) -> str:
    from ..rulebook.book import bare

    return bare(s)


def _role(s: str, firm: Firm) -> str:
    """objection, transition or answer, by the one reader (``rulebook.parts.role``, ``vocab``)."""
    from ..rulebook import parts

    got = parts.role(s, firm.book)[0]
    return got if got in ("objection", "transition") else "answer"


def _carries(t: str, s: str, firm: Firm) -> bool:
    """New sentence ``t`` is old sentence ``s``, or answer sentence ``s`` behind a
    transition lead-in and nothing else (``vocab.LEAD``: "Without waiving that
    objection, <answer>")."""
    if _bare(t) == _bare(s):
        return True
    rest = vocab.lead_rest(t)
    return rest is not None and _role(s, firm) == "answer" and _bare(rest) == _bare(s)


def _added_problem(part: str, added: list[str], firm: Firm, kept: list[str]) -> str:
    """An added sentence outside the part the change asks of, or an objection
    or transition that is not the firm's own words."""
    for t in added:
        role = _role(t, firm)
        if part == "answer" and role == "objection":
            return "a change to the answer would add an objection"
        checked = part == "objections" or (part == "whole" and firm.book is not None)
        if checked and role == "objection" and firm.kind(t) not in ("objection", "phrase"):
            return "a change would add an objection that is not the firm's own words"
        if part != "objections":
            continue
        if role == "transition" and firm.kind(t) != "transition":
            rest = vocab.lead_rest(t)
            if rest is None or _bare(rest) not in {_bare(k) for k in kept}:
                return "a change to the objections would add a transition that is not the firm's own words"
        if role == "answer":
            return "a change to the objections would change a sentence of the answer"
    return ""


def _removed_problem(part: str, removed: list[str], firm: Firm, kept: list[str]) -> str:
    for s in removed:
        role = _role(s, firm)
        if part == "answer" and role == "objection":
            return "a change to the answer would change an objection"
        if part == "objections" and role == "answer":
            return "a change to the objections would change a sentence of the answer"
        if part == "objections" and role == "transition" and vocab.lead_rest(s) is not None:
            if _bare(vocab.lead_rest(s) or "") not in {_bare(k) for k in kept}:
                return "a change to the objections would change a sentence of the answer"
    return ""


def _mode_problem(mode: str, old: str, new: str, part: str = "whole", firm: Firm | None = None) -> str:
    """Why ``new`` breaks what ``mode`` allows of ``old``; "" when it keeps it.
    Sentences are split as the makers split them and compared whole (quotes,
    spacing, case and end punctuation folded), never as substrings; each is an
    objection, a transition or the answer by the one reader (``vocab``).

    ``add`` carries every old sentence: as itself, an answer sentence behind a
    transition lead-in, or an old objection trimmed of the short-form clause of
    the ground being added (``makers.short_clause``, the 2026-11-25 trim) and
    nothing else. ``remove`` writes no sentence the response did not have but
    an answer freed of its lead-in. ``replace`` may rewrite. ``part``
    (``target.PARTS``): what is added or removed is of the objections or never
    is (``answer``); an objection added to the objections is the firm's own
    words (``firm``: its book or its rules' phrases), and nothing else is."""
    from ..rulebook import makers

    firm = firm or Firm()
    a, b = _sentences(old, firm), _sentences(new, firm)
    if mode == "add":
        fresh = [t for t in b if not any(_carries(t, s, firm) for s in a)]
        names = tuple(n for t in fresh for n in firm.names(t))
        trimmed = {_bare(makers.short_clause(s, names)) for s in a if names and _role(s, firm) == "objection"}
        added = [t for t in fresh if _bare(t) not in trimmed]
        for s in a:
            short = _bare(makers.short_clause(s, names)) if names and _role(s, firm) == "objection" else None
            if not any(_carries(t, s, firm) for t in b) and not (short and short in {_bare(t) for t in b}):
                return "a change that only adds would lose words the response had"
        return _added_problem(part, added, firm, b)
    if mode == "remove":
        if any(not any(_carries(s, t, firm) for s in a) for t in b):
            return "a change that only removes would write words the response did not have"
        return _removed_problem(part, [s for s in a if not any(_carries(s, t, firm) for t in b)], firm, b)
    bb, ab = {_bare(t) for t in b}, {_bare(s) for s in a}
    added, removed = [t for t in b if _bare(t) not in ab], [s for s in a if _bare(s) not in bb]
    return _added_problem(part, added, firm, a + b) or _removed_problem(part, removed, firm, b)


def need(kinds: set[str]) -> tuple[str, str]:
    """(mode, part) a response changed by ``kinds`` is held to (``target.ASK_KINDS``):
    one part only when every kind names it, else ``whole``."""
    parts = {tg.ASK_KINDS[k][1] if k in tg.ASK_KINDS else "whole" for k in kinds}
    return tg.mode(kinds), next(iter(parts)) if len(parts) == 1 else "whole"


def _untouched(filed: Path, out: Path, touched: set[str], index_ok: bool, notes_ok: bool = False) -> None:
    """Every part of the paper no change names, byte for byte as filed (the
    notes too, unless :func:`notes_edits` wrote them again: ``notes_ok``)."""
    if notes_ok:
        touched = touched | {"notes"}
    from ..revise import set_units as su
    from . import fingerprint

    before, after = fingerprint.of_file(filed), fingerprint.of_file(out)
    if before is None:  # the paper reader does not read it: the XML proof stands alone
        return
    if after is None:
        raise su.Refused("revise_layout_lost", "the revised file no longer reads as the same paper")
    for part, sha in before.items():
        if part in touched or (index_ok and part == "index") or after.get(part) == sha:
            continue
        if part in after and not part[:1].isdigit():
            raise tg.held("region_change", f"the change would alter the {part}, a part no change asks for")
        raise su.Refused("revise_layout_lost", f"part {part} would change with no change naming it")


def prove(
    base_md: str,
    filed: Path,
    new_md: str,
    out: Path,
    allowed: set[str],
    *,
    index_ok: bool,
    cls: str,
    fmt: dict[str, Any] | None,
    set_type: str | None = None,
    modes: Mapping[str, tuple[str, str]] | None = None,
    revised: tuple[str, ...] = (),
    notes_ok: bool = False,
    firm: Firm | None = None,
) -> dict[str, Any]:
    """``new_md`` made in the filed file at ``out``, proven before any upload:
    the XML unchanged beyond the paragraphs rewritten; the responses numbered
    as before and the requests restated as filed; the responses whose words
    changed a subset of ``allowed``, each within its (mode, part) (``modes``, :func:`need`); every
    other part's fingerprint as filed, but for the notes when ``notes_ok``; no
    part with tracked changes touched (``revised``); and no kind of format
    finding the filed file did not have. ``Refused`` or the job's hold
    (``target.held``) when not: a fixed part's words changed is ``region_change``."""
    from ..revise import set_units as su

    rec: dict[str, Any] = {"changed": [], "out": None}
    if new_md == base_md:
        return rec
    numbers, outside = changed(base_md, new_md, set_type, index_ok, notes_ok)
    if outside == [OUTSIDE] and set(numbers) <= allowed:
        raise tg.held("region_change", "the change would alter words of a part no change asks for (front, closing)")
    if outside or not set(numbers) <= allowed:
        raise su.Refused(
            "revise_layout_lost", f"{'; '.join(outside) or 'responses no change names changed'} ({numbers})"[:300]
        )
    hit = [p for p in revised if p in numbers or (index_ok and p == "index") or p == WHOLE]
    if hit:
        raise tg.held("unread", f"part(s) {', '.join(hit)} carry Word tracked changes not yet accepted or rejected")
    a, b = tg.read(base_md, set_type), tg.read(new_md, set_type)
    an, bn = a.by_number(), b.by_number()
    for n in numbers:
        mode, part = (modes or {}).get(n, ("replace", "whole"))
        why = _mode_problem(mode, a.text_of(an[n]), b.text_of(bn[n]), part, firm)
        if why:
            raise su.Refused("revise_layout_lost", f"response {n}: {why}")
    ed, diffs = su.edit_file(filed, new_md, out)
    if diffs:
        raise su.Refused("revise_layout_lost", "the revision changes what no change names: " + "; ".join(diffs)[:300])
    _untouched(filed, out, set(numbers), index_ok, notes_ok)
    if fmt is not None:
        new = su.new_findings(filed, out, cls, fmt)
        if new:
            raise su.Refused("format_check", "the revision brings in: " + "; ".join(new)[:300])
    rec.update(changed=numbers, out=str(out), touched=len(ed.touched), added=len(ed.added), removed=ed.removed)
    return rec
