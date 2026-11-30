"""The values a first draft is written from, checked (design.md section 4,
slice 5; ``draft.py`` is the caller): every word a draft writes that is the
matter's comes from here, never from the frame.

``caption`` is the matter's caption facts, from its newest filed paper: the
party block's lines and the case-number lines (``caption.py``).
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from . import carry, ops
from .declare import Reason
from .parties import PLACES

Refused = carry.Refused
_FILLER = re.compile(r"(?:/\s*){3,}|_{3,}")


@dataclass(frozen=True)
class Term:
    term: str
    text: str
    plural: str | None = None
    #: Further terms the definition defines ("A," "B," and "C" mean).
    also: tuple[str, ...] = ()
    also_join: str = "and"


@dataclass(frozen=True)
class Caption:
    """The matter's caption facts: the party block's lines and the
    case-number lines ("Case No. ...", "Judge: ...", "Dept. ...")."""

    party: tuple[str, ...] = ()
    case: tuple[str, ...] = ()


@dataclass(frozen=True)
class Values:
    parties: dict[str, str]
    set_number: int
    items: list[str]
    definitions: list[Term] = field(default_factory=list)
    first: int = 1
    named: dict[str, str] = field(default_factory=dict)
    #: Filler lines written after a request, by its number.
    filler: dict[int, list[str]] = field(default_factory=dict)
    reasons: list[Reason] | None = None
    prior: list[int] | None = None
    prior_propounded: int = 0
    #: The sentence stating the prior sets, as the matter's paper words it.
    prior_text: str | None = None
    caption: Caption | None = None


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
        plural, also = d.get("plural"), d.get("also") or []
        if not isinstance(also, list):
            raise _bad("a definition's also is not a list of terms")
        out.append(
            Term(
                " ".join(str(d["term"]).split()).upper(),
                str(d["text"]),
                str(plural) if plural else None,
                tuple(" ".join(str(a).split()) for a in also),
                str(d.get("also_join", "and")),
            )
        )
    return out


def _reasons(raw: Any) -> list[Reason] | None:
    if raw is None:
        return None
    if not isinstance(raw, list) or not all(isinstance(r, Mapping) for r in raw):
        raise _bad("declaration reasons is not a list of {reason, numbers, text}")
    return [
        Reason(
            str(r["reason"]) if r.get("reason") else None,
            _ints(r.get("numbers"), "a reason's numbers"),
            str(r["text"]) if r.get("text") else None,
        )
        for r in raw
    ]


def _filler(raw: Any) -> dict[int, list[str]]:
    out: dict[int, list[str]] = {}
    for f in raw or []:
        if (
            not isinstance(f, Mapping)
            or not isinstance(f.get("after"), int)
            or not _FILLER.fullmatch(str(f.get("text", "")).strip())
        ):
            raise _bad("filler is not a list of {after, text} filler lines")
        out.setdefault(int(f["after"]), []).append(str(f["text"]))
    return out


def _lines(raw: Any, what: str) -> tuple[str, ...]:
    if not isinstance(raw, list) or not all(isinstance(x, str) for x in raw):
        raise _bad(f"{what} is not a list of lines")
    return tuple(" ".join(x.split()) for x in raw if x.strip())


def _caption(raw: Any) -> Caption | None:
    if raw is None:
        return None
    if not isinstance(raw, Mapping):
        raise _bad("caption is not {party, case}")
    return Caption(_lines(raw.get("party") or [], "the caption's party"), _lines(raw.get("case") or [], "its case"))


def _named(raw: Any) -> dict[str, str]:
    if not isinstance(raw, Mapping) or any(k not in PLACES for k in raw):
        raise _bad(f"named is not an object of {', '.join(PLACES)}")
    return {str(k): " ".join(str(v).split()) for k, v in raw.items() if v}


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
        named=_named(raw.get("named") or {}),
        filler=_filler(raw.get("filler")),
        reasons=_reasons(d.get("reasons")),
        prior=_ints(d["prior"], "the prior-sets numbers") if d.get("prior") is not None else None,
        prior_propounded=int(d.get("prior_propounded") or 0),
        prior_text=" ".join(str(d["prior_text"]).split()) if d.get("prior_text") else None,
        caption=_caption(raw.get("caption")),
    )


def filler(text: str) -> bool:
    """A line that only fills the page: "/ / /", "///", "____"."""
    return bool(_FILLER.fullmatch(text.strip()))


__all__ = ["Caption", "Term", "Values", "filler", "parse_values"]
