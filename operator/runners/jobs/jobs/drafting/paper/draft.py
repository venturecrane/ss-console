"""A first-draft propounded set, built in the firm's own filed set (design.md
sections 2 and 4, slice 5).

    new_set(type, frame_docx, profile, values, style) -> Drafted

The frame is one of the firm's filed sets of the type. Its caption, title
block, front (preliminary statement, instructions, the definitions' title and
introduction), closing and signature stay the firm's XML; the draft replaces
the definitions and the requests and writes the matter's facts. Every word the
values carry is written as authored, never re-cased; every layout choice the
firm's template leaves open comes from ``style`` (``style.py``), never from
the frame, which is only another matter's filing:

* the caption's party block and case-number lines, from the values
  (``caption.py``; a real draft takes them from the matter's newest filed
  paper, ``caption.caption_of``);
* the identification lines (propounding party, responding party, set number)
  and the set number in the title, in the style's set-number form; the party
  wording wherever the title or declaration names a party (``PLACES``: the
  title's "X'S ... TO Y", the declaration's "propounding to Y"), from the
  values, a place the draft cannot fill holding (``draft_party``); then in
  every block kept from the frame, the frame's party names replaced as whole
  names by the values' party of each role (``Parties.replace``);
* the definitions in the order the values give them, each a clone of the
  frame's first, laid out in the style (quote mark, comma, plural form and
  join, numbering), the template filling only what the style leaves open; a
  definition of several terms ("A," "B," and "C" mean) keeps them all;
* the requests, numbered by code from ``first``, labelled in the style's
  label words; the frame's filler lines ("/ / /") inside its requests go, and
  filler is written only after the requests the values give it for; every
  paragraph the reader gives a request is the values' (the last request's
  "The DOCUMENTS shall be produced ..." too), never the frame's;
* the declaration for additional discovery, only when the catalog says the
  type is limited and the set is over 35 to that party: the frame's
  declaration with this set's count wherever it states it and each reason
  paragraph the values' own sentence (what the complaint names, what the
  issues include), its lists holding the values' numbers in the firm's list
  style, and the prior-sets sentence written or dropped as the values have
  it. The frame's reason sentences are another matter's and never kept. A
  draft that needs a declaration from a frame without one holds.

``values``::

    {"parties": {"propounding": "...", "responding": "..."}, "set_number": 1,
     "named": {"title.responding": "DEFENDANT ...", "declaration.responding": "..."},
     "first": 1, "definitions": [{"term": "VEHICLE(S)", "text": "means ...",
     "plural": null, "also": [], "also_join": "and"}],
     "items": ["...", "first paragraph\\nsecond"],
     "filler": [{"after": 40, "text": "/ / /"}],
     "declaration": {"reasons": [{"reason": "A", "numbers": [1, 2],
                                  "text": "(A) The complaint names ...: Nos. 1, 2."}],
                     "prior": [12, 12], "prior_propounded": 0,
                     "prior_text": "I have previously propounded a total of 12 ..."},
     "caption": {"party": ["A,", "Plaintiff,", "v.", "B,", "Defendant."],
                 "case": ["Case No. ...", "Judge: ..."]}}

The frame is read as a filed set (``ops.read_filed``). The edits go through
the in-place writer (``write.write``) and its proof. Every result is re-read
under the profile's detectors and must be the set asked for (its type, its
numbers, its terms in the values' order, a declaration exactly when one is
needed) in the chosen style, and, when the frame fits the firm's style
profile, must fit it too; otherwise ``Refused``: the job holds and nothing is
filed. Shadow only: nothing on a seat calls this.
"""

from __future__ import annotations

import io
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..revise import propounded_define as pdef
from . import blocks as blocks_mod, carry, catalog, ops, vocab, write
from .model import Paper, Unread
from .profile import StyleProfile, check, measure
from .caption import write_caption
from .declare import Reason, declaration
from .parties import PLACES, Parties, bare, named_in, title_span
from .style import TITLE_SET, IdentLine, Style, ident_lines, set_word
from .values import Term, Values, filler, parse_values
from .write import PaperEdit, Remove, SetText, Written

Refused = carry.Refused


@dataclass
class Drafted:
    paper: Paper
    written: Written
    said: list[str] = field(default_factory=list)


# ---- the style a value the template leaves open takes --------------------------------------------------
def _style(ctx: ops._Ctx, style: Style | None, attr: str, tpl_name: str = "") -> Any:
    got = getattr(style, attr) if style is not None else None
    if got is None and tpl_name:
        got = ops.want(ctx.tpl, tpl_name)
    return got


