"""Residual pages that copy an earlier residual page, set aside with it as cover. $0.

A residual page (billing pages aside) whose 8-word shingles are at least
``carry.COPY_SHARE`` of the way in an EARLIER residual page, in file order
then page order, is a copy of it: its lines leave the residual and are set
aside with that page as cover (``FileCut.aside``), so no window writes them
twice. The cover is always a root, a page no earlier page covered: a copy of
a copy points to the page the first copy points to, never to a set-aside
page, and a page that copies no root becomes one.

Lines the copy prints that its cover does not (a stamp, a signature, a line
added on a second print) stay residual on the copy's page: they are the
addendum, read in that page's window. A line ``signals.clean`` drops (a fax
header, a banner) or the file's furniture is no addendum. A line printing a
date its cover prints nowhere is always addendum: a copy dated for another
visit (therapy pages sharing one exercise table) keeps its own date line.

Every line still ends in exactly one kept section, set-aside section,
residual aside, or residual page (``cut.check``).
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, replace

from . import signals as S
from .carry import COPY_SHARE
from .sections import FileCut, Section

#: The kind of a residual page set aside as a copy of another.
WINDOW_COPY = "window copy"


@dataclass
class ResidualAside:
    """A residual copy page's set-aside lines and the residual page that covers it."""

    section: Section
    cover_file_id: str
    cover_file: str
    cover_page: int


def _norm(line: str) -> str:
    return " ".join(re.findall(r"[a-z]+|\d+", S.clean(line).lower()))


def _page_lines(fc: FileCut) -> dict[int, list[tuple[int, int, str]]]:
    out: dict[int, list[tuple[int, int, str]]] = {}
    for ln in fc.residual:
        if fc.residual_pages.get(ln[0]) != "billing":
            out.setdefault(ln[0], []).append(ln)
    return out


def window_copies(fcs: list[FileCut]) -> None:
    """Set aside every residual page that copies an earlier root residual page."""
    index: dict[str, list[tuple[int, int]]] = {}
    roots: dict[tuple[int, int], tuple[FileCut, set[str], set[str]]] = {}
    for fc in fcs:
        furn = next((s.furniture for s in fc.sections), frozenset())
        for p, lines in sorted(_page_lines(fc).items()):
            body = [t for _, _, t in lines if t.strip() not in furn]
            mine = S.shingles(S.clean("\n".join(body)))
            if not mine:
                continue
            hits = Counter(at for sh in mine for at in index.get(sh, ()))
            best = min(hits.items(), key=lambda kv: (-kv[1], kv[0])) if hits else None
            if best is not None and best[1] >= COPY_SHARE * len(mine):
                cfc, have, dates = roots[best[0]]
                _set_aside(fc, p, lines, furn, cfc, best[0][1], have, dates)
                continue
            at = (fc.file_index, p)
            # its furniture too: a copy prints it
            roots[at] = (
                fc,
                {n for _, _, t in lines if (n := _norm(t))},
                {d for _, _, t in lines for d in S.dates_in(t)},
            )
            for sh in mine:
                index.setdefault(sh, []).append(at)


def _set_aside(
    fc: FileCut,
    p: int,
    lines: list[tuple[int, int, str]],
    furn: frozenset[str],
    cfc: FileCut,
    cp: int,
    have: set[str],
    dates: set[str],
) -> None:
    """Page `p`'s lines out of the residual, but its addendum (lines the cover lacks,
    and every line printing a date the cover does not)."""
    keep = {(q, i) for q, i, t in lines if t.strip() not in furn
            and (((n := _norm(t)) and n not in have) or set(S.dates_in(t)) - dates)}  # fmt: skip
    take = [ln for ln in lines if (ln[0], ln[1]) not in keep]
    if not take:
        return
    gone = {(q, i) for q, i, _ in take}
    fc.residual = [ln for ln in fc.residual if (ln[0], ln[1]) not in gone]
    if not keep:
        fc.residual_pages.pop(p, None)
    left = [replace(u, lines=[ln for ln in u.lines if (ln[0], ln[1]) not in gone]) for u in fc.undated]
    fc.undated = [u for u in left if any(t.strip() for _, _, t in u.lines)]
    sec = Section(fc.file_index, fc.file, None, WINDOW_COPY, None, take)
    sec.sid, sec.furniture = f"f{fc.file_index:03d}w{p:04d}", furn
    fc.aside.append(ResidualAside(sec, str(cfc.file["id"]), cfc.name, cp))
