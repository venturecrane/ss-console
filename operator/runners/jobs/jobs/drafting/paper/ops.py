"""The propounded-set revise operations, on the ``Paper`` model (design.md
section 2, slice 3).

Five ops, each ``op(paper, ..., profile=None) -> Revised``: the new paper, the
block edits that make it in the filed file (``write.write``), and lines for
the reply.

* ``define(term, text)``: a definition, placed alphabetically when the set's
  definitions are in that order, else after the last; numbered (and the ones
  after it renumbered) only when they are; its term in capitals in the firm's
  quote marks, comma placement and plural form; every use of the term after
  it put in capitals, inside the other definitions too.
* ``add(items)``: requests after the last, labelled as the last is.
* ``cut(numbers)``: those requests removed; a request that stays and cites one
  holds.
* ``follow_up(n, text)``: a request directly after No. ``n``.
* ``reword(n, text)``: No. ``n``'s words replaced.

Code decides every number (Law 18): the labels and the set's own citations
(``set_items.remap``), the declaration's count wherever it states it, each
reason list carried through the new numbering (``propounded_decl._carry``,
``_compress``), "No."/"Nos." and the verb after a list in the number the list
now has (``propounded_decl._verb``). Where the firm's style profile records a
layout value the op follows it (definitions numbered or not, the quote mark
and comma placement, the plural form, written-out or ranged lists, the noun
before a list); where it records none, or no profile is given, the op copies
the neighbour (the definition or list beside the new one).

Every op re-reads its result with the same detectors: the paper must read,
its declaration must state the count as many times as before, and under a
profile it must still fit the firm's template. Otherwise ``Refused``; the job
holds and nothing is filed. Items Word numbers itself are refused: the number
is not in the text for code to write. Shadow only: nothing live calls this.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

from .. import set_items, sets
from ..counts import STATUTORY_LIMIT
from ..revise import propounded_decl as pdecl, propounded_define as pdef
from ..revise.propounded import Held
from ..revise.propounded_numbers import crosses
from . import decl, read as read_mod, vocab, write
from .model import Definition, Item, Paper, Unread
from .profile import CORE, StyleProfile, Template, check, measure
from .write import Insert, PaperEdit, Remove, SetText

#: The types section 2030.030 / 2033.030 limits to 35 without a declaration.
LIMITED = frozenset({"special_interrogatories", "requests_for_admission"})


class Refused(ValueError):
    """The op would leave a paper code cannot vouch for: held, nothing filed."""

    def __init__(self, code: str, why: str) -> None:
        super().__init__(f"{code}: {why}")
        self.code, self.why = code, why


@dataclass
class Revised:
    paper: Paper
    edits: list[PaperEdit] = field(default_factory=list)
    said: list[str] = field(default_factory=list)


# ---- the profile ------------------------------------------------------------------------------------
def template(profile: StyleProfile | None, paper: Paper) -> Template | None:
    """The firm's template this paper fits: on every core field, then on the
    most fields (the profile's order on a tie)."""
    if profile is None:
        return None
    seen = measure(paper)
    best: Template | None = None
    best_fits = -1
    for t in profile.templates:
        fits, core_ok = 0, True
        for name, obs in seen.items():
            want = t.variants(name)
            if name == "type" or not want:
                continue
            ok = all(any(v == w and type(v) is type(w) for w in want) for v, _ in obs)
            core_ok = core_ok and (ok or name not in CORE)
            fits += ok
        if core_ok and fits > best_fits:
            best, best_fits = t, fits
    return best


def want(tpl: Template | None, name: str) -> str | int | bool | None:
    """The one value the template records for ``name`` ("none" aside, which a
    paper shows on a definition with no plural), or None when it records none
    or several."""
    values = [v for v in (tpl.variants(name) if tpl else []) if v != "none"]
    return values[0] if len(values) == 1 else None


# ---- the context --------------------------------------------------------------------------------------
@dataclass
class _Ctx:
    paper: Paper
    tpl: Template | None
    profile: StyleProfile | None
    texts: dict[str, str] = field(default_factory=dict)
    edits: list[PaperEdit] = field(default_factory=list)
    said: list[str] = field(default_factory=list)
    _next: int = 0

    def __post_init__(self) -> None:
        self.by_id = {b.id: b for b in self.paper.blocks}
        taken = [int(b.id[1:]) for b in self.paper.blocks if re.fullmatch(r"n\d+", b.id)]
        self._next = max(taken, default=0) + 1

    def text(self, bid: str) -> str:
        return self.texts.get(bid, self.by_id[bid].text)

    def set(self, bid: str, text: str) -> None:
        self.texts[bid] = text

    def fresh(self) -> str:
        self._next += 1
        return f"n{self._next - 1}"

    def insert(self, after: str, like: str, text: str) -> str:
        nid = self.fresh()
        self.edits.append(Insert(after, like, text, nid))
        return nid


def _ctx(paper: Paper, profile: StyleProfile | None) -> _Ctx:
    return _Ctx(paper, template(profile, paper), profile)


def _finish(ctx: _Ctx) -> Revised:
    """The edits made, re-read with the paper's own detectors, and held to the
    invariants, the declaration's count mentions and the firm's template."""
    sets_ = [SetText(bid, t) for bid, t in ctx.texts.items() if t != ctx.by_id[bid].text]
    edits = sets_ + ctx.edits
    old = ctx.paper
    new = read_mod.read(write.apply(old.blocks, edits), dict(old.detectors))
    if isinstance(new, Unread):
        raise Refused("revise_unread", f"the revised set does not read ({new.region}: {new.why})")
    if old.declaration and new.declaration:
        a, b = len(old.declaration.count_mentions), len(new.declaration.count_mentions)
        if a != b:
            raise Refused("revise_declaration", f"the declaration stated the count {a} times and would state it {b}")
    if ctx.profile is not None and check(ctx.profile, old) is None:
        miss = check(ctx.profile, new)
        if miss is not None:
            raise Refused("revise_style", f"the revised set departs from the firm's style ({miss.why})")
    return Revised(new, edits, ctx.said)


def _variant(paper: Paper) -> str:
    if paper.type not in set_items.WORDS:
        raise Refused("revise_set_unsupported", f"a {paper.type} paper is not a propounded set these ops revise")
    if paper.detectors.get("items") != "label":
        raise Refused("revise_set_unsupported", "its items are numbered by Word, not in the text code writes")
    return paper.type


def _item(paper: Paper, n: int) -> Item:
    got = next((it for it in paper.items if it.number == n), None)
    if got is None:
        raise Refused("revise_scope_unclear", f"the set has no No. {n}")
    return got


# ---- an item's words --------------------------------------------------------------------------------------
@dataclass(frozen=True)
class _Label:
    prefix: str  # the text before the number ("SPECIAL INTERROGATORY NO. ")
    after: str  # what follows the number on the label ("NO. 4:" -> ":")
    sep: str  # between the label and the words when they share the label's block
    inline: bool


def _label(ctx: _Ctx, it: Item) -> _Label:
    head = ctx.text(it.ids[0])
    m = vocab.LABEL.match(head)
    if m is None:
        raise Refused("revise_set_unsupported", f"No. {it.number}'s label is not in its text")
    rest = head[m.end() :]
    sep = rest[: len(rest) - len(rest.lstrip())]
    return _Label(head[: m.start(2)], head[m.end(2) : m.end()], sep or " ", bool(rest.strip()))


def _relabel(text: str, number: int) -> str:
    m = vocab.LABEL.match(text)
    assert m is not None
    return text[: m.start(2)] + str(number) + text[m.end(2) :]


def _words_of(ctx: _Ctx, it: Item) -> tuple[str, list[str]]:
    """The block the request's words are in, and the item's other blocks after it."""
    if _label(ctx, it).inline:
        return it.ids[0], it.ids[1:]
    if len(it.ids) < 2:
        raise Refused("revise_set_unsupported", f"No. {it.number} has a label and no words")
    return it.ids[1], it.ids[2:]


def _new_item(ctx: _Ctx, like: Item, after: str, number: int, text: str) -> str:
    """A request after block ``after``, laid out as ``like`` is; its last block's id."""
    lab = _label(ctx, like)
    words = " ".join(text.split())
    label = f"{lab.prefix}{number}{lab.after}"
    if lab.inline:
        return ctx.insert(after, like.ids[0], f"{label}{lab.sep}{words}")
    head = ctx.insert(after, like.ids[0], label)
    return ctx.insert(head, _words_of(ctx, like)[0], words)


def _own(paper: Paper, it: Item) -> list[str]:
    """The item's own blocks. The reader gives the last item every block up
    to the closing; when it has more than the item before it, the extra ones
    are the set's own (a production set's time-and-place paragraph), so a new
    request goes before them and a cut of the last request holds."""
    if it is not paper.items[-1] or len(paper.items) < 2:
        return it.ids
    shape = len(paper.items[-2].ids)
    return it.ids[:shape] if len(it.ids) > shape else it.ids


# ---- numbering -----------------------------------------------------------------------------------------
@dataclass
class _Entry:
    old: Item | None = None
    text: str = ""
    like: Item | None = None
    parent: int | None = None  # the old number whose declaration lists a new request joins


def _renumber(ctx: _Ctx, entries: list[_Entry], removed: list[Item]) -> None:
    """The set made as ``entries`` (kept items and new requests, in order):
    labels numbered from the first, citations remapped, the declaration carried."""
    variant = _variant(ctx.paper)
    first = ctx.paper.items[0].number
    numbers: dict[int, int] = {}
    kids: dict[int, list[int]] = {}
    anchor = ""
    for k, e in enumerate(entries):
        n = first + k
        if e.old is not None:
            numbers[e.old.number] = n
            if e.old.number != n:
                ctx.set(e.old.ids[0], _relabel(ctx.text(e.old.ids[0]), n))
            anchor = _own(ctx.paper, e.old)[-1]
        else:
            assert e.like is not None
            anchor = _new_item(ctx, e.like, anchor, n, e.text)
            if e.parent is not None:
                kids.setdefault(e.parent, []).append(n)
    for it in removed:
        ctx.edits.append(Remove(it.ids[0]))
        ctx.edits += [Remove(bid) for bid in it.ids[1:]]
    _remap(ctx, variant, [e.old for e in entries if e.old is not None], numbers)
    _carry_declaration(ctx, variant, len(entries), numbers, kids)
    before = [it.number for it in ctx.paper.items if it.number in numbers]
    note = set_items.Renumbered("", before, [numbers[b] for b in before], {}, [])
    ctx.said += set_items.numbers_note(note, variant)


def _remap(ctx: _Ctx, variant: str, kept: list[Item], numbers: dict[int, int]) -> None:
    """Each kept request's citations of the set's own requests, renumbered."""
    for it in kept:
        for bid in it.ids:
            text, left = set_items.remap(ctx.text(bid), variant, numbers, True)
            if left:
                raise Refused(
                    "revise_scope_unclear",
                    f"No. {it.number} cites No. {left[0]}, which the revision removes or cannot renumber",
                )
            ctx.set(bid, text)


# ---- the declaration -----------------------------------------------------------------------------------------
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


@dataclass
class _Decl:
    ctx: _Ctx
    old: int
    new: int
    numbers: Mapping[int, int]
    kids: Mapping[int, list[int]]
    have: set[int]

    def lists(self) -> list[tuple[str, str]]:
        """(noun, body) of every list in the declaration, as filed."""
        d = self.ctx.paper.declaration
        out: list[tuple[str, str]] = []
        for bid in d.ids if d else []:
            text = self.ctx.by_id[bid].text
            out += [(m.group(1), m.group(2)) for m in _lists(text)]
        return out

    def style_body(self, body: str) -> tuple[str, bool]:
        """A body whose separators show the style the rewritten list takes, and
        whether that style is ranges: the profile's, else this list's own, else
        its neighbours'."""
        style = want(self.ctx.tpl, "declaration.list_style")
        mine = len(decl.expand(body)) > 1
        if style is None and mine:
            return body, bool(decl._RANGE.search(body))
        ranged: dict[bool, list[str]] = {True: [], False: []}
        for _noun, b in self.lists():
            if len(decl.expand(b)) > 1:
                ranged[bool(decl._RANGE.search(b))].append(b)
        if style is None:
            style = "ranges" if ranged[True] and not ranged[False] else "written"
        is_ranged = style == "ranges"
        if (not mine and not is_ranged) or (mine and bool(decl._RANGE.search(body)) == is_ranged):
            return body, is_ranged  # a single number grown, written out, reads "4 and 5"
        return (ranged[is_ranged] or ["1-3" if is_ranged else "1, 2"])[0], is_ranged

    def written(self, nums: list[int], body: str) -> str:
        """``nums`` in the style ``body`` shows; a ranged firm's run of two is a
        range too, since a list written out is not its layout."""
        tmpl, is_ranged = self.style_body(body)
        out = pdecl._compress(nums, tmpl)
        dash = pdecl._RANGE_SEP.search(tmpl)
        if is_ranged and dash and len(nums) == 2 and nums[1] == nums[0] + 1:
            return f"{nums[0]}{dash.group(0)}{nums[1]}"
        return out

    def noun(self, noun: str, one: bool) -> str:
        """The noun before a list that now has one number or several: the
        profile's, else a neighbour list's of that size, else the noun put in
        that number (``propounded_decl._number``)."""
        got = want(self.ctx.tpl, "declaration.list_noun_one" if one else "declaration.list_noun_many")
        if isinstance(got, str):
            return got
        same = [n for n, b in self.lists() if (len(decl.expand(b)) == 1) == one]
        return same[0] if same else pdecl._number(noun, one)

    def list_edit(self, text: str, m: re.Match[str]) -> _EDIT:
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

    def count_edits(self, text: str, skip: list[tuple[int, int]]) -> list[_EDIT]:
        """This set's count, wherever a sentence that is not about earlier
        sets states it, and its words beside it ("forty (40)")."""
        out: list[_EDIT] = []
        if self.old == self.new:
            return out
        for at, sent, prior in decl._sentences(text):
            if prior:
                continue
            for m in re.finditer(rf"(?<![\d.]){self.old}(?!\d|\.\d)", sent):
                a, b = at + m.start(), at + m.end()
                if any(x <= a < y for x, y in skip) or decl._is_limit(sent, m.start(), m.end()):
                    continue
                out.append(self.spelled_edit(text, a, b))
        return out

    def spelled_edit(self, text: str, a: int, b: int) -> _EDIT:
        words = re.search(rf"({re.escape(spelled(self.old))})\s*\($", text[:a], re.I)
        if words and text[b : b + 1] == ")":
            return words.start(1), b, _cased(words.group(1), spelled(self.new)) + text[words.end(1) : a] + str(self.new)
        if pdecl._SPELLED.search(text[max(0, a - 40) : b + 40]):
            raise Refused("revise_declaration", f"the declaration writes this set's count in words beside {self.old}")
        return a, b, str(self.new)

    def block(self, text: str) -> str:
        edits = [self.list_edit(text, m) for m in _lists(text)]
        edits += self.count_edits(text, [(a, b) for a, b, _ in edits])
        for a, b, words in sorted(edits, reverse=True):
            text = text[:a] + words + text[b:]
        return text


def _lists(text: str) -> list[re.Match[str]]:
    return [m for m in decl._LIST.finditer(text) if not decl._NOT_ITEMS.search(text[: m.start()])]


def _carry_declaration(
    ctx: _Ctx, variant: str, new: int, numbers: Mapping[int, int], kids: Mapping[int, list[int]]
) -> None:
    old = len(ctx.paper.items)
    d = ctx.paper.declaration
    if variant in LIMITED and crosses(old, new):
        way = "over" if new > STATUTORY_LIMIT else "under"
        raise Refused("revise_declaration", f"the set goes from {old} to {new}, {way} {STATUTORY_LIMIT}")
    if d is None:
        if variant in LIMITED and new > STATUTORY_LIMIT:
            raise Refused("revise_declaration", f"the set has {new} and no declaration code can read")
        return
    work = _Decl(ctx, old, new, numbers, kids, {it.number for it in ctx.paper.items})
    for bid in d.ids:
        ctx.set(bid, work.block(ctx.text(bid)))
    if old != new:
        ctx.said.append(f"the declaration's count of this set is now {new} (was {old})")


# ---- the ops: requests ---------------------------------------------------------------------------------------
def _kept(paper: Paper) -> list[_Entry]:
    return [_Entry(old=it) for it in paper.items]


def add(paper: Paper, items: list[str], profile: StyleProfile | None = None) -> Revised:
    """``items`` as requests after the set's last, labelled as its last is.
    Each joins every declaration list the last request is in."""
    ctx = _ctx(paper, profile)
    texts = [" ".join(t.split()) for t in items if t.strip()]
    if not texts:
        return Revised(paper)
    last = paper.items[-1]
    entries = _kept(paper) + [_Entry(text=t, like=last, parent=last.number) for t in texts]
    _renumber(ctx, entries, [])
    ctx.said.insert(0, f"added {len(texts)} request(s) after No. {last.number}")
    return _finish(ctx)


def follow_up(paper: Paper, n: int, text: str, profile: StyleProfile | None = None) -> Revised:
    """A request directly after No. ``n``, labelled as it is; it joins every
    declaration list No. ``n`` is in."""
    ctx = _ctx(paper, profile)
    parent = _item(paper, n)
    entries = _kept(paper)
    at = next(k for k, e in enumerate(entries) if e.old is parent)
    entries.insert(at + 1, _Entry(text=" ".join(text.split()), like=parent, parent=n))
    _renumber(ctx, entries, [])
    ctx.said.insert(0, f"added a follow-up after No. {n}")
    return _finish(ctx)


def cut(paper: Paper, numbers: list[int], profile: StyleProfile | None = None) -> Revised:
    """Those requests removed and the rest numbered on; a request that stays
    and cites one holds, as does a declaration list the cut empties."""
    ctx = _ctx(paper, profile)
    gone = [_item(paper, n) for n in sorted(set(numbers))]
    if len(gone) >= len(paper.items):
        raise Refused("revise_scope_unclear", "the cut would remove every request")
    last = paper.items[-1]
    if last in gone and _own(paper, last) != last.ids:
        raise Refused(
            "revise_scope_unclear",
            f"the last request (No. {last.number}) is to be removed and paragraphs follow it that may be the set's own",
        )
    entries = [e for e in _kept(paper) if e.old not in gone]
    _renumber(ctx, entries, gone)
    ctx.said.insert(0, "removed " + ", ".join(f"No. {it.number}" for it in gone))
    return _finish(ctx)


def reword(paper: Paper, n: int, text: str, profile: StyleProfile | None = None) -> Revised:
    """No. ``n``'s words replaced by ``text``: the block its words open in
    (any further paragraph of it is kept as filed)."""
    ctx = _ctx(paper, profile)
    _variant(paper)
    it = _item(paper, n)
    words = " ".join(text.split())
    bid, _rest = _words_of(ctx, it)
    lab = _label(ctx, it)
    ctx.set(bid, f"{lab.prefix}{n}{lab.after}{lab.sep}{words}" if lab.inline else words)
    ctx.said.append(f"reworded No. {n}")
    return _finish(ctx)


# ---- the ops: definitions ------------------------------------------------------------------------------------
@dataclass(frozen=True)
class _DefLayout:
    quote: tuple[str, str]
    punct: str  # "inside", "outside" or "none"
    mark: str  # the comma or period it places
    plural: str  # "or", "paren"
    numbered: bool
    number_sep: str | None  # "1. " -> ". "; None when Word numbers them or they are not numbered


_LEAD_NUMBER = re.compile(r"^\W*?(\d+)([.)]\s*)")


def _def_layout(ctx: _Ctx, defs: list[Definition], near: Definition) -> _DefLayout:
    tpl = ctx.tpl
    mark = want(tpl, "term_quote.mark") or ("curly" if near.quote != '"' else "straight")
    punct = want(tpl, "term_quote.punct") or next((d.punct for d in [near, *defs] if d.punct != "none"), "none")
    plural = want(tpl, "plural_form") or next((d.plural_form for d in [near, *defs] if d.plural_form != "none"), "or")
    numbered = want(tpl, "definitions.numbered")
    numbered = near.number is not None if numbered is None else bool(numbered)
    lead = _LEAD_NUMBER.match(ctx.text(near.ids[0]))
    return _DefLayout(
        quote=("“", "”") if mark == "curly" else ('"', '"'),
        punct=str(punct),
        mark=_punct_mark(ctx, defs),
        plural=str(plural),
        numbered=numbered,
        number_sep=lead.group(2) if numbered and lead else None,
    )


def _punct_mark(ctx: _Ctx, defs: list[Definition]) -> str:
    """The mark the firm puts at its terms: "," unless every one it shows is a period."""
    found = {m for d in defs for m in re.findall(r"[,.](?=[”\"])|(?<=[”\"])[,.]", ctx.text(d.ids[0])[:120])}
    return "." if found == {"."} else ","


def _opening(lay: _DefLayout, term: str) -> str:
    """The quoted term(s) a definition opens with, in the firm's layout."""
    o, c = lay.quote

    def q(word: str, last: bool) -> str:
        if last and lay.punct == "inside":
            return f"{o}{word}{lay.mark}{c}"
        return f"{o}{word}{c}{lay.mark}" if last and lay.punct == "outside" else f"{o}{word}{c}"

    m = re.fullmatch(r"(.*?)\((E?S)\)", term)
    if m is None:
        return q(term, True)
    base = m.group(1).strip()
    if lay.plural == "paren":
        return q(f"{base}({m.group(2)})", True)
    return f"{q(base, False)} or {q(base + m.group(2), True)}"


_OPENING = re.compile(r"^\W*(?:\d+[.)]\s*)?[\"“][^\"”]*[\"”][,.]?\s*(?:or\s+[\"“][^\"”]*[\"”][,.]?\s*)?")


def _body(text: str) -> str:
    """The model's definition with any quoted term it opened with taken off."""
    return _OPENING.sub("", " ".join(text.split()), count=1)


def _at(defs: list[Definition], term: str) -> int:
    keys = [pdef.base(d.term).replace("(", "").casefold() for d in defs]
    if keys != sorted(keys):
        return len(defs)
    order = pdef.base(term).casefold()
    return next((k for k, key in enumerate(keys) if key > order), len(defs))


def _check_numbering(defs: list[Definition]) -> list[int]:
    nums = [d.number for d in defs]
    if len({n is None for n in nums}) > 1:
        raise Refused("revise_define", "some of its definitions are numbered and some not")
    got = [n for n in nums if n is not None]
    if got and got != list(range(got[0], got[0] + len(got))):
        raise Refused("revise_define", "its definitions are not numbered in order")
    return got


def define(
    paper: Paper, term: str, text: str, profile: StyleProfile | None = None, email: str | None = None
) -> Revised:
    """``term`` defined by ``text`` (the model's words, after any quoted term
    it opened with), in the firm's layout; every use of it put in capitals."""
    ctx = _ctx(paper, profile)
    key = " ".join(term.split()).upper()
    defs = paper.definitions
    if not defs:
        raise Refused("revise_define", f'"{key}" was not added: the set has no definitions code can read')
    if email is not None and not pdef.term_ok(key, email):
        raise Refused("revise_define", f'"{key}" is not a word of the email')
    if any(pdef.base(d.term) == pdef.base(key) for d in defs):
        return Revised(paper, [], [f'"{key}" is already defined; left as written'])
    nums = _check_numbering(defs)
    at = _at(defs, key)
    near = defs[min(at, len(defs) - 1)]
    lay = _def_layout(ctx, defs, near)
    _capitalize(ctx, [key], defs)
    number = f"{nums[0] + at if nums else at + 1}{lay.number_sep}" if lay.number_sep else ""
    for d in defs[at:] if lay.number_sep else []:
        ctx.set(d.ids[0], _bump(ctx.text(d.ids[0])))
    words = _caps_text(_body(text), [key], defs)
    after = defs[at - 1].ids[-1] if at else _before(paper, defs[0].ids[0])
    ctx.insert(after, near.ids[0], f"{number}{_opening(lay, key)} {words}")
    ctx.said.append(f'defined "{pdef.base(key)}"')
    return _finish(ctx)


def _bump(text: str) -> str:
    """A definition's own number one higher."""
    m = _LEAD_NUMBER.match(text)
    assert m is not None
    return text[: m.start(1)] + str(int(m.group(1)) + 1) + text[m.end(1) :]


def _before(paper: Paper, bid: str) -> str:
    k = next(i for i, b in enumerate(paper.blocks) if b.id == bid)
    return paper.blocks[k - 1].id


def _others(terms_: list[str], defs: list[Definition]) -> list[str]:
    bases = [pdef.base(t) for t in terms_]
    return [d.term for d in defs if pdef.base(d.term) not in bases and any(w in pdef.base(d.term) for w in bases)]


def _caps_text(text: str, terms_: list[str], defs: list[Definition]) -> str:
    bases = sorted({pdef.base(t) for t in terms_}, key=len, reverse=True)
    others = _others(terms_, defs)
    fn: Callable[[str], str] = lambda seg: pdef._caps(seg, bases, others)  # noqa: E731
    return sets._outside(text, fn)


def _capitalize(ctx: _Ctx, terms_: list[str], defs: list[Definition]) -> None:
    """Every use of ``terms_`` in capitals: the definitions (outside their
    quoted terms), the instructions, the requests and the declaration."""
    p = ctx.paper
    ids = [*p.definitions_region.ids, *p.instructions.ids, *(bid for it in p.items for bid in it.ids)]
    ids += p.declaration.ids if p.declaration else []
    for bid in ids:
        ctx.set(bid, _caps_text(ctx.text(bid), terms_, defs))


# ---- many ops ----------------------------------------------------------------------------------------------------
def run(paper: Paper, ops: list[dict[str, object]], profile: StyleProfile | None = None) -> Revised:
    """Each op in order, on the paper the last left: its edits in order."""
    edits: list[PaperEdit] = []
    said: list[str] = []
    for op in ops:
        got = _one(paper, op, profile)
        paper, edits, said = got.paper, edits + got.edits, said + got.said
    return Revised(paper, edits, said)


def _one(paper: Paper, op: Mapping[str, object], profile: StyleProfile | None) -> Revised:
    kind = op.get("op")
    if kind == "define":
        email = op.get("email")
        return define(paper, str(op["term"]), str(op["text"]), profile, str(email) if email is not None else None)
    if kind == "add":
        items = op.get("items")
        return add(paper, [str(x) for x in items] if isinstance(items, list) else [], profile)
    if kind == "cut":
        nums = op.get("numbers")
        return cut(paper, [int(str(x)) for x in nums] if isinstance(nums, list) else [], profile)
    if kind == "follow_up":
        return follow_up(paper, int(str(op["n"])), str(op["text"]), profile)
    if kind == "reword":
        return reword(paper, int(str(op["n"])), str(op["text"]), profile)
    raise Refused("revise_scope_unclear", f"no op {kind!r}")


__all__ = [
    "LIMITED",
    "Refused",
    "Revised",
    "add",
    "cut",
    "define",
    "follow_up",
    "reword",
    "run",
    "spelled",
    "template",
    "want",
]