def _need(ctx: ops._Ctx, style: Style | None, attr: str, tpl_name: str = "") -> Any:
    got = _style(ctx, style, attr, tpl_name)
    if got is None:
        raise Refused("draft_style", f"no {attr} for the draft: the template leaves it open and no style gives it")
    return got


# ---- the identification lines and the title ---------------------------------------------------------------
def _ident(ctx: ops._Ctx, parties: Parties, v: Values, style: Style | None) -> int | None:
    """The identification lines written; the frame's set number."""
    frame_set: int | None = None
    for line in parties.lines:
        if line.role == "set":
            frame_set = vocab.set_number(ctx.text(line.id))
            head, like = _need(ctx, style, "set_head"), _need(ctx, style, "set_word")
            ctx.set(line.id, head + set_word(like, v.set_number))
        elif line.role is not None:
            ctx.set(line.id, line.head + parties.party(line))
    return frame_set


def _title(ctx: ops._Ctx, v: Values, frame_set: int | None, style: Style | None) -> bool:
    """The set number in the title; True when the title shows it (the frame's,
    when its identification lines gave one)."""
    shown = False
    for bid in ctx.paper.title.ids:
        text = ctx.text(bid)
        a, b = title_span(text)
        m = TITLE_SET.search(text[a:b])
        got = vocab.set_number(f"SET NO. {m.group(1)}") if m else None
        if m and got is not None and frame_set in (None, got):
            like = _need(ctx, style, "title_set")
            ctx.set(bid, text[: a + m.start(1)] + set_word(like, v.set_number) + text[a + m.end(1) :])
            shown = True
    return shown


# ---- definitions ----------------------------------------------------------------------------------------
def _plural_needed(terms: list[Term]) -> tuple[bool, bool]:
    """(a plural form is written, a joining word is written)."""
    form = join = False
    for t in terms:
        suffix = t.plural[len(t.term) :] if t.plural and t.plural.startswith(t.term) else None
        if "(" in t.term or suffix in ("S", "ES"):
            form = True
        elif t.plural:
            join = True
    return form, join


def _layout(ctx: ops._Ctx, style: Style | None, terms: list[Term], near: Any) -> ops._DefLayout:
    form, join = _plural_needed(terms)
    plural = str(_need(ctx, style, "plural", "plural_form")) if form else "or"
    numbered = bool(_need(ctx, style, "numbered", "definitions.numbered"))
    by_word = near.number is not None and not ops._LEAD_NUMBER.match(ctx.text(near.ids[0]))
    punct = str(_need(ctx, style, "punct", "term_quote.punct"))
    quote = _need(ctx, style, "quote", "term_quote.mark")
    return ops._DefLayout(
        quote=("“", "”") if quote == "curly" else ('"', '"'),
        punct=punct,
        mark=str(_need(ctx, style, "mark")) if punct != "none" else ",",
        plural=plural,
        join=str(_need(ctx, style, "join", "plural_join")) if join or (form and plural == "or") else "or",
        numbered=numbered,
        number_sep=None if by_word or not numbered else str(_need(ctx, style, "number_sep")),
    )


def _opening(lay: ops._DefLayout, t: Term) -> str:
    """The quoted term(s) in the layout; an explicit plural that is not the
    term plus S or ES is written "X" <join> "Y"; further terms are a list,
    "A," "B," and "C", the comma placed as the layout places it."""
    if t.also:
        o, c = lay.quote
        words = [t.term, *t.also]
        comma = {"inside": lambda w: f"{o}{w},{c}", "outside": lambda w: f"{o}{w}{c},"}.get(lay.punct)
        head = [comma(w) if comma else f"{o}{w}{c}" for w in words[:-1]]
        join = f" {t.also_join} " if t.also_join else " "
        return " ".join(head) + f"{join}{o}{words[-1]}{c}"
    if t.plural is None or "(" in t.term:
        return ops._opening(lay, t.term)
    suffix = t.plural[len(t.term) :] if t.plural.startswith(t.term) else ""
    if suffix in ("S", "ES"):
        return ops._opening(lay, f"{t.term}({suffix})")
    o, c = lay.quote
    return f"{o}{t.term}{c} {lay.join} {ops._opening(lay, t.plural)}"


