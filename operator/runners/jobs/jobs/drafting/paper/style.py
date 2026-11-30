"""The layout a first draft writes where the firm's template leaves it open
(design.md section 4, slice 5).

A style profile's template pins some of a set's layout and leaves the rest
open: the quote mark around a defined term, whether the comma sits inside or
outside it, the plural form and the word joining its two forms, the set-number
line ("SET NO.: One" or "SET NUMBER: ONE (1)") and the item label's words and
punctuation ("SPECIAL INTERROGATORY NO. 1:"). A first draft never takes these
from its frame, which is only another matter's filing: it takes them from an
explicit ``Style``.

* ``style_of(paper)``: one filed set's own measured layout, each field what
  most of that set shows. The onboarding proof (``rebuild.py``) rebuilds a set
  in that set's own style, since its claim is "same values, same chosen style".
* ``majority(styles)``: the firm's majority over its filed sets, for a real
  draft.

A field is None when the set shows nothing of it (no plural, no set-number
line); the draft then takes the template's value, and holds when the
template leaves it open too.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, fields

from . import carry, ops, vocab
from .model import Paper

#: The set number in a title: "SET ONE", "SET NO. 2", "SET NUMBER: ONE (1)".
TITLE_SET = re.compile(r"(?i)\bSET\s+(?:NO\.?\s*|NUMBER\s*)?:?\s*((?:[A-Z]+|\d+)(?:\s*\(\d+\))?)(?![A-Za-z])")
_WORD_AND_DIGITS = re.compile(r"\s*([A-Za-z-]+)\s*\((\d+)\)\s*")
_ROLES = {"PROPOUNDING PARTY": "propounding", "ASKING PARTY": "propounding", "RESPONDING PARTY": "responding"}
_SEP = re.compile(r"\s*:?\s*(?:\|\s*)?")


@dataclass(frozen=True)
class Style:
    #: "straight" or "curly".
    quote: str | None = None
    #: Where the comma after a term sits: "inside", "outside" or "none".
    punct: str | None = None
    #: The mark it places: "," or ".".
    mark: str | None = None
    #: "or" ("X" or "XS") or "paren" ("X(S)").
    plural: str | None = None
    #: The word joining an "or" plural's two forms: "or", "and", "and/or".
    join: str | None = None
    numbered: bool | None = None
    #: What follows a definition's number in its text: ". " in "1. "; None
    #: when Word numbers them.
    number_sep: str | None = None
    #: The set-number line's words through its separator: "SET NO.: ".
    set_head: str | None = None
    #: The set number as that line writes it, for its form: "One", "ONE (1)", "1".
    set_word: str | None = None
    #: The set number as the title writes it, for its form.
    title_set: str | None = None
    #: The item label before its number: "SPECIAL INTERROGATORY NO. ".
    label_prefix: str | None = None
    #: The label after its number: ":" in "NO. 1:".
    label_after: str | None = None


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


def set_word(like: str, n: int) -> str:
    """``n`` written as ``like`` writes a set number: "2", "Two", "TWO (2)"."""
    both = _WORD_AND_DIGITS.fullmatch(like)
    if both:
        return f"{carry._cased(both.group(1), carry.spelled(n))} ({n})"
    return str(n) if like.strip().isdigit() else carry._cased(like.strip(), carry.spelled(n))


def _most(values: Iterable[object]) -> object | None:
    got = Counter(values).most_common(1)
    return got[0][0] if got else None


def _str(v: object | None) -> str | None:
    return v if isinstance(v, str) else None


def _definitions(paper: Paper) -> dict[str, object | None]:
    defs = paper.definitions
    if not defs:
        return {}
    ctx = ops._ctx(paper, None)
    numbered = any(d.number is not None for d in defs)
    lead = ops._LEAD_NUMBER.match(ctx.text(defs[0].ids[0]))
    return {
        "quote": _most("curly" if d.quote != '"' else "straight" for d in defs),
        # a term opening copies the set's majority among its definitions of one
        # term: a plural's comma ("PERSON(S)", "X" or "XS,") sits by its own rule
        "punct": _most([d.punct for d in defs if d.plural_form == "none"] or [d.punct for d in defs]),
        "mark": ops._punct_mark(ctx, defs),
        "plural": _most(d.plural_form for d in defs if d.plural_form != "none"),
        "join": _most(d.plural_join for d in defs if d.plural_join),
        "numbered": numbered,
        "number_sep": lead.group(2) if numbered and lead else None,
    }


def style_of(paper: Paper) -> Style:
    """The filed set's own layout: in each field, what most of it shows."""
    got = _definitions(paper)
    line = next((ln for ln in ident_lines(paper) if ln.role == "set"), None)
    if line is not None:
        got.update(set_head=line.head, set_word=line.value)
    title = TITLE_SET.search(" ".join(b.text for b in paper.blocks if b.id in paper.title.ids))
    if title:
        got["title_set"] = title.group(1)
    head = next((b.text for b in paper.blocks if paper.items and b.id == paper.items[0].ids[0]), "")
    m = vocab.LABEL.match(head)
    if m:
        got.update(label_prefix=head[: m.start(2)], label_after=head[m.end(2) : m.end()])
    return Style(
        **{k: (v if isinstance(v, bool) else _str(v)) for k, v in got.items()}  # type: ignore[arg-type]
    )


def majority(styles: Iterable[Style]) -> Style:
    """Each field as most of ``styles`` show it (a field none shows stays None)."""
    every = list(styles)
    out: dict[str, object | None] = {}
    for f in fields(Style):
        out[f.name] = _most(v for s in every if (v := getattr(s, f.name)) is not None)
    return Style(**out)  # type: ignore[arg-type]


__all__ = ["TITLE_SET", "IdentLine", "Style", "ident_lines", "majority", "set_word", "style_of"]
