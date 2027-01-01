"""Which boxes a new set of form interrogatories checks: the firm's own served
sets decide, by code (2026-12-13).

The candidates are the firm's stocked sets (``stocked.Stocked``) for the task's
kind of case (not known, or not checked: the set holds, never widened to every
stocked set), read through each copy's own layout; a set on an earlier
revision speaks only for the boxes ``revision_map`` carries across. When the
answering party's kind (person or company) is known and at least ``FLOOR``
candidate sets asked that kind, only those decide; otherwise every candidate of
the case kind does.

A box is checked only when at least ``FLOOR`` candidate sets have a say on it
and a strict majority of them check it, and left empty only when a strict
majority leave it empty. A box with fewer sets than the floor, or a tie, holds
the set as ``form_pattern_unsettled``, naming the boxes. The Sec. 4(a)
definition box follows the same majority; a majority for the firm's own
definition (4(a)(2)) holds as ``form_definition_custom`` (its text is the
firm's to write). 17.1 follows the majority like every other box: no rule of
ours is added to the firm's.

The result must pass the printed form's own rules (``disc001.rules``) and
leave the gate a box on and a box off for its control pair, or it holds.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from . import disc001, form_fill, form_gate, revision_map
from .catalog import Catalogue, load
from .stocked import Hold, SetRead, Stocked, read

FLOOR = 3
UNSETTLED = "form_pattern_unsettled"
CUSTOM_DEFINITION = "form_definition_custom"
DEFINE_YOURS = disc001.DEFINE_YOURS


@dataclass(frozen=True)
class Pattern:
    boxes: tuple[str, ...]  # checked, in form order
    sets: int  # how many sets decided


def candidates(reads: Sequence[SetRead], case_class: str | None, answering_kind: str | None) -> list[SetRead]:
    """The sets that decide: the case kind's, narrowed to the answering party's
    kind when that leaves at least ``FLOOR``."""
    pool = [r for r in reads if case_class is None or r.stocked.case_class == case_class]
    if answering_kind is not None:
        narrow = [r for r in pool if r.stocked.answering_kind == answering_kind]
        if len(narrow) >= FLOOR:
            return narrow
    return pool


#: The kind of answering party a section's printed title is about ("General
#: Background Information, Individual" and "Business Entity", after a dash).
KIND_TITLE_WORDS = {"person": "individual", "company": "business entity"}


def kind_sections(cat: Catalogue) -> dict[str, str]:
    """section number -> the answering party's kind its printed title names."""
    out: dict[str, str] = {}
    for sec in cat.sections:
        tail = sec.title.replace("\u2014", "-").rsplit("-", 1)[-1].strip().casefold()
        for kind, words in KIND_TITLE_WORDS.items():
            if tail == words:
                out[sec.number] = kind
    return out


def _voters(
    key: str,
    carried: Sequence[tuple[str | None, revision_map.Carried]],
    kinds: dict[str, str],
    cur: Catalogue,
    kind: str | None,
) -> list[revision_map.Carried] | None:
    """The sets with a say on ``key``; None when it cannot be decided at all.
    A box of a section about one kind of party (2.x individual, 3.x business)
    is decided only by sets that asked the task's kind of party, so a person is
    never asked a company's questions because the firm stocked more company
    sets; with the task's kind unknown, only when every set asked one kind."""
    say = [(k, c) for k, c in carried if key in c.voting]
    if not cur.has(key) or cur.get(key).section not in kinds:
        return [c for _, c in say]
    if kind is not None:
        return [c for k, c in say if k == kind]
    return [c for _, c in say] if len({k for k, _ in say}) <= 1 else None


def decide(pool: Sequence[SetRead], cur: Catalogue, answering_kind: str | None = None) -> Pattern | Hold:
    carried = [(r.stocked.answering_kind, revision_map.to_current(r.on, r.cat, cur)) for r in pool]
    kinds = kind_sections(cur)
    on: list[str] = []
    unsettled: list[str] = []
    for key in cur.box_keys:
        voters = _voters(key, carried, kinds, cur, answering_kind)
        if voters is None:
            unsettled.append(key)
            continue
        yes = sum(1 for c in voters if key in c.on)
        no = len(voters) - yes
        if len(voters) < FLOOR or yes == no:
            unsettled.append(key)
        elif yes > no:
            on.append(key)
    if unsettled:
        return Hold(UNSETTLED, boxes=tuple(unsettled))
    if DEFINE_YOURS in on:
        return Hold(CUSTOM_DEFINITION, boxes=(DEFINE_YOURS,))
    boxes = tuple(k for k in cur.box_keys if k in on)
    if sum(1 for b in boxes if b in cur.definition_boxes) != 1:
        return Hold(UNSETTLED, boxes=tuple(cur.definition_boxes))
    if disc001.rules(cur, {}, boxes):  # no interrogatory checked
        return Hold(UNSETTLED)
    planned = form_fill.Planned("", {}, boxes)
    if form_gate.control_boxes(planned, disc001.spec(cur)) is None:
        return Hold(UNSETTLED, boxes=boxes)
    return Pattern(boxes, len(pool))


def choose(
    stocked: Sequence[Stocked], case_class: str | None, answering_kind: str | None, cur: Catalogue | None = None
) -> Pattern | Hold:
    """The boxes a new set checks, or the hold that names the boxes in doubt."""
    cur = cur or load()
    if case_class is None:  # the kind of case not known or not checked: never every stocked set
        return Hold(UNSETTLED)
    reads = [r for r in (read(s) for s in stocked) if r is not None]
    pool = candidates(reads, case_class, answering_kind)
    if len(pool) < FLOOR:
        return Hold(UNSETTLED)
    return decide(pool, cur, answering_kind)


__all__ = ["CUSTOM_DEFINITION", "FLOOR", "UNSETTLED", "Pattern", "candidates", "choose", "decide"]