def _definitions(ctx: ops._Ctx, terms: list[Term], style: Style | None, removes: list[str]) -> None:
    frame = ctx.paper
    defs = frame.definitions
    if not terms:
        removes += frame.definitions_region.ids
        return
    if not defs:
        raise Refused("draft_definitions", "the frame has no definitions to lay the draft's in")
    near = defs[0]
    lay = _layout(ctx, style, terms, near)
    more_like = next((d.ids[1] for d in defs if len(ops._own_ids(ctx, d)) > 1), near.ids[0])
    after = ops._own_ids(ctx, defs[-1])[-1]
    seen: set[str] = set()
    for k, t in enumerate(terms):
        number = f"{k + 1}{lay.number_sep}" if lay.number_sep else ""
        paras = [" ".join(p.split()) for p in t.text.split("\n") if p.strip()]
        key = pdef.base(t.term)
        # a further sense opens with the bare term, as ``ops.define(sense=True)`` writes it
        opening = ops._opening(lay, key) if key in seen else _opening(lay, t)
        seen.add(key)
        after = ctx.insert(after, near.ids[0], f"{number}{opening} {paras[0]}")
        for extra in paras[1:]:
            after = ctx.insert(after, more_like, extra)
    removes += [bid for d in defs for bid in ops._own_ids(ctx, d)]


# ---- requests ---------------------------------------------------------------------------------------------
def _new_item(ctx: ops._Ctx, like: Any, label: str, after: str, text: str) -> str:
    lab = ops._label(ctx, like)
    words = " ".join(text.split())
    if lab.inline:
        return ctx.insert(after, like.ids[0], f"{label}{lab.sep}{words}")
    head = ctx.insert(after, like.ids[0], label)
    return ctx.insert(head, ops._words_of(ctx, like)[0], words)


def _items(ctx: ops._Ctx, v: Values, style: Style | None, removes: list[str]) -> None:
    frame = ctx.paper
    like = frame.items[0]
    prefix, after = _need(ctx, style, "label_prefix"), _need(ctx, style, "label_after")
    words, rest = ops._words_of(ctx, like)
    rest = [b for b in rest if not filler(ctx.text(b))]
    more_like = rest[0] if rest and len(frame.items) > 1 else words
    fills = [b for it in frame.items for b in it.ids if filler(ctx.text(b))]
    anchor = frame.items[-1].ids[-1]
    for k, text in enumerate(v.items):
        n = v.first + k
        paras = [p for p in text.split("\n") if p.strip()]
        anchor = _new_item(ctx, like, f"{prefix}{n}{after}", anchor, paras[0])
        for extra in paras[1:]:
            anchor = ctx.insert(anchor, more_like, extra)
        for line in v.filler.get(n, []):
            anchor = ctx.insert(anchor, fills[0] if fills else more_like, line)
    removes += [bid for it in frame.items for bid in it.ids if bid not in fills] + fills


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


#: The layout fields the draft writes, and the style each takes.
_DRAFTED = {
    "term_quote.mark": ("quote", "term_quote.mark"),
    "term_quote.punct": ("punct", "term_quote.punct"),
    "plural_form": ("plural", "plural_form"),
    "plural_join": ("join", "plural_join"),
    "definitions.numbered": ("numbered", "definitions.numbered"),
}
#: Fields a draft may show differently from its frame: what the values decide.
_VALUES_DECIDE = frozenset({"type", "definitions.present"})


def _keeps_layout(ctx: ops._Ctx, style: Style | None, new: Paper) -> None:
    """Every layout value the draft writes is the chosen style's; every other
    one the frame shows (one the frame shows nothing of must be the firm's
    template's, when it has one)."""
    for name, obs in measure(new).items():
        if name in _VALUES_DECIDE:
            continue
        if name in _DRAFTED:
            chosen = _style(ctx, style, *_DRAFTED[name])
            allowed = [] if chosen is None else [chosen]
        else:
            mine = [x for x in ctx.own.variants(name) if x != "none"]
            allowed = mine or (ctx.tpl.variants(name) if ctx.tpl else [])
        bad = next((x for x, _ in obs if x != "none" and allowed and not ops._has(allowed, x)), None)
        if bad is not None:
            shown = ", ".join(str(x) for x in allowed)
            raise Refused("draft_style", f"{name} would be {bad}; the style and the firm show {shown}")


