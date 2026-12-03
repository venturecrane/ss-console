"""The propounded-set revise operations, on the ``Paper`` model (design.md
section 2, slice 3).

Five ops, each ``op(paper, ..., profile=None) -> Revised``: the new paper, the
block edits that make it in the filed file (``write.write``), and lines for
the reply.

* ``define(term, text)``: a definition, placed directly before the first
  definition whose text uses the term (defined before first use), else
  alphabetically when the set's definitions are in that order, else after the
  last; numbered (and the ones after it renumbered) only when they are; its
  term in capitals in the quote marks, comma placement, plural form and plural
  join ("X" or "XS", "X" and "XS") most of the set's definitions show; every
  use of the term put in capitals, inside the other definitions too.
  ``define(term, text, sense=True)``: a further sense of a term the set
  already defines, its own paragraph directly after that definition.
* ``add(items)``: requests after the last, labelled as the last is.
* ``cut(numbers)``: those requests removed; a request that stays and cites one
  holds.
* ``follow_up(n, text)``: a request directly after No. ``n``.
* ``reword(n, text)``: No. ``n``'s words replaced.

Code decides every number (Law 18): the labels and the set's own citations
(``set_items.remap``), and through ``carry.py`` the declaration's count
wherever it states it, each reason list carried through the new numbering,
"No."/"Nos." and the verb after a list in the number the list now has, and
the same counts and item-number lists on the notes page for the attorney
(whose sentences are left as written and reported so).

A filed set was approved by filing, so its own measured layout (``own``) is
the template every op holds it to: each value the set shows, the result keeps.
The firm's style profile fills only what the set shows nothing of; with no
profile, the op copies the neighbour (the definition or list beside the new
one). ``read_filed`` reads a filed set with the firm's detectors but never
holds it to the firm's style.

Every op re-reads its result with the same detectors: the paper must read,
its declaration must state the count as many times as before, and every
layout value must be one the set showed (or, for a value it never showed, the
firm's template records). Otherwise ``Refused``; the job holds and nothing is
filed. Items Word numbers itself are refused: the number is not in the text
for code to write. A seat's set revision calls this under
``logic_in_code.paper_revise`` (``revise/propounded_paper.py``).
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field, replace

from .. import set_items, sets
from ..revise import propounded_define as pdef
from . import read as read_mod, vocab, write
from .carry import LIMITED, Refused, carry, spelled
from .model import Block, Definition, Item, Paper, Unread
from .profile import CORE, StyleProfile, Template, Value, measure
from .write import Insert, PaperEdit, Remove, SetText


@dataclass
class Revised:
    paper: Paper
    edits: list[PaperEdit] = field(default_factory=list)
    said: list[str] = field(default_factory=list)


# ---- the layout: the set's own, the firm's where the set shows none ---------------------------------
def _has(values: list[Value], v: Value) -> bool:
    return any(v == w and type(v) is type(w) for w in values)


def template(profile: StyleProfile | None, paper: Paper) -> Template | None:
    """The firm's template nearest this paper: one it fits on every core
    field if there is one, then the most fields (the profile's order on a
    tie). A filed set may fit none (it was approved by filing); the nearest
    still fills what the set does not show."""
    if profile is None:
        return None
    seen = measure(paper)
    best: tuple[bool, int] | None = None
    out: Template | None = None
    for t in profile.templates:
        fits, core_ok = 0, True
        for name, obs in seen.items():
            got = t.variants(name)
            if name == "type" or not got:
                continue
            ok = all(_has(got, v) for v, _ in obs)
            core_ok = core_ok and (ok or name not in CORE)
            fits += ok
        if best is None or (core_ok, fits) > best:
            best, out = (core_ok, fits), t
    return out


def read_filed(blocks: list[Block], profile: StyleProfile | None = None) -> Paper | Unread:
    """A filed set read for revising: with the firm's detectors when a profile
    is given, but never held to its style. Filing approved the set's own
    layout; the ops hold the revision to that (``own``). An unfinished set
    (``read.unfinished``) is never revised."""
    stop = read_mod.unfinished(blocks)
    if stop is not None:
        return stop
    titles = profile.detectors.get("title", []) if profile else []
    items = profile.detectors.get("items", []) if profile else []
    for pin in ({"title": t, "items": i} for t in titles for i in items):
        got = read_mod.read(blocks, pin)
        if isinstance(got, Paper):
            return got
    return read_mod.read(blocks)


def own(paper: Paper) -> Template:
    """The set's own measured layout as a template: what every op holds it to."""
    t = Template("own", 1)
    for name, obs in measure(paper).items():
        t.values[name] = []
        for v, _ in obs:
            if not _has(t.values[name], v):
                t.values[name].append(v)
    return t


