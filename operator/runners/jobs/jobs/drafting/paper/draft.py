"""A first-draft propounded set, built in the firm's own filed set (design.md
sections 2 and 4, slice 5).

    new_set(type, frame_docx, profile, values) -> Drafted

The frame is one of the firm's filed sets of the type. Its caption, title
block, front (preliminary statement, instructions, the definitions' title and
introduction), closing and signature stay the firm's XML; the draft replaces
the definitions and the requests and writes the matter's facts:

* the identification lines (propounding party, responding party, set number),
  the set number in the title, and the frame's party wording wherever the
  title, front or declaration repeats it;
* the definitions, each a clone of the frame's first, laid out as the frame's
  own definitions are (``ops._def_layout``: what most of them show, numbered
  or not, the quote marks, where the comma sits, the plural form and the word
  joining its two forms), the profile's template filling only what the frame
  shows nothing of; each term defined before the first definition that uses
  it (a repeated term is a further sense, directly after its first); every
  defined term put in capitals in the requests and the other definitions;
* the requests, numbered by code from ``first`` and labelled as the frame's
  first is (``ops._new_item``); a paragraph of the set's own after the last
  request (a production set's time and place) stays;
* the declaration for additional discovery, only when the catalog says the
  type is limited and the set is over 35 to that party (``Recipe.
  needs_declaration``): the frame's declaration with this set's count wherever
  it states it, each reason list holding the numbers the values give, written
  in the firm's list style with "No."/"Nos." and the verb in agreement. A
  frame with a declaration the draft does not need loses it; a draft that
  needs one from a frame without one holds, since its wording is the firm's
  and is never written here. Notes for the attorney are the frame's and go.

``values``::

    {"parties": {"propounding": "...", "responding": "..."}, "set_number": 1,
     "first": 1, "definitions": [{"term": "VEHICLE(S)", "text": "means ...",
     "plural": null}], "items": ["...", "first paragraph\\nsecond"],
     "declaration": {"reasons": [{"reason": "A", "numbers": [1, 2]}],
                     "prior": [12, 12], "prior_propounded": 0}}

The frame is read as a filed set (``ops.read_filed``: the firm's detectors,
never held to its style, since filing approved it). The edits go through the
in-place writer (``write.write``) and its proof. Every result is re-read with
``read()`` under the profile's detectors and must be the set asked for (its
type, its numbers, its terms, a declaration exactly when one is needed), must
keep every layout value the frame shows (a value the frame never shows must be
one the firm's template records), and, when the frame fits the firm's style
profile, must fit it too; otherwise ``Refused``: the job holds and nothing is
filed. Shadow only: nothing on a seat calls this.
"""

from __future__ import annotations

import io
import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .. import sets
from ..revise import propounded_define as pdef
from . import blocks as blocks_mod, carry, catalog, decl, ops, vocab, write
from .model import Paper, ReasonList, Unread
from .profile import StyleProfile, check, measure
from .write import PaperEdit, Remove, SetText, Written

Refused = carry.Refused
_ROLES = {"PROPOUNDING PARTY": "propounding", "ASKING PARTY": "propounding", "RESPONDING PARTY": "responding"}
_SEP = re.compile(r"\s*:?\s*")
_TITLE_SET = re.compile(r"(?i)\bSET\s+(?:NO\.?\s*)?([A-Z]+|\d+)\b")


@dataclass(frozen=True)
class Term:
    term: str
    text: str
    plural: str | None = None


@dataclass(frozen=True)
class Values:
    parties: dict[str, str]
    set_number: int
    items: list[str]
    definitions: list[Term] = field(default_factory=list)
    first: int = 1
    #: (reason letter or None, numbers) in the declaration's order; None when not given.
    reasons: list[tuple[str | None, list[int]]] | None = None
    prior: list[int] | None = None
    prior_propounded: int = 0


@dataclass
class Drafted:
    paper: Paper
    written: Written
    said: list[str] = field(default_factory=list)


# ---- values -----------------------------------------------------------------------------------------
def _bad(why: str) -> ops.Refused:
    return Refused("draft_values", why)


def _ints(raw: Any, what: str) -> list[int]:
    if not isinstance(raw, list) or not raw or not all(isinstance(x, int) and not isinstance(x, bool) for x in raw):
        raise _bad(f"{what} is not a list of numbers")
    return list(raw)