def _reread(blob: bytes, ctx: ops._Ctx, rec: catalog.Recipe, v: Values, declared: bool, style: Style | None) -> Paper:
    """The written set read back with the profile's detectors, held to what
    was asked, to the chosen style, and to the firm's style profile when the
    frame fits it."""
    try:
        got = _frame(blob, ctx.profile, rec)
    except Refused as e:
        raise Refused("draft_unread", f"the drafted set does not read: {e.why}") from e
    _keeps_layout(ctx, style, got)
    if ctx.profile is not None and check(ctx.profile, ctx.paper) is None:
        miss = check(ctx.profile, got)
        if miss is not None:
            raise Refused("draft_style", f"the draft departs from the firm's style ({miss.why})")
    want = list(range(v.first, v.first + len(v.items)))
    if [it.number for it in got.items] != want:
        raise Refused("draft_unread", f"the drafted set reads as items {[it.number for it in got.items]}")
    terms = [pdef.base(d.term) for d in got.definitions]
    if terms != [pdef.base(t.term) for t in v.definitions]:
        raise Refused("draft_unread", f"the drafted set reads its definitions as {terms}")
    if (got.declaration is not None) != declared:
        raise Refused("draft_unread", "the drafted set's declaration does not read as written")
    if declared and v.prior is not None and got.declaration:
        if [c.value for c in got.declaration.prior_counts] != v.prior:
            raise Refused("draft_unread", "the drafted declaration's prior-sets numbers do not read as given")
    return got


def _kept(frame: Paper, declared: list[str]) -> list[str]:
    """The frame blocks the draft keeps, its own words, not the values': all
    but the definitions, the requests, the notes and the declaration's value
    paragraphs (``declared`` is the declaration's kept ones)."""
    values = {*(b for d in frame.definitions for b in d.ids), *(b for it in frame.items for b in it.ids)}
    values |= set(frame.notes.ids)
    values |= set(frame.declaration.ids if frame.declaration else []) - set(declared)
    return [b.id for b in frame.blocks if b.id not in values]


def _edits(ctx: ops._Ctx, removes: list[str]) -> list[PaperEdit]:
    sets_: list[PaperEdit] = [SetText(b, t) for b, t in ctx.texts.items() if t != ctx.by_id[b].text]
    return sets_ + ctx.edits + [Remove(b) for b in dict.fromkeys(removes)]


def new_set(
    type_: str,
    frame_docx: Path | bytes,
    profile: StyleProfile | None,
    values: Mapping[str, Any],
    style: Style | None = None,
) -> Drafted:
    """A first draft of a ``type_`` set in the firm's filed set ``frame_docx``
    in ``style`` (see the module docstring), proven by the writer and re-read
    under ``profile``, or ``ops.Refused``."""
    rec = catalog.recipe(type_)
    if rec.kind != "set":
        raise Refused("draft_unsupported", f"{type_} is not a propounded set")
    v = parse_values(values)
    blob = frame_docx if isinstance(frame_docx, bytes) else Path(frame_docx).read_bytes()
    frame = _frame(blob, profile, rec)
    ops._variant(frame)
    ctx = ops._ctx(frame, profile)
    removes: list[str] = []
    parties = Parties(ctx, v.parties, v.named)
    write_caption(ctx, blob, v.caption, removes)
    frame_set = _ident(ctx, parties, v, style)
    if not _title(ctx, v, frame_set, style) and frame_set is None:  # neither the title nor an ident line
        raise Refused("draft_frame", "the frame shows its set number nowhere the draft can write it")
    parties.places("title")
    _definitions(ctx, v.definitions, style, removes)
    _items(ctx, v, style, removes)
    kept = declaration(ctx, rec, v, parties, removes)
    for bid in _kept(frame, kept):
        if bid not in removes:
            parties.swap(bid)
    removes += frame.notes.ids
    try:
        written = write.write(frame, _edits(ctx, removes), blob)
    except write.WriteRefused as e:
        raise Refused("draft_write", str(e)) from e
    if written.problems:
        raise Refused("draft_write", written.problems[0])
    declared = rec.needs_declaration(len(v.items), v.prior_propounded)
    paper = _reread(written.blob, ctx, rec, v, declared, style)
    ctx.said.insert(0, f"drafted {len(v.items)} {rec.type} and {len(v.definitions)} definitions in the frame")
    return Drafted(paper, written, ctx.said)


__all__ = [
    "PLACES",
    "Drafted",
    "IdentLine",
    "Reason",
    "Refused",
    "Term",
    "Values",
    "bare",
    "filler",
    "ident_lines",
    "title_span",
    "named_in",
    "new_set",
    "parse_values",
]
