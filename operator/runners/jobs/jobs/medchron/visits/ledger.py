"""Where every page goes once visits carry their relation, and the words it projects. $0.

Each page of each file is in a TREATMENT visit, a HISTORY visit, set aside
as a repeat print, listed and left out (``listing``, ``layout.left_out``), a
residual window (a listed page of a kind the writer still reads,
``layout.KEPT_KINDS``, too), or billing (left out, in no window). A page cut between two places (a page of two sessions, a
page whose top rides with one visit and whose rest is residual) is counted
in each and reported as split; a page in none breaks the ledger.

Projected words: a TREATMENT visit at TREATMENT_WORDS per kept page, a
HISTORY visit at its short entry's words (``relation.short_entry``), a
window page at WINDOW_WORDS; a listed or billing page prints nothing.
"""

from __future__ import annotations

from collections import Counter
from typing import TYPE_CHECKING

from . import relation as RL
from .layout import KEPT_KINDS
from .listing import Listed, listed_pages, no_care_pages
from .record import set_aside_pages

if TYPE_CHECKING:
    from .cut import Cut

TREATMENT_WORDS = 26.2
WINDOW_WORDS = 45.4
PLACES = ("treatment", "history", "set aside", "listed", "window", "billing")


def places(c: Cut, decisions: dict[str, RL.Decision], listed: list[Listed]) -> dict[tuple[str, int], set[str]]:
    """(file id, page) -> the places its lines are in."""
    out: dict[tuple[str, int], set[str]] = {}
    for fc in c.files:
        fid = str(fc.file["id"])
        for p, _ in fc.every:
            out.setdefault((fid, p), set())
    for v in c.visits.values():
        where = decisions[v.vid].relation
        for s in [*v.prints.kept, *(ad.section for ad in v.prints.addenda)]:
            for p in s.pages:
                out[(s.file_id, p)].add(where)
    for key in set_aside_pages(c):
        out[key].add("set aside")
    for fc in c.files:
        for ra in fc.aside:  # a window copy whose addendum stays residual is split, set aside and window
            for p in ra.section.pages:
                out[(str(fc.file["id"]), p)].add("set aside")
    gone = listed_pages([r for r in listed if r.kind not in KEPT_KINDS])
    for fc in c.files:
        fid = str(fc.file["id"])
        for p in {p for p, _, _ in fc.residual}:
            if (fid, p) in gone:
                out[(fid, p)].add("listed")
            else:
                out[(fid, p)].add("billing" if fc.residual_pages.get(p) == "billing" else "window")
    return out


def lines(c: Cut, decisions: dict[str, RL.Decision], listed: list[Listed]) -> list[str]:
    """The counts ``measure --relation`` prints: no record text."""
    rel = Counter(d.relation for d in decisions.values())
    out = [f"relation: {rel[RL.TREATMENT]} treatment visits, {rel[RL.HISTORY]} history visits"]
    out += [f"  {rule}: {n}" for rule, n in RL.counts(decisions).items()]
    where = places(c, decisions, listed)
    by: Counter[str] = Counter()
    for got in where.values():
        by.update(got)
    none = sum(1 for got in where.values() if not got)
    split = sum(1 for got in where.values() if len(got) > 1)
    out.append("pages: " + ", ".join(f"{p} {by[p]}" for p in PLACES) + f"; {len(where)} pages in all")
    out.append(
        f"ledger: {none} pages in no place, {split} pages split between places ({'holds' if not none else 'BROKEN'})"
    )
    treat = sum(1 for got in where.values() if "treatment" in got)
    hist = sum(len(RL.short_entry(v, decisions[v.vid]).split()) for v in c.visits.values()
               if decisions[v.vid].relation == RL.HISTORY)  # fmt: skip
    win = sum(1 for got in where.values() if "window" in got)
    words = {"treatment": treat * TREATMENT_WORDS, "history": hist, "windows": win * WINDOW_WORDS}
    other = len(no_care_pages(listed))
    out.append(f"no-care pages listed: {other} (relation.json no_care_pages)")
    out.append("projected words: " + ", ".join(f"{k} {round(v):,}" for k, v in words.items())
               + f"; total {round(sum(words.values())):,}")  # fmt: skip
    return out


def ledger_holds(c: Cut, decisions: dict[str, RL.Decision], listed: list[Listed]) -> bool:
    return all(places(c, decisions, listed).values())