def want(tpl: Template | None, name: str) -> Value | None:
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
        self.by_id: dict[str, Block] = {b.id: b for b in self.paper.blocks}
        self.own = own(self.paper)
        taken = [int(b.id[1:]) for b in self.paper.blocks if re.fullmatch(r"n\d+", b.id)]
        self._next = max(taken, default=0) + 1

    def want(self, name: str) -> Value | None:
        """The set's own value for ``name``; None when it shows several (the
        caller takes the set's majority); the firm's only when it shows none."""
        mine = [v for v in self.own.variants(name) if v != "none"]
        if mine:
            return mine[0] if len(mine) == 1 else None
        return want(self.tpl, name)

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


def _keeps_layout(ctx: _Ctx, new: Paper) -> None:
    """The revised set keeps every layout value the filed set shows; a value
    it never showed must be one the firm's template records, when it has one."""
    for name, obs in measure(new).items():
        allowed = ctx.own.variants(name) or (ctx.tpl.variants(name) if ctx.tpl else [])
        bad = next((v for v, _ in obs if allowed and not _has(allowed, v)), None)
        if bad is not None:
            shown = ", ".join(str(v) for v in allowed)
            raise Refused("revise_style", f"{name} would be {bad}; the set shows {shown}")


def _finish(ctx: _Ctx) -> Revised:
    """The edits made, re-read with the paper's own detectors, and held to the
    invariants, the declaration's count mentions and the set's own layout."""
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
    _keeps_layout(ctx, new)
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
    carry(ctx, variant, len(entries), numbers, kids)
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
    join: str  # the word between the two forms of an "or" plural: "or", "and"
    numbered: bool
    number_sep: str | None  # "1. " -> ". "; None when Word numbers them or they are not numbered


_LEAD_NUMBER = re.compile(r"^\W*?(\d+)([.)]\s*)")


def _most(values: list[str], default: str) -> str:
    """The value most of the set's definitions show; the first seen on a tie."""
    return Counter(values).most_common(1)[0][0] if values else default


def _def_layout(ctx: _Ctx, defs: list[Definition], near: Definition) -> _DefLayout:
    """The new definition's layout: what most of the set's own definitions
    show, so one odd definition never decides it; the firm's profile only
    for what the set shows nothing of."""
    marks = ["curly" if d.quote != '"' else "straight" for d in defs]
    single = [d.punct for d in defs if d.plural_form != "or"] or [d.punct for d in defs]
    plurals = [d.plural_form for d in defs if d.plural_form != "none"]
    joins = [d.plural_join for d in defs if d.plural_join]
    numbered = ctx.want("definitions.numbered")
    numbered = near.number is not None if numbered is None else bool(numbered)
    lead = _LEAD_NUMBER.match(ctx.text(near.ids[0]))
    return _DefLayout(
        quote=("“", "”") if _most(marks, str(ctx.want("term_quote.mark") or "straight")) == "curly" else ('"', '"'),
        punct=_most(single, "none"),
        mark=_punct_mark(ctx, defs),
        plural=_most(plurals, str(ctx.want("plural_form") or "or")),
        join=_most(joins, str(ctx.want("plural_join") or "or")),
        numbered=numbered,
        number_sep=lead.group(2) if numbered and lead else None,
    )


