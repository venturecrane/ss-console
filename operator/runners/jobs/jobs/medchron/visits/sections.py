"""One file's lines cut into sections, each opened by its own dated heading. $0.

A section is the run of lines from one opening line (``signals.opening``) to
the next, in one file; it may start or end mid-page, so one cumulative therapy
page that prints "Visit 5, 04/02/2025" and "Visit 6, 04/09/2025" becomes two
sections by line range. A heading opens a section only when its date is not
among the running section's dates (an EMR prints its note header, date and
all, on every page) or when the page's letterhead names another facility.

Every line of the file lands in exactly one place: a section, or a residual
page (a billing page, a non-record page such as a fax cover, or a page ahead
of the file's first dated heading, which no date keys). The residual is whole
pages, read by the writer in windows as every page was before visits
existed. The lines above a page's first heading ride with that heading's
section when no section is running; a later heading takes the heading lines
above it at the top of its page (a letterhead, a stay banner, "Progress Note").

A line's address is (page, line number in the file's text), counting from 0
in ``text.splitlines()``; page-mark lines are no one's.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from ...filing import full_name
from .. import windows as WN
from ..update import noteheading as NH
from ..update.select import PAGE_MARK
from . import labels as L, sessions as SN, signals as S

#: (page number, line number in the file's text): where one line of a file is.
Addr = tuple[int, int]


@dataclass
class Section:
    """A run of one file's lines keyed by one dated heading (date None: code could not date it)."""

    file_index: int
    file: dict[str, Any]
    date: str | None
    kind: str
    facility: str | None
    lines: list[tuple[int, int, str]] = field(default_factory=list)
    #: Every date a heading inside the section stated (the running dates).
    dates: set[str] = field(default_factory=set)
    sid: str = ""
    #: Lines its file prints at the head of many pages (``furniture``).
    furniture: frozenset[str] = frozenset()
    #: The dates of the heading lines it holds: its own opening and the
    #: per-page headers repeating it. Never another date (``cut.check``).
    heads: set[str] = field(default_factory=set)

    @property
    def name(self) -> str:
        return full_name(self.file)

    @property
    def file_id(self) -> str:
        return str(self.file["id"])

    @property
    def pages(self) -> tuple[int, ...]:
        return tuple(sorted({p for p, _, _ in self.lines}))

    @property
    def page(self) -> int:
        return self.lines[0][0] if self.lines else 0

    @property
    def line_range(self) -> tuple[int, int]:
        """(first line, last line + 1) in the file's ``splitlines()``."""
        return (self.lines[0][1], self.lines[-1][1] + 1) if self.lines else (0, 0)

    @property
    def text(self) -> str:
        return "\n".join(t for _, _, t in self.lines)

    @property
    def start(self) -> Addr:
        return (self.lines[0][0], self.lines[0][1]) if self.lines else (0, 0)

    def addrs(self) -> set[Addr]:
        return {(p, i) for p, i, _ in self.lines}

    def body(self, furniture: frozenset[str] | None = None) -> str:
        """The section's words without page furniture (its file's, or the set
        given: a visit compares its prints with the union of theirs, so both
        sides of a comparison lose the same lines)."""
        drop = self.furniture if furniture is None else furniture
        return "\n".join(t for _, _, t in self.lines if t.strip() not in drop)

    def chars(self) -> int:
        return sum(len(t) + 1 for _, _, t in self.lines)


@dataclass
class FileCut:
    """One file's sections and residual pages (with why each went there)."""

    file_index: int
    file: dict[str, Any]
    sections: list[Section]
    #: Every line of every residual page.
    residual: list[tuple[int, int, str]]
    #: page -> why the page is residual ("billing", "nonrecord", "undated").
    residual_pages: dict[int, str]
    #: Every line address of the file, for the partition invariant.
    every: list[Addr]
    #: Each run of residual pages that hold words (no opening line and no
    #: accepted label date keys them), as a section no date keys.
    undated: list[Section] = field(default_factory=list)
    #: page -> its accepted label (``labels``), for the pages a reader labelled.
    labels: dict[int, L.Label] = field(default_factory=dict)
    #: Residual pages set aside as copies of an earlier residual page (``window_copies``).
    aside: list[Any] = field(default_factory=list)

    @property
    def name(self) -> str:
        return full_name(self.file)


