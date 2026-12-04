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

from dataclasses import dataclass, field
from typing import Any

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

    @property
    def name(self) -> str:
        return f"{self.file['name']}{self.file.get('ext') or ''}"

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
    #: The pages ahead of the first dated heading that hold words, as one
    #: section no date keys (what an index request would date), or None.
    undated: Section | None = None

    @property
    def name(self) -> str:
        return f"{self.file['name']}{self.file.get('ext') or ''}"

    def promote(self, sec: Section, date: str) -> None:
        """The undated section dated by an index request: out of the residual, first among the sections."""
        sec.date = date
        sec.dates.add(date)
        mine = sec.addrs()
        self.residual = [ln for ln in self.residual if (ln[0], ln[1]) not in mine]
        for p in sec.pages:
            self.residual_pages.pop(p, None)
        self.sections.insert(0, sec)
        self.undated = None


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
        for i, (n, ln) in enumerate(numbered):
            op = S.opening(ln, _inked_before(lines, i), top=ln in top, summary=summary)
            if op is not None and cur is not None and op.date in cur.dates and fac == cur.facility:
                op = None  # a per-page header repeating the running note's date
            if op is not None:
                new = Section(file_index, f, op.date, op.kind, fac)
                new.dates.add(op.date)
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
    undated_lines = [ln for p in sorted(held) if p not in whole for ln in held[p]]
    furn = furniture(pages)
    undated = None
    if any(t.strip() for _, _, t in undated_lines):
        undated = Section(file_index, f, None, "undated", S.facility(txt, canon) or None, undated_lines)
        undated.furniture = furn
        undated.sid = f"f{file_index:03d}s000"
    for p in sorted(held):
        whole.setdefault(p, "undated")
    for k, s in enumerate(sections, 1):
        s.furniture = furn
        s.sid = f"f{file_index:03d}s{k:03d}"
    return FileCut(file_index, f, sections, residual, whole, every, undated)