def _punct_mark(ctx: _Ctx, defs: list[Definition]) -> str:
    """The mark most of the set's terms carry, "," or "."."""
    found = [m for d in defs for m in re.findall(r"[,.](?=[”\"])|(?<=[”\"])[,.]", ctx.text(d.ids[0])[:120])]
    return _most(found, ",")


def _opening(lay: _DefLayout, term: str) -> str:
    """The quoted term(s) a definition opens with, in the set's layout."""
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
    return f"{q(base, False)} {lay.join} {q(base + m.group(2), True)}"


_OPENING = re.compile(r"^\W*(?:\d+[.)]\s*)?[\"“][^\"”]*[\"”][,.]?\s*(?:(?:or|and)\s+[\"“][^\"”]*[\"”][,.]?\s*)?")


def _body(text: str, term: str = "") -> str:
    """The model's definition with any quoted term it opened with taken off,
    or the bare term ("IDENTIFY, when used ...") when ``term`` is given."""
    out = _OPENING.sub("", " ".join(text.split()), count=1)
    if term:
        out = re.sub(rf"(?i)^{re.escape(pdef.base(term))}\s*,?\s*", "", out, count=1)
    return out


def _at(ctx: _Ctx, defs: list[Definition], term: str) -> int:
    """Where a new definition goes (``propounded_define.place``, the markdown
    writer's rule too). A further sense that uses it gets it directly before
    that sense, as the firm's hand versions place it (DOCUMENT between
    IDENTIFY and IDENTIFY's document sense)."""
    texts = [_OPENING.sub("", " ".join(ctx.by_id[i].text for i in _own_ids(ctx, d)), count=1) for d in defs]
    return pdef.place(term, [(d.term, t) for d, t in zip(defs, texts, strict=True)])


def _check_numbering(defs: list[Definition]) -> list[int]:
    nums = [d.number for d in defs]
    if len({n is None for n in nums}) > 1:
        raise Refused("revise_define", "some of its definitions are numbered and some not")
    got = [n for n in nums if n is not None]
    if got and got != list(range(got[0], got[0] + len(got))):
        raise Refused("revise_define", "its definitions are not numbered in order")
    return got


def define(
    paper: Paper,
    term: str,
    text: str,
    profile: StyleProfile | None = None,
    email: str | None = None,
    sense: bool = False,
) -> Revised:
    """``term`` defined by ``text`` (the model's words, after any quoted term
    it opened with), in the set's layout; every use of it put in capitals.
    ``sense``: a further sense of a term the set already defines ("IDENTIFY,
    when used in reference to a DOCUMENT, means ..."), a paragraph of its own
    directly after that term's definition."""
    ctx = _ctx(paper, profile)
    key = " ".join(term.split()).upper()
    defs = paper.definitions
    if not defs:
        raise Refused("revise_define", f'"{key}" was not added: the set has no definitions code can read')
    if email is not None and not pdef.term_ok(key, email):
        raise Refused("revise_define", f'"{key}" is not a word of the email')
    have = next((k for k, d in enumerate(defs) if pdef.base(d.term) == pdef.base(key)), None)
    if have is not None and not sense:
        return Revised(paper, [], [f'"{key}" is already defined; left as written'])
    nums = _check_numbering(defs)
    at = have + 1 if have is not None else _at(ctx, defs, key)
    near = defs[have if have is not None else min(at, len(defs) - 1)]
    lay = _def_layout(ctx, defs, near)
    if have is None:
        _capitalize(ctx, [key], defs)
    number = f"{nums[0] + at if nums else at + 1}{lay.number_sep}" if lay.number_sep else ""
    for d in defs[at:] if lay.number_sep else []:
        ctx.set(d.ids[0], _bump(ctx.text(d.ids[0])))
    if have is not None:
        lay = _like(lay, defs[have])
        opening, words = _opening(lay, pdef.base(defs[have].term)), _body(text, key)
    else:
        opening, words = _opening(lay, key), _caps_text(_body(text), [key], defs)
    after = _own_ids(ctx, defs[at - 1])[-1] if at else _before(paper, defs[0].ids[0])
    ctx.insert(after, near.ids[0], f"{number}{opening} {words}")
    ctx.said.append(f'added a sense of "{pdef.base(key)}"' if have is not None else f'defined "{pdef.base(key)}"')
    return _finish(ctx)


