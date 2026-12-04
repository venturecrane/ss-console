"""Residual pages that belong to a kept visit, taken out of the residual. $0.

Two kinds, each moved whole into a visit as a section of its own:

* An undated continuation (``continuations``): an undated page at most CARRY
  pages after a page kept in a visit, in the same file, joins the visit of
  that kept page. The running section did not carry it because a page in
  between was refused (two accepted dates, another facility with no date)
  and that ends the running section; nothing ran when the page came. Never
  across a document start or a billing page, and never a page that prints
  a service date of another day or names another facility on its letterhead.
* A copy (``copies``): an undated residual page sharing at least COPY_SHARE
  of its 8-word shingles with one page kept in a visit joins that page's
  visit, where ``prints.choose`` sets it aside with its cover and keeps the
  lines the cover does not print as an addendum.
* A dated care page (``dated_care``, after the visits are grouped): a
  residual page with a care heading or sentence (``listing.CARE``) printing
  exactly one date (a birth-date line aside), where exactly one visit of that
  date has a kept page in the same file, joins that visit. Never when two
  visits of the date have pages in the file, never across files, never a
  page naming another facility on its letterhead.

Every line still ends in exactly one kept section, set-aside section with a
cover, or residual page (``cut.check``).
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import replace
from typing import TYPE_CHECKING, Any, Iterable

from . import labels as L, sessions as SN, signals as S
from .prints import COPY
from .sections import FileCut, Section

if TYPE_CHECKING:
    from .cut import Visit

#: An undated page at most this many pages after a kept page continues it.
CARRY = 3
#: A residual page sharing at least this share of its shingles with one kept page is a copy of it.
COPY_SHARE = 0.8

Lines = list[tuple[int, int, str]]


def continuations(
    sections: list[Section],
    held: dict[int, Lines],
    whole: dict[int, str],
    starts: set[int],
    labels: dict[int, L.Label],
    canon: Any = None,
) -> None:
    """Each undated held page within CARRY pages after a kept page joins that
    page's section's visit, as a section of its own (the module's guards)."""
    owner: dict[int, Section] = {}
    for s in sorted(sections, key=lambda s: s.start):
        owner.update((p, s) for p, _, _ in s.lines)
    joined = False
    for p in sorted(held):
        back = next((k for k in range(p - 1, p - CARRY - 1, -1) if k in owner), None)
        if back is None or p in whole or not any(t.strip() for _, _, t in held[p]):
            continue
        if _starts(p, labels, starts) or ((lab := labels.get(p)) is not None and lab.dates):
            continue
        if any(whole.get(k) == "billing" or _starts(k, labels, starts) for k in range(back + 1, p)):
            continue
        sec = owner[back]
        text = "\n".join(t for _, _, t in held[p])
        if _another_place(S.brand(text, canon) or S.facility(text, canon), sec.facility) or _another_date(
            held[p], sec.date
        ):
            continue
        new = Section(sec.file_index, sec.file, sec.date, "continued", sec.facility)
        new.lines.extend(held.pop(p))
        sections.append(new)
        owner[p] = new
        joined = True
    if joined:
        sections.sort(key=lambda s: s.start)


def _starts(page: int, labels: dict[int, L.Label], starts: set[int]) -> bool:
    """A document starts on `page`: its reader says so, or (unlabelled) its title does."""
    lab = labels.get(page)
    return lab.starts_document if lab is not None else page in starts


def _another_place(page_facility: str | None, facility: str | None) -> bool:
    a, b = S.facility_key(page_facility or ""), S.facility_key(facility or "")
    return bool(a and b and a != b and not S.near(a, b) and not S.same_place(a, b))


def _another_date(lines: Lines, date: str | None) -> bool:
    """A service or session heading line on the page states another date than `date`."""
    texts = [t for _, _, t in lines]
    for i, t in enumerate(texts):
        before = next((b for b in reversed(texts[:i]) if b.strip()), "")
        op = S.opening(t, before, top=True)
        d = op.date if op is not None else SN.heading_date(t)
        if d is not None and d != date:
            return True
    return False


def copies(fcs: list[FileCut]) -> None:
    """Each undated residual page that is a copy of one kept page (COPY_SHARE of
    its shingles) joins that page's section's visit as a section of its own."""
    index: dict[str, list[tuple[int, int]]] = {}
    cover: dict[tuple[int, int], Section] = {}
    for fc in fcs:
        on: dict[int, list[str]] = {}
        most: dict[int, Counter[int]] = {}
        for k, s in enumerate(fc.sections):
            for p, _, t in s.lines:
                if t.strip() not in s.furniture:
                    on.setdefault(p, []).append(t)
                most.setdefault(p, Counter())[k] += 1
        for p, texts in on.items():
            at = (fc.file_index, p)
            cover[at] = fc.sections[most[p].most_common(1)[0][0]]
            for sh in S.shingles(S.clean("\n".join(texts))):
                index.setdefault(sh, []).append(at)
    for fc in fcs:
        furn = next((s.furniture for s in fc.sections), frozenset())
        found = []
        for p in sorted(p for p, why in fc.residual_pages.items() if why == "undated"):
            mine = S.shingles(S.clean("\n".join(t for q, _, t in fc.residual if q == p and t.strip() not in furn)))
            hits = Counter(at for sh in mine for at in index.get(sh, ()))
            if not hits:
                continue
            at, n = min(hits.items(), key=lambda kv: (-kv[1], kv[0]))
            if n >= COPY_SHARE * len(mine):
                found.append((p, cover[at]))
        for p, of in found:
            sec = residual_section(fc, [p], str(of.date), of.facility or "")
            if sec is not None:
                fc.sections.append(replace(sec, kind=COPY))
        fc.sections.sort(key=lambda s: s.start)


#: A birth-date line prints a date that is never a date of service.
_BIRTH = re.compile(r"(?i)\b(?:dob|d\.o\.b|date of birth|birth ?date|born)\b")


def dated_care(visits: list[Visit], fcs: list[FileCut], canon: Any = None) -> bool:
    """Each undated residual care page printing one date that exactly one visit
    with a kept page in its file holds joins that visit (the module's guards).
    True when any page joined (the caller re-chooses the visits' prints)."""
    from .listing import CARE

    joined = False
    for fc in fcs:
        here: dict[str, list[Visit]] = {}
        for v in visits:
            if any(s.file_index == fc.file_index for s in v.prints.kept):
                here.setdefault(v.date, []).append(v)
        copied = {p for a in fc.aside for p, _, _ in a.section.lines}
        text: dict[int, list[str]] = {}
        for p, _, t in fc.residual:
            text.setdefault(p, []).append(t)
        for p in sorted(text):
            page = "\n".join(text[p])
            if fc.residual_pages.get(p) != "undated" or p in copied or not CARE.search(page):
                continue
            dates = S.dates_in("\n".join(t for t in S.clean(page).splitlines() if not _BIRTH.search(t)))
            hits = here.get(dates[0], []) if len(dates) == 1 else []
            if len(hits) != 1 or _another_place(S.brand(page, canon) or S.facility(page, canon), hits[0].facility):
                continue
            v = hits[0]
            sec = residual_section(fc, [p], v.date, v.facility)
            if sec is None:
                continue
            fc.sections.append(sec)
            v.members.append(sec)
            v.members.sort(key=lambda s: (s.file_index, s.start))
            joined = True
        fc.sections.sort(key=lambda s: s.start)
    return joined


def residual_section(fc: FileCut, pages: Iterable[int], date: str, facility: str) -> Section | None:
    """The undated residual pages `pages` of `fc`, out of the residual, as one section of `date`."""
    take = sorted({int(p) for p in pages if fc.residual_pages.get(int(p)) == "undated"})
    lines = [ln for ln in fc.residual if ln[0] in take]
    if not lines:
        return None
    fc.residual = [ln for ln in fc.residual if ln[0] not in take]
    for p in take:
        fc.residual_pages.pop(p, None)
    gone = {(p, i) for p, i, _ in lines}
    left = [replace(u, lines=[ln for ln in u.lines if (ln[0], ln[1]) not in gone]) for u in fc.undated]
    fc.undated = [u for u in left if any(t.strip() for _, _, t in u.lines)]
    sec = Section(fc.file_index, fc.file, date, "residual", facility or None, lines, {date}, heads={date})
    sec.sid = f"f{fc.file_index:03d}r{take[0]:04d}"
    sec.furniture = next((s.furniture for s in fc.sections), frozenset())
    return sec
