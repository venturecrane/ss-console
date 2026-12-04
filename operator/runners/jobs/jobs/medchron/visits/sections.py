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
from . import signals as S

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
    #: Each run of pages that hold words but no dated heading (ahead of the
    #: first one, or a new document a page title starts after a dated note),
    #: as a section no date keys: what an index request would date.
    undated: list[Section] = field(default_factory=list)

    @property
    def name(self) -> str:
        return full_name(self.file)

    def promote(self, sec: Section, date: str) -> None:
        """An undated section dated by an index request: out of the residual, among the sections in file order."""
        sec.date = date
        sec.dates.add(date)
        sec.heads = {date}
        mine = sec.addrs()
        self.residual = [ln for ln in self.residual if (ln[0], ln[1]) not in mine]
        for p in sec.pages:
            self.residual_pages.pop(p, None)
        self.sections.append(sec)
        self.sections.sort(key=lambda s: s.start)
        self.undated = [u for u in self.undated if u is not sec]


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
    cannot date": an index request, then a residual window)."""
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


def cut_file(file_index: int, f: dict[str, Any], txt: str, cfg: Any, canon: Any) -> FileCut:
    """The file's text (``text/<id>.txt``) cut into sections and residual pages."""
    pages = WN.pages_of(txt)
    if not pages:  # no page marks (a word-processing file): the file is one page 1
        pages = [WN.Page(1, 0, len(txt), txt)]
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
        fac = S.facility(pg.text, canon) or None
        top = set(NH.top_lines(pg.text)) | set([t for t in pg.text.split("\n") if t.strip()][:TOP_LINES])
        summary = bool(S.DISCHARGE_SUMMARY.search("\n".join(S.letterhead(pg.text) + list(top))))
        lines = [ln for _, ln in numbered]
        here: list[tuple[int, int, str]] = []  # this page's lines above its first heading
        opened = False
        named = page_title([t for t in pg.text.split("\n") if t.strip()][:TOP_LINES], mast, fac)
        dated = any(
            S.opening(ln, _inked_before(lines, i), top=ln in top, summary=summary) is not None
            for i, (_, ln) in enumerate(numbered)
        )
        if new_document(named, title, dated):
            cur = None  # this page starts a document no date keys: it does not ride into the note above
            starts.add(pg.number)
        if named and not CONTINUED.search(named):
            title = named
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
                cur.lines.append((pg.number, n, ln))
                continue
            if not opened:
                here.append((pg.number, n, ln))
            if cur is None:
                continue
            if (o2 := S.opening(ln, _inked_before(lines, i), top=True)) is not None:
                cur.dates.add(o2.date)
            cur.lines.append((pg.number, n, ln))
        if cur is None:
            held[pg.number] = here
    residual = [ln for p in sorted(held) for ln in held[p]]
    undated = _undated_runs(file_index, f, txt, pages, held, whole, starts, furn, canon)
    for p in sorted(held):
        whole.setdefault(p, "undated")
    for k, s in enumerate(sections, 1):
        s.furniture = furn
        s.sid = f"f{file_index:03d}s{k:03d}"
    return FileCut(file_index, f, sections, residual, whole, every, undated)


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