#: A line among a page's first EDGE letterhead lines (``signals.letterhead``),
#: printed so on at least REPEAT pages of its file (or half of a short
#: file's), is page furniture: a letterhead one export lays out differently
#: from another. Only the head of a page: a nurse's signature at the foot of
#: many pages is record.
EDGE, REPEAT = 3, 3
#: A heading line a later section takes from the top of its page: short, and
#: not a sentence (a letterhead, "Progress Note", a stay banner).
HEADING_MAX = 80
#: A page's first TOP_LINES inked lines are always its top, however short the page
#: (a one-paragraph report's "Exam Date:" line sits below its letterhead).
TOP_LINES = 8
#: A page title: the first top line that is not furniture and carries no
#: digit, all capitals ("NURSING NOTES", "HEALTH SUMMARY", "PATIENT EDUCATION").
TITLE = re.compile(r"^[A-Z][A-Z &/,'()\-.]{3,58}[A-Z)]$")
CONTINUED = re.compile(r"(?i)\bcont(?:inued|'?d|\.)?(?:\b|$)")
#: A title made only of a note's own part names ("ASSESSMENT AND PLAN",
#: "PHYSICAL EXAM") heads the next page of the same note, never a new document.
_PART_WORD = (
    r"assessment|plan|impression|findings|examination|exam|physical|history|of|present|illness|hpi|"
    r"review|systems|ros|medications|allergies|diagnos[ie]s|procedure|technique|subjective|objective|"
    r"disposition|ed|hospital|course|recommendations|instructions|chief|complaint|vital|signs|plan of care"
)
NOTE_PART = re.compile(rf"(?i)^(?:(?:{_PART_WORD})(?:\s*(?:and|&|/|,)?\s*))+$")


#: A top line on at least MASTHEAD of a file's pages is its masthead (the
#: facility's name), never a page title.
MASTHEAD = 0.8


def masthead(pages: list[WN.Page]) -> frozenset[str]:
    seen: dict[str, int] = {}
    for pg in pages:
        for ln in {t.strip() for t in pg.text.split("\n") if t.strip()}:
            seen[ln] = seen.get(ln, 0) + 1
    return frozenset(ln for ln, n in seen.items() if len(pages) > 1 and n >= MASTHEAD * len(pages))


def page_title(top: list[str], mast: frozenset[str], facility: str | None = None) -> str | None:
    """The page's title, or None (a narrative page, a blank page). The
    facility's own name on its letterhead is never a title."""
    fk = S.facility_key(facility or "")
    for ln in top:
        t = ln.strip()
        if not t or t in mast or any(ch.isdigit() for ch in t) or (fk and fk in S.facility_key(t)):
            continue
        return t if TITLE.match(t) else None
    return None


def new_document(title: str | None, running: str | None, dated: bool) -> bool:
    """A page with no dated heading whose title names another document than the
    running section's (not a "(continued)" page of it) starts a document no
    date keys: it never rides into the visit above it (plan, "Sections code
    cannot date"). The fallback when a page has no label."""
    return (
        bool(title)
        and not dated
        and title != running
        and not CONTINUED.search(title or "")
        and not NOTE_PART.match(title or "")
    )


