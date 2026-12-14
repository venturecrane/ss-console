"""Which boxes of an earlier DISC-001 revision are the same question on the
current one, decided by code from the two forms' printed texts (2026-12-13).

The firm served its form interrogatories on Rev. January 1, 2008 for years, and
those sets are evidence of which boxes it checks. A box of the earlier revision
counts for a box of the current one ONLY when its printed question text, as the
catalogue reads it from the court's own PDF (whitespace normalised, line-end
hyphenation repaired), is exactly the text of one current interrogatory; a
Sec. 4(a) definition box counts only when its printed definition is exactly the
current one. A wording change of any size (a comma, "upon" for "on") is a
mismatch and the box is excluded, never assumed to be the same question: the
earlier set then has no say on that box.

``number_map(old, new)`` is that map; ``to_current(boxes, old, new)`` carries a
set's checked boxes across and says which boxes the set has a say on.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from .catalog import Catalogue, load


def _definition_text(cat: Catalogue, box: str) -> str | None:
    """The printed definition beside a Sec. 4(a) box: "4(a)(1)" is "a(1)"."""
    label = box[1:].replace("(a)", "a", 1) if box.startswith("4(a)") else ""
    return dict(cat.definitions).get(label)


def number_map(old: Catalogue, new: Catalogue) -> dict[str, str]:
    """old box key -> new box key, for boxes whose printed text is exactly one
    new box's; every other old box is left out."""
    if old.revision == new.revision:
        return {k: k for k in new.box_keys}
    by_text: dict[str, list[str]] = {}
    for i in new.interrogatories:
        by_text.setdefault(i.text, []).append(i.number)
    out: dict[str, str] = {}
    for i in old.interrogatories:
        hits = by_text.get(i.text, [])
        if len(hits) == 1:
            out[i.number] = hits[0]
    for box in old.definition_boxes:
        text = _definition_text(old, box)
        same = [b for b in new.definition_boxes if text is not None and _definition_text(new, b) == text]
        if len(same) == 1:
            out[box] = same[0]
    return out


@dataclass(frozen=True)
class Carried:
    """One set's boxes on the current revision: those it checks, and those it has a say on."""

    on: frozenset[str]
    voting: frozenset[str]


def to_current(boxes: Iterable[str], old: Catalogue, new: Catalogue | None = None) -> Carried:
    """A set's checked boxes on ``old``, carried to ``new`` (the current revision)."""
    new = new or load()
    mapping = number_map(old, new)
    on = frozenset(mapping[b] for b in boxes if b in mapping)
    return Carried(on, frozenset(mapping.values()))


__all__ = ["Carried", "number_map", "to_current"]
