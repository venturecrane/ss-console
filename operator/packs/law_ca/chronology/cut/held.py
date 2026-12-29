"""A file's held pages after its walk: the ones a kept visit takes, and the runs no date keys. $0.

A copy of the old route's held-page rules (``tasks.medchron.visits.sections``), unchanged.

* ``one_visit``: a file whose every keyed page keys to one visit takes its undated residual pages after
  its first keyed page (an after-visit summary, a medication sheet, a garbled page) into that visit; a
  file whose keyed pages span two or more visits keeps them residual. Billing and non-record pages and
  pages with dates of their own stay where they are.
* then undated continuations (``carry.continuations``).
* ``undated_runs``: the held pages that are not billing or non-record, in runs: a run ends at a page gap
  (a dated note, a billing page) or where a new document begins. Each is a section no date keys.
"""

from __future__ import annotations

from typing import Any

from packs.law_ca.chronology.cut import labels as L, signals as S
from packs.law_ca.chronology.cut.sections import Lines, Page, Section


def take_held(
    sections: list[Section],
    held: dict[int, Lines],
    whole: dict[int, str],
    starts: set[int],
    labels: dict[int, L.Label],
    canon: Any,
) -> None:
    """Held pages a kept visit takes: a one-visit file's undated pages (``one_visit``), then undated
    continuations (``carry.continuations``)."""
    from packs.law_ca.chronology.cut.carry import continuations  # carry builds on sections

    one_visit(sections, held, whole, labels)
    continuations(sections, held, whole, starts, labels, canon)


def one_visit(
    sections: list[Section], held: dict[int, Lines], whole: dict[int, str], labels: dict[int, L.Label]
) -> None:
    """A one-visit file's undated residual pages after its first keyed page join that visit (the module)."""
    if not sections or len({(s.date, S.facility_key(s.facility or "")) for s in sections}) != 1:
        return
    one = sections[0]
    first = min(p for s in sections for p in s.pages)
    joined = False
    for page in sorted(held):
        lab = labels.get(page)
        if page < first or page in whole or (lab is not None and lab.dates) or not held[page]:
            continue
        if set(S.dates_in(S.FAX_HEADER.sub("", "\n".join(t for _, _, t in held[page])))) - {one.date}:
            continue  # it prints another date ("Health summary as of ..."): not this visit's page
        new = Section(one.file_index, one.file, one.date, "page", one.facility)
        new.lines.extend(held.pop(page))
        sections.append(new)
        joined = True
    if joined:
        sections.sort(key=lambda s: s.lines[0][:2] if s.lines else (0, 0))


def file_text(pages: list[Page]) -> str:
    """The file's text as the old route held it: each page under its page mark."""
    return "\n".join(f"[p.{pg.number}]\n{pg.text}" for pg in pages)


def undated_runs(
    file_index: int,
    f: dict[str, Any],
    pages: list[Page],
    held: dict[int, Lines],
    whole: dict[int, str],
    starts: set[int],
    furn: frozenset[str],
    canon: Any,
) -> list[Section]:
    """The held pages that are not billing or non-record, in runs (the module)."""
    text_of = {pg.number: pg.text for pg in pages}
    runs: list[list[int]] = []
    for p in sorted(p for p in held if p not in whole):
        if runs and runs[-1][-1] == p - 1 and p not in starts:
            runs[-1].append(p)
        else:
            runs.append([p])
    out = []
    for run in runs:
        lines = [ln for p in run for ln in held[p]]
        if not any(t.strip() for _, _, t in lines):
            continue
        fac = S.facility(text_of.get(run[0], ""), canon) or S.facility(file_text(pages), canon) or None
        sec = Section(file_index, f, None, "undated", fac, lines)
        sec.furniture = furn
        sec.sid = f"f{file_index:03d}u{len(out) + 1:03d}"
        out.append(sec)
    return out