def furniture(pages: list[WN.Page]) -> frozenset[str]:
    seen: dict[str, int] = {}
    for pg in pages:
        for ln in set(S.letterhead(pg.text)[:EDGE]):
            seen[ln] = seen.get(ln, 0) + 1
    need = min(REPEAT, max(2, (len(pages) + 1) // 2))
    return frozenset(ln for ln, n in seen.items() if n >= need and len(pages) > 1)


def _inked_before(lines: list[str], i: int) -> str:
    for j in range(i - 1, -1, -1):
        if lines[j].strip():
            return lines[j]
    return ""


def _headingish(line: str) -> bool:
    t = line.strip()
    return not t or (len(t) <= HEADING_MAX and not t.endswith((".", ",", ";")))


def page_lines(txt: str, pages: list[WN.Page]) -> list[list[tuple[int, str]]]:
    """Per page, its (line number, line) in the file's text, page-mark lines left out."""
    all_lines = txt.splitlines()
    starts = [txt.count("\n", 0, pg.start) for pg in pages]
    ends = starts[1:] + [len(all_lines)]
    return [
        [(n, all_lines[n]) for n in range(a, min(b, len(all_lines))) if not PAGE_MARK.match(all_lines[n])]
        for a, b in zip(starts, ends)
    ]


def cut_file(
    file_index: int, f: dict[str, Any], txt: str, cfg: Any, canon: Any, labels: L.LabelsFor | None = None
) -> FileCut:
    """The file's text (``text/<id>.txt``) cut into sections and residual pages:
    a page with an opening line (``signals.opening``) by its lines, else by its
    label (``_by_label``), else by its page title (``new_document``)."""
    pages = WN.pages_of(txt)
    if not pages:  # no page marks (a word-processing file): the file is one page 1
        pages = [WN.Page(1, 0, len(txt), txt)]
    record = [pg for pg in pages if not S.residual_page(pg.text, cfg)]
    page_labels = labels(f, record, canon) if labels is not None and record else {}
    sections: list[Section] = []
    whole: dict[int, str] = {}
    held: dict[int, list[tuple[int, int, str]]] = {}  # residual pages' lines
    every: list[Addr] = []
    cur: Section | None = None
    furn, mast = furniture(pages), masthead(pages)
    title: str | None = None  # the running document's page title
    starts: set[int] = set()  # pages where an undated document begins
    for pg, numbered in zip(pages, page_lines(txt, pages)):
        every.extend((pg.number, n) for n, _ in numbered)
        why = S.residual_page(pg.text, cfg)
        if why:
            whole[pg.number] = why
            held[pg.number] = [(pg.number, n, ln) for n, ln in numbered]
            continue
        lab = page_labels.get(pg.number)
        fac, top, summary, named, dated = _page_facts(pg, numbered, canon, mast, lab)
        prev, title = title, (named if named and not CONTINUED.search(named) else title)
        if not dated and lab is not None:
            cur = _by_label(lab, pg.number, numbered, fac, cur, sections, held, starts, file_index, f, canon)
            continue
        if lab is None and new_document(named, prev, dated):
            cur = None  # this page starts a document no date keys: it does not ride into the note above
            starts.add(pg.number)
        cur, here = _by_lines(pg.number, numbered, top, summary, fac, cur, sections, file_index, f)
        if cur is None:
            held[pg.number] = here
    _take_held(sections, held, whole, starts, page_labels, canon)
    residual = [ln for p in sorted(held) for ln in held[p]]
    undated = _undated_runs(file_index, f, txt, pages, held, whole, starts, furn, canon)
    for p in sorted(held):
        whole.setdefault(p, "undated")
    for k, s in enumerate(sections, 1):
        s.furniture = furn
        s.sid = f"f{file_index:03d}s{k:03d}"
    return FileCut(file_index, f, sections, residual, whole, every, undated, page_labels)


def _by_lines(
    page: int,
    numbered: list[tuple[int, str]],
    top: Any,
    summary: Any,
    fac: str | None,
    cur: Section | None,
    sections: list[Section],
    file_index: int,
    f: dict[str, Any],
) -> tuple[Section | None, list[tuple[int, int, str]]]:
    """One dated page cut by its opening lines (``cut_file``): (the section
    running at its end, the page's lines above its first heading)."""
    lines = [ln for _, ln in numbered]
    here: list[tuple[int, int, str]] = []  # this page's lines above its first heading
    opened = False
    for i, (n, ln) in enumerate(numbered):
        op = S.opening(ln, _inked_before(lines, i), top=ln in top, summary=summary)
        if op is not None and cur is not None and op.date == cur.date and fac == cur.facility:
            cur.heads.add(op.date)
            op = None  # a per-page header repeating the running note's own date, never another date it printed
        if op is not None:
            new = Section(file_index, f, op.date, op.kind, fac)
            new.dates.add(op.date)
            new.heads.add(op.date)
            if not opened and here and (cur is None or all(_headingish(t) for _, _, t in here)):
                if cur is not None:
                    del cur.lines[len(cur.lines) - len(here) :]
                new.lines.extend(here)
            cur, opened = new, True
            sections.append(cur)
            cur.lines.append((page, n, ln))
            continue
        if not opened:
            here.append((page, n, ln))
        if cur is None:
            continue
        if (o2 := S.opening(ln, _inked_before(lines, i), top=True)) is not None:
            cur.dates.add(o2.date)
        cur.lines.append((page, n, ln))
    return cur, here


def _page_facts(
    pg: WN.Page, numbered: list[tuple[int, str]], canon: Any, mast: frozenset[str], lab: L.Label | None = None
) -> tuple[str | None, set[str], bool, str | None, bool]:
    """A page's (facility, top lines, is a discharge summary, page title, has an opening line).

    The facility, in this order: a letterhead line matching a firm provider
    alias; the reader's facility where the page prints it; the first
    letterhead line with a facility word."""
    reader = lab.facility if lab is not None and lab.facility_printed else None
    fac = S.brand(pg.text, canon) or reader or S.facility(pg.text, canon) or None
    inked = [t for t in pg.text.split("\n") if t.strip()]
    top = set(NH.top_lines(pg.text)) | set(inked[:TOP_LINES])
    summary = bool(S.DISCHARGE_SUMMARY.search("\n".join(S.letterhead(pg.text) + list(top))))
    lines = [ln for _, ln in numbered]
    dated = any(
        S.opening(ln, _inked_before(lines, i), top=ln in top, summary=summary) is not None
        for i, (_, ln) in enumerate(numbered)
    )
    return fac, top, summary, page_title(inked[:TOP_LINES], mast, fac), dated


def _by_label(
    lab: L.Label,
    page: int,
    numbered: list[tuple[int, str]],
    fac: str | None,
    cur: Section | None,
    sections: list[Section],
    held: dict[int, list[tuple[int, int, str]]],
    starts: set[int],
    file_index: int,
    f: dict[str, Any],
    canon: Any,
) -> Section | None:
    """A page with no opening line, decided by its label; the running section after it.

    In this order: (s) two or more session headings whose dates code accepts
    (``labels.session_dates``, listed by the reader or not): the page is cut by
    line at them (``sessions``, ``_by_sessions``); (b0) a page keyed only by its stay banner (``labels.stay_key``)
    that starts no document continues a running section of the same stay and
    facility (a note's second page); (b) an accepted date other than the running section's, or
    another facility: a section of kind "page" opens at the page top; (c) the
    running section's date: the page continues it; (d) no date and no new
    document: the page continues the running section; (e) otherwise (two
    accepted dates the line cutter cannot split, a new document with no date,
    another facility with no date, nothing running): residual. ((a), a page
    with an opening line, is cut by its lines in ``cut_file``.)"""
    lines = [(page, n, ln) for n, ln in numbered]
    where = fac or lab.facility
    other_place = bool(cur and where and cur.facility and S.facility_key(where) != S.facility_key(cur.facility))
    if heads := SN.cuts([ln for _, ln in numbered], lab.sessions):  # (s)
        return _by_sessions(heads, lines, where, None if other_place else cur, sections, file_index, f)
    if cur is not None and _inside_stay(lab, cur) and not lab.starts_document and not other_place:  # (b0)
        cur.lines.extend(lines)
        return cur
    if lab.date and (cur is None or lab.date != cur.date or other_place):  # (b)
        new = Section(file_index, f, lab.date, "page", where)
        new.dates.add(lab.date)
        new.heads.add(lab.date)
        new.lines.extend(lines)
        sections.append(new)
        return new
    same = lab.date is not None  # (c): with (b) passed, the running section's date and place
    undated = not lab.dates and not lab.starts_document and not other_place  # (d)
    if cur is not None and (same or undated):
        cur.lines.extend(lines)
        return cur
    held[page] = lines  # (e)
    if lab.starts_document or lab.dates or other_place:
        starts.add(page)
    return None


def _by_sessions(
    heads: list[tuple[int, str]],
    lines: list[tuple[int, int, str]],
    where: str | None,
    cur: Section | None,
    sections: list[Section],
    file_index: int,
    f: dict[str, Any],
) -> Section:
    """(s): a page of several sessions cut at its session headings, each line
    range keyed to its own date; the lines above the first heading continue
    the running section, else go with the first heading. A heading of the
    running section's own date and place continues it."""
    pre = lines[: heads[0][0]]
    if cur is not None:
        cur.lines.extend(pre)
        pre = []
    ends = [i for i, _ in heads[1:]] + [len(lines)]
    for (i, d), end in zip(heads, ends):
        place = S.facility_key(where or "")
        if cur is None or d != cur.date or (place and place != S.facility_key(cur.facility or where or "")):
            cur = Section(file_index, f, d, "session", where)
            cur.dates.add(d)
            sections.append(cur)
        cur.heads.add(d)
        cur.lines.extend(pre + lines[i:end])
        pre = []
    assert cur is not None
    return cur


def _inside_stay(lab: L.Label, cur: Section) -> bool:
    """`lab` is keyed by its stay banner alone and the running section's date
    falls inside that stay."""
    if not lab.by_stay or lab.stay is None or not cur.date:
        return False
    admit, discharge = lab.stay
    return bool(admit and discharge and admit <= cur.date <= discharge)


def _take_held(
    sections: list[Section],
    held: dict[int, list[tuple[int, int, str]]],
    whole: dict[int, str],
    starts: set[int],
    labels: dict[int, L.Label],
    canon: Any,
) -> None:
    """Held pages a kept visit takes: a one-visit file's undated pages
    (``_one_visit``), then undated continuations (``carry.continuations``)."""
    from .carry import continuations  # carry builds on this module

    _one_visit(sections, held, whole, labels)
    continuations(sections, held, whole, starts, labels, canon)


def _one_visit(
    sections: list[Section],
    held: dict[int, list[tuple[int, int, str]]],
    whole: dict[int, str],
    labels: dict[int, L.Label],
) -> None:
    """A file whose every keyed page keys to one visit takes its undated residual
    pages after its first keyed page (an after-visit summary, a medication
    sheet, a garbled page) into that visit; a file whose keyed pages span two
    or more visits keeps them residual. Billing and non-record pages
    (``whole``) and pages with dates of their own stay where they are."""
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


def _undated_runs(
    file_index: int,
    f: dict[str, Any],
    txt: str,
    pages: list[WN.Page],
    held: dict[int, list[tuple[int, int, str]]],
    whole: dict[int, str],
    starts: set[int],
    furn: frozenset[str],
    canon: Any,
) -> list[Section]:
    """The held pages that are not billing or non-record, in runs: a run ends
    at a page gap (a dated note, a billing page) or where a new document begins."""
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
        fac = S.facility(text_of.get(run[0], ""), canon) or S.facility(txt, canon) or None
        sec = Section(file_index, f, None, "undated", fac, lines)
        sec.furniture = furn
        sec.sid = f"f{file_index:03d}u{len(out) + 1:03d}"
        out.append(sec)
    return out
