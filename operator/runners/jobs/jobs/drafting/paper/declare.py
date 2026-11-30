"""The declaration for additional discovery in a first draft (design.md
sections 2 and 4, slice 5; ``draft.py`` is the caller).

Written only when the catalog says the type is limited and the set is over 35
to that party (``Recipe.needs_declaration``): the frame's declaration with this
set's count wherever it states it, and each reason paragraph the values' own
sentence (what the complaint names, what the issues include) with its lists
holding the values' numbers, written in the firm's list style with
"No."/"Nos." and the verb in agreement. The frame's reason sentences are
another matter's and are never kept; a whole-set list under no reason, when
the values give no reasons, is the frame's own wording. The prior-sets
sentence follows the values: the frame's is dropped when they give no prior
sets, and theirs is written when the frame states none. A frame with a
declaration the draft does not need loses it; a draft that needs one from a
frame without one holds.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Protocol

from . import carry, catalog, decl, ops
from .model import Declaration, ReasonList
from .parties import Parties

Refused = carry.Refused


def _bad(why: str) -> ops.Refused:
    return Refused("draft_values", why)


@dataclass(frozen=True)
class Reason:
    reason: str | None
    numbers: list[int]
    #: The reason paragraph as written, its list holding any numbers (the
    #: draft writes ``numbers`` into it); None only for a whole-set list.
    text: str | None = None


class Asked(Protocol):
    """What the declaration reads of the values (``draft.Values``)."""

    @property
    def items(self) -> list[str]: ...

    @property
    def first(self) -> int: ...

    @property
    def reasons(self) -> list[Reason] | None: ...

    @property
    def prior(self) -> list[int] | None: ...

    @property
    def prior_propounded(self) -> int: ...

    @property
    def prior_text(self) -> str | None: ...


class _Lists:
    """The values' reason each of the frame's reason lists takes, in order."""

    def __init__(self, v: Asked, n: int) -> None:
        self.left = list(v.reasons) if v.reasons is not None else None
        self.whole = Reason(None, list(range(v.first, v.first + n)))

    def take(self, r: ReasonList) -> Reason:
        if self.left is None:
            if r.reason is not None:
                raise _bad(f"the declaration lists requests under reason ({r.reason}) and the values give none")
            return self.whole
        k = next((k for k, got in enumerate(self.left) if got.reason == r.reason), None)
        if k is None:
            raise _bad(f"the frame's declaration has a list under {r.reason or 'no reason'} the values do not fill")
        got = self.left.pop(k)
        if got.text is None:
            raise _bad(f"the values give no sentence for reason ({r.reason}); the frame's is another matter's")
        return got

    def done(self) -> None:
        if self.left:
            reason = self.left[0].reason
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


def _decl_block(work: carry.Carry, text: str, got: list[Reason], prior: Iterator[int]) -> str:
    """A declaration paragraph: a reason's own sentence with its numbers, or
    the frame's with this set's count, lists and prior-sets numbers."""
    own = got[0].text if got else None
    if own is not None:
        text = " ".join(own.split())
    found = carry.lists(text)
    if len(found) != len(got):
        where = f"reason ({got[0].reason})'s sentence" if own else "the declaration"
        raise Refused("draft_declaration", f"{where} holds {len(found)} lists for the {len(got)} the values give")
    edits = [work.put(text, m, r.numbers) for m, r in zip(found, got, strict=True)]
    if own is None:
        edits += work.count_edits(text, [(a, b) for a, b, _ in edits])
        edits += _prior_edits(text, prior)
    for a, b, words in sorted(edits, reverse=True):
        text = text[:a] + words + text[b:]
    return text


def _prior_sentence(ctx: ops._Ctx, d: Declaration, v: Asked, removes: list[str]) -> set[str]:
    """The prior-sets sentence as the values have it: the frame's dropped
    when this matter has no prior sets (a paragraph left empty goes, and its
    id is returned), the values' written after the frame's first count
    paragraph when the frame states none. Both stating it: the caller sets
    its numbers."""
    if bool(d.prior_counts) == (v.prior is not None):
        return set()
    if d.prior_counts:
        gone: set[str] = set()
        for bid in dict.fromkeys(c.id for c in d.prior_counts):
            rest = " ".join(s.strip() for _, s, is_prior in decl._sentences(ctx.text(bid)) if not is_prior)
            if rest.strip():
                ctx.set(bid, rest.strip())
            else:
                removes.append(bid)
                gone.add(bid)
        return gone
    if not v.prior_text:
        raise _bad("the values give prior sets and no sentence stating them")
    text = v.prior_text
    for a, b, words in sorted(_prior_edits(text, iter(v.prior or [])), reverse=True):
        text = text[:a] + words + text[b:]
    after = next((c.id for c in d.count_mentions), d.ids[0])
    ctx.insert(after, after, text)
    return set()


def declaration(ctx: ops._Ctx, rec: catalog.Recipe, v: Asked, parties: Parties, removes: list[str]) -> list[str]:
    """The declaration written or dropped; the frame paragraphs it keeps
    (empty when the draft has none)."""
    d = ctx.paper.declaration
    n = len(v.items)
    if not rec.needs_declaration(n, v.prior_propounded):
        removes += d.ids if d else []
        return []
    if d is None:
        why = f"{n} {rec.type} need the declaration ({rec.declaration_statute}) and the frame has none to write it in"
        raise Refused("draft_declaration", why)
    work = carry.Carry(ctx, len(ctx.paper.items), n, {}, {}, set())
    lists = _Lists(v, n)
    prior = iter(v.prior or []) if d.prior_counts else iter([])
    parties.places("declaration")
    gone = _prior_sentence(ctx, d, v, removes)
    kept = []
    for bid in [b for b in d.ids if b not in gone]:
        got = [lists.take(r) for r in d.reason_lists if r.id == bid]
        if not got or got[0].text is None:
            parties.swap(bid)
            kept.append(bid)
        ctx.set(bid, _decl_block(work, ctx.text(bid), got, prior))
    lists.done()
    if next(prior, None) is not None:
        raise _bad("the values give more prior-sets numbers than the frame's declaration states")
    ctx.said.append(f"the declaration states this set's count, {n}")
    return kept


__all__ = ["Asked", "Reason", "declaration"]