def _terms(raw: Any) -> list[Term]:
    if not isinstance(raw, list):
        raise _bad("definitions is not a list")
    out = []
    for d in raw:
        if not isinstance(d, Mapping) or not str(d.get("term", "")).strip() or not str(d.get("text", "")).strip():
            raise _bad("a definition needs a term and a text")
        plural = d.get("plural")
        out.append(Term(" ".join(str(d["term"]).split()).upper(), str(d["text"]), str(plural) if plural else None))
    return out


def _reasons(raw: Any) -> list[tuple[str | None, list[int]]] | None:
    if raw is None:
        return None
    if not isinstance(raw, list) or not all(isinstance(r, Mapping) for r in raw):
        raise _bad("declaration reasons is not a list of {reason, numbers}")
    return [(str(r["reason"]) if r.get("reason") else None, _ints(r.get("numbers"), "a reason's numbers")) for r in raw]


def parse_values(raw: Mapping[str, Any]) -> Values:
    """The values, checked: a draft is never made from a guess at one."""
    parties = raw.get("parties")
    if not isinstance(parties, Mapping):
        raise _bad("parties is not {propounding, responding}")
    items = raw.get("items")
    if not isinstance(items, list) or not items or not all(isinstance(t, str) and t.strip() for t in items):
        raise _bad("items is not a list of request texts")
    set_number = raw.get("set_number")
    if not isinstance(set_number, int) or isinstance(set_number, bool) or set_number < 1:
        raise _bad("set_number is not a number")
    d = raw.get("declaration") or {}
    if not isinstance(d, Mapping):
        raise _bad("declaration is not an object")
    return Values(
        parties={str(k): " ".join(str(v).split()) for k, v in parties.items() if v},
        set_number=set_number,
        items=[str(t) for t in items],
        definitions=_terms(raw.get("definitions") or []),
        first=int(raw.get("first") or 1),
        reasons=_reasons(d.get("reasons")),
        prior=_ints(d["prior"], "the prior-sets numbers") if d.get("prior") is not None else None,
        prior_propounded=int(d.get("prior_propounded") or 0),
    )


# ---- the identification block --------------------------------------------------------------------------
@dataclass(frozen=True)
class IdentLine:
    id: str
    #: "propounding", "responding" or "set"; None for a line of no known role.
    role: str | None
    #: The line's words through the separator after its role ("SET NO.: ").
    head: str
    value: str


def ident_lines(paper: Paper) -> list[IdentLine]:
    by = {b.id: b.text for b in paper.blocks}
    out = []
    for bid in paper.ident.ids:
        text = by[bid]
        m = vocab.IDENT.match(text)
        if m is None:
            continue
        key = " ".join(m.group(1).upper().split())
        role = "set" if key.startswith("SET") else _ROLES.get(key)
        rest = text[m.end() :]
        sep = _SEP.match(rest)
        cut = sep.end() if sep else 0
        out.append(IdentLine(bid, role, text[: m.end()] + rest[:cut], rest[cut:]))
    return out


def _set_word(like: str, n: int) -> str:
    return str(n) if like.strip().isdigit() else carry._cased(like, carry.spelled(n))


def _swap(text: str, swaps: list[tuple[str, str]]) -> str:
    for old, new in swaps:
        text = text.replace(old, new)
    return text


def _ident(ctx: ops._Ctx, v: Values) -> tuple[list[tuple[str, str]], int | None]:
    """The identification lines written; the party wording to swap elsewhere
    and the frame's set number."""
    swaps: list[tuple[str, str]] = []
    frame_set: int | None = None
    for line in ident_lines(ctx.paper):
        if line.role == "set":
            frame_set = vocab.set_number(ctx.text(line.id))
            ctx.set(line.id, line.head + _set_word(line.value, v.set_number))
        elif line.role is not None:
            new = v.parties.get(line.role)
            if not new:
                raise _bad(f"the frame names the {line.role} party and the values do not")
            ctx.set(line.id, line.head + new)
            if line.value and line.value != new:
                swaps.append((line.value, new))
    return swaps, frame_set


def _title(ctx: ops._Ctx, v: Values, frame_set: int | None, swaps: list[tuple[str, str]]) -> bool:
    """The set number in the title, and its party wording; True when the
    title shows the set number (the frame's, when its identification lines
    gave one)."""
    shown = False
    for bid in ctx.paper.title.ids:
        text = _swap(ctx.text(bid), swaps)
        m = _TITLE_SET.search(text)
        got = vocab.set_number(f"SET NO. {m.group(1)}") if m else None
        if m and got is not None and frame_set in (None, got):
            text = text[: m.start(1)] + _set_word(m.group(1), v.set_number) + text[m.end(1) :]
            shown = True
        ctx.set(bid, text)
    return shown