def _like(lay: _DefLayout, d: Definition) -> _DefLayout:
    """``lay`` with the quote mark and comma placement of ``d``'s own opening:
    a further sense of a term opens as its first sense does."""
    quote = ("“", "”") if d.quote != '"' else ('"', '"')
    return replace(lay, quote=quote, punct=d.punct if d.punct != "none" else lay.punct)


def _heading(b: Block) -> bool:
    """A section heading the reader folded into the definition before it
    ("SPECIAL INTERROGATORIES"): a known section's name in any case, numbered
    or not ("Instructions", "II. INSTRUCTIONS"), else, unless it is a lettered
    or numbered part of the definition ("B. THE ADDRESS"), bold or a heading
    style. A plain capitals line is the definition's own. The markdown
    writer's same test (``propounded_define._title``)."""
    t = b.text.strip()
    if pdef.section_line(t):
        return True
    if pdef.part_line(t):
        return False
    return b.bold or b.style.lower().startswith("heading")  # ``caps`` is any capitals text, never a title alone


def _own_ids(ctx: _Ctx, d: Definition) -> list[str]:
    """``d``'s own paragraphs: its blocks up to the first heading the reader
    folded in after them. What follows that heading is another section
    ("DEFINITIONS AND INSTRUCTIONS NOTE" and its text), never the definition."""
    mine, order = set(d.ids), [b.id for b in ctx.paper.blocks]
    out: list[str] = []
    for bid in order[order.index(d.ids[0]) :]:
        if bid not in mine or (out and _heading(ctx.by_id[bid])):
            break  # a title the reader kept out of the definition still ends it
        out.append(bid)
    return out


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

    def fn(seg: str) -> str:
        return pdef._caps(seg, bases, others)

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
    """Each op in order, on the paper the last left: its edits in order. The
    definitions are placed once every op is known: a term a later definition
    uses is defined after that one is added, so it lands before its first use."""
    edits: list[PaperEdit] = []
    said: list[str] = []
    for op in _defines_ordered(ops):
        got = _one(paper, op, profile)
        paper, edits, said = got.paper, edits + got.edits, said + got.said
    return Revised(paper, edits, said)


def _defines_ordered(ops: list[dict[str, object]]) -> list[dict[str, object]]:
    """``ops`` with the define ops, in their own slots, ordered so that one
    whose term another define's text uses runs after it (the order given when
    neither uses the other's)."""
    slots = [k for k, op in enumerate(ops) if op.get("op") == "define"]
    left = [ops[k] for k in slots]
    done: list[dict[str, object]] = []

    def used(op: dict[str, object]) -> bool:
        # the words the capitals step writes as this term (``propounded_define._caps``)
        pat = pdef._pattern(" ".join(str(op.get("term", "")).split()).upper(), re.I)
        return any(o is not op and pat.search(str(o.get("text", ""))) for o in left)

    while left:
        nxt = next((op for op in left if not used(op)), left[0])
        done.append(nxt)
        left.remove(nxt)
    out = list(ops)
    for k, op in zip(slots, done, strict=True):
        out[k] = op
    return out


def _one(paper: Paper, op: Mapping[str, object], profile: StyleProfile | None) -> Revised:
    kind = op.get("op")
    if kind == "define":
        email = op.get("email")
        mail = str(email) if email is not None else None
        return define(paper, str(op["term"]), str(op["text"]), profile, mail, sense=bool(op.get("sense")))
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