# ---- definitions ----------------------------------------------------------------------------------------
def _caps(text: str, keys: list[str]) -> str:
    return ops._caps_text(" ".join(text.split()), keys, []) if keys else " ".join(text.split())


def _opening(lay: ops._DefLayout, t: Term) -> str:
    """The quoted term(s) in the set's layout; a plural the values give
    explicitly that is not the term plus S or ES is written "X" <join> "Y"."""
    if t.plural is None or "(" in t.term:
        return ops._opening(lay, t.term)
    suffix = t.plural[len(t.term) :] if t.plural.startswith(t.term) else ""
    if suffix in ("S", "ES"):
        return ops._opening(lay, f"{t.term}({suffix})")
    o, c = lay.quote
    return f"{o}{t.term}{c} {lay.join} {ops._opening(lay, t.plural)}"


def placed(terms: list[Term]) -> list[Term]:
    """The definitions in the order they are written: each before the first
    one whose text uses it (defined before first use, as ``ops.define``
    places one), else where the values put it; a repeated term is a further
    sense, directly after that term's last."""
    out: list[Term] = []
    for t in terms:
        key = pdef.base(t.term)
        same = [k for k, o in enumerate(out) if pdef.base(o.term) == key]
        if same:
            out.insert(same[-1] + 1, t)
            continue
        uses = sets._term_pattern(key)
        at = next((k for k, o in enumerate(out) if uses.search(o.text)), len(out))
        while 0 < at < len(out) and pdef.base(out[at - 1].term) == pdef.base(out[at].term):
            at -= 1  # never between a term and its further sense
        out.insert(at, t)
    return out


def _definitions(ctx: ops._Ctx, terms: list[Term], keys: list[str], removes: list[str]) -> None:
    frame = ctx.paper
    defs = frame.definitions
    if not terms:
        removes += frame.definitions_region.ids
        return
    if not defs:
        raise Refused("draft_definitions", "the frame has no definitions to lay the draft's in")
    nums = ops._check_numbering(defs)
    near = defs[0]
    lay = ops._def_layout(ctx, defs, near)
    more_like = next((d.ids[1] for d in defs if len(d.ids) > 1), near.ids[0])
    after = defs[-1].ids[-1]
    seen: set[str] = set()
    for k, t in enumerate(terms):
        number = f"{(nums[0] if nums else 1) + k}{lay.number_sep}" if lay.number_sep else ""
        paras = [p for p in t.text.split("\n") if p.strip()]
        key = pdef.base(t.term)
        if key in seen:  # a further sense: the bare term, as ``ops.define(sense=True)`` writes it
            head = f"{ops._opening(lay, key)} {ops._body(paras[0], key)}"
        else:
            head = f"{_opening(lay, t)} {_caps(ops._body(paras[0]), keys)}"
        seen.add(key)
        after = ctx.insert(after, near.ids[0], f"{number}{head}")
        for extra in paras[1:]:
            after = ctx.insert(after, more_like, _caps(extra, keys))
    removes += [bid for d in defs for bid in d.ids]


# ---- requests ---------------------------------------------------------------------------------------------
def _items(ctx: ops._Ctx, v: Values, keys: list[str], removes: list[str]) -> None:
    frame = ctx.paper
    like = frame.items[0]
    words, rest = ops._words_of(ctx, like)
    more_like = rest[0] if rest and len(frame.items) > 1 else words
    anchor = ops._own(frame, frame.items[-1])[-1]
    for k, text in enumerate(v.items):
        paras = [p for p in text.split("\n") if p.strip()]
        anchor = ops._new_item(ctx, like, anchor, v.first + k, _caps(paras[0], keys))
        for extra in paras[1:]:
            anchor = ctx.insert(anchor, more_like, _caps(extra, keys))
    removes += [bid for it in frame.items for bid in ops._own(frame, it)]


# ---- the declaration -----------------------------------------------------------------------------------------
class _Lists:
    """The numbers each of the frame's reason lists takes, in order."""

    def __init__(self, v: Values, n: int) -> None:
        self.left = list(v.reasons) if v.reasons is not None else None
        self.whole = list(range(v.first, v.first + n))

    def take(self, r: ReasonList) -> list[int]:
        if self.left is None:
            if r.reason is not None:
                raise _bad(f"the declaration lists requests under reason ({r.reason}) and the values give none")
            return self.whole
        k = next((k for k, (reason, _) in enumerate(self.left) if reason == r.reason), None)
        if k is None:
            raise _bad(f"the frame's declaration has a list under {r.reason or 'no reason'} the values do not fill")
        return self.left.pop(k)[1]

    def done(self) -> None:
        if self.left:
            reason = self.left[0][0]
            raise _bad(
                f"the values list requests under {reason or 'no reason'} and the frame's declaration has no such list"
            )


def _number_edit(text: str, a: int, b: int, old: int, new: int) -> tuple[int, int, str]:
    words = re.search(rf"({re.escape(carry.spelled(old))})\s*\($", text[:a], re.I)
    if words and text[b : b + 1] == ")":
        return words.start(1), b, carry._cased(words.group(1), carry.spelled(new)) + text[words.end(1) : a] + str(new)
    return a, b, str(new)


def _prior_edits(text: str, prior: Iterator[int]) -> list[tuple[int, int, str]]:
    out = []
    for at, sent, is_prior in decl._sentences(text):
        if not is_prior:
            continue
        for m in decl._NUMBER.finditer(sent):
            new = next(prior, None)
            if new is None:
                raise _bad("the frame's declaration states more prior-sets numbers than the values give")
            out.append(_number_edit(text, at + m.start(1), at + m.end(1), int(m.group(1)), new))
    return out


def _decl_block(
    work: carry.Carry, text: str, frame_lists: list[ReasonList], lists: _Lists, prior: Iterator[int]
) -> str:
    found = carry.lists(text)
    if len(found) != len(frame_lists):
        raise Refused("draft_declaration", "the declaration's lists did not read the same after the party swap")
    edits = [work.put(text, m, lists.take(r)) for m, r in zip(found, frame_lists, strict=True)]
    edits += work.count_edits(text, [(a, b) for a, b, _ in edits])
    edits += _prior_edits(text, prior)
    for a, b, words in sorted(edits, reverse=True):
        text = text[:a] + words + text[b:]
    return text


def _declaration(
    ctx: ops._Ctx, rec: catalog.Recipe, v: Values, swaps: list[tuple[str, str]], removes: list[str]
) -> bool:
    """The declaration written or dropped; True when the draft has one."""
    d = ctx.paper.declaration
    n = len(v.items)
    if not rec.needs_declaration(n, v.prior_propounded):
        removes += d.ids if d else []
        return False
    if d is None:
        why = f"{n} {rec.type} need the declaration ({rec.declaration_statute}) and the frame has none to write it in"
        raise Refused("draft_declaration", why)
    if bool(d.prior_counts) != (v.prior is not None):
        raise _bad("the frame's declaration and the values disagree on whether it states the prior sets")
    work = carry.Carry(ctx, len(ctx.paper.items), n, {}, {}, set())
    lists, prior = _Lists(v, n), iter(v.prior or [])
    for bid in d.ids:
        mine = [r for r in d.reason_lists if r.id == bid]
        ctx.set(bid, _decl_block(work, _swap(ctx.text(bid), swaps), mine, lists, prior))
    lists.done()
    if next(prior, None) is not None:
        raise _bad("the values give more prior-sets numbers than the frame's declaration states")
    ctx.said.append(f"the declaration states this set's count, {n}")
    return True


# ---- the set ---------------------------------------------------------------------------------------------------
def _frame(blob: bytes, profile: StyleProfile | None, rec: catalog.Recipe) -> Paper:
    """A filed set read with the firm's detectors, never held to its style."""
    import docx

    got = ops.read_filed(blocks_mod.from_document(docx.Document(io.BytesIO(blob))), profile)
    if isinstance(got, Unread):
        raise Refused("draft_frame", f"the frame does not read ({got.region} {got.block_id}: {got.why})")
    if got.type != rec.type:
        raise Refused("draft_frame", f"the frame is a {got.type} paper, not {rec.type}")
    return got


#: Fields a draft may show differently from its frame: what the values decide.
_VALUES_DECIDE = frozenset({"type", "definitions.present"})


def _keeps_layout(ctx: ops._Ctx, new: Paper) -> None:
    """Every layout value the draft shows is one the frame shows; one the
    frame shows nothing of (no plural, say) must be one the firm's template
    records, when it has one."""
    for name, obs in measure(new).items():
        if name in _VALUES_DECIDE:
            continue
        mine = [x for x in ctx.own.variants(name) if x != "none"]
        allowed = mine or (ctx.tpl.variants(name) if ctx.tpl else [])
        bad = next((x for x, _ in obs if x != "none" and allowed and not ops._has(allowed, x)), None)
        if bad is not None:
            shown = ", ".join(str(x) for x in allowed)
            raise Refused("draft_style", f"{name} would be {bad}; the frame and the firm show {shown}")


def _reread(blob: bytes, ctx: ops._Ctx, rec: catalog.Recipe, v: Values, declared: bool) -> Paper:
    """The written set read back with the profile's detectors, held to what
    was asked, to the frame's own layout, and to the firm's style profile
    when the frame fits it."""
    try:
        got = _frame(blob, ctx.profile, rec)
    except Refused as e:
        raise Refused("draft_unread", f"the drafted set does not read: {e.why}") from e
    _keeps_layout(ctx, got)
    if ctx.profile is not None and check(ctx.profile, ctx.paper) is None:
        miss = check(ctx.profile, got)
        if miss is not None:
            raise Refused("draft_style", f"the draft departs from the firm's style ({miss.why})")
    want = list(range(v.first, v.first + len(v.items)))
    if [it.number for it in got.items] != want:
        raise Refused("draft_unread", f"the drafted set reads as items {[it.number for it in got.items]}")
    terms = [pdef.base(d.term) for d in got.definitions]
    if terms != [pdef.base(t.term) for t in placed(v.definitions)]:
        raise Refused("draft_unread", f"the drafted set reads its definitions as {terms}")
    if (got.declaration is not None) != declared:
        raise Refused("draft_unread", "the drafted set's declaration does not read as written")
    if declared and v.prior is not None and got.declaration:
        if [c.value for c in got.declaration.prior_counts] != v.prior:
            raise Refused("draft_unread", "the drafted declaration's prior-sets numbers do not read as given")
    return got


def _edits(ctx: ops._Ctx, removes: list[str]) -> list[PaperEdit]:
    sets_: list[PaperEdit] = [SetText(b, t) for b, t in ctx.texts.items() if t != ctx.by_id[b].text]
    return sets_ + ctx.edits + [Remove(b) for b in dict.fromkeys(removes)]


def new_set(type_: str, frame_docx: Path | bytes, profile: StyleProfile | None, values: Mapping[str, Any]) -> Drafted:
    """A first draft of a ``type_`` set in the firm's filed set ``frame_docx``
    (see the module docstring), proven by the writer and re-read under
    ``profile``, or ``ops.Refused``."""
    rec = catalog.recipe(type_)
    if rec.kind != "set":
        raise Refused("draft_unsupported", f"{type_} is not a propounded set")
    v = parse_values(values)
    blob = frame_docx if isinstance(frame_docx, bytes) else Path(frame_docx).read_bytes()
    frame = _frame(blob, profile, rec)
    ops._variant(frame)
    ctx = ops._ctx(frame, profile)
    keys = sorted({pdef.base(t.term) for t in v.definitions}, key=len, reverse=True)
    removes: list[str] = []
    swaps, frame_set = _ident(ctx, v)
    if not _title(ctx, v, frame_set, swaps) and frame_set is None:  # neither the title nor an ident line
        raise Refused("draft_frame", "the frame shows its set number nowhere the draft can write it")
    for bid in [*frame.front.ids, *frame.instructions.ids]:
        ctx.set(bid, _swap(ctx.text(bid), swaps))
    _definitions(ctx, placed(v.definitions), keys, removes)
    _items(ctx, v, keys, removes)
    declared = _declaration(ctx, rec, v, swaps, removes)
    removes += frame.notes.ids
    try:
        written = write.write(frame, _edits(ctx, removes), blob)
    except write.WriteRefused as e:
        raise Refused("draft_write", str(e)) from e
    if written.problems:
        raise Refused("draft_write", written.problems[0])
    paper = _reread(written.blob, ctx, rec, v, declared)
    ctx.said.insert(0, f"drafted {len(v.items)} {rec.type} and {len(v.definitions)} definitions in the frame")
    return Drafted(paper, written, ctx.said)


__all__ = ["Drafted", "IdentLine", "Refused", "Term", "Values", "ident_lines", "new_set", "parse_values", "placed"]
