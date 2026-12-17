"""One file's lines cut into sections, each opened by its own dated heading. $0.

A copy of the old route's ``jobs.medchron.visits.sections``, its rules unchanged; only the page model is
the kind's: a file is its pages in order, each page its own text, and a line's address is (page, line
index in that page's ``splitlines()``).

A section is the run of lines from one opening line (``signals.opening``) to the next, in one file; it
may start or end mid-page, so one cumulative therapy page that prints "Visit 5, 04/02/2025" and "Visit 6,
04/09/2025" becomes two sections by line range. A heading opens a section only when its date is not the
running section's (an EMR prints its note header, date and all, on every page) or when the page's
letterhead names another facility.

Every line of the file lands in exactly one place: a section, or a residual page (a billing page, a
non-record page such as a fax cover, or a page no date keys). A file the sorter called a bill (its
``bill`` key) is cut page by page like any other: a page of it is billing unless it holds care
(``signals.residual_page``). The lines above a page's first heading ride
with that heading's section when no section is running; a later heading takes the heading lines above it
at the top of its page (a letterhead, a stay banner, "Progress Note").
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from packs.law_ca.chronology.cut import heads as H, labels as L, sessions as SN, signals as S

#: (page number, line index in the page's text): where one line of a file is.
Addr = tuple[int, int]
Lines = list[tuple[int, int, str]]


@dataclass(frozen=True)
class Page:
    """One page of a file: its number and its text."""

    number: int
    text: str


#: What ``cut_file`` takes as ``labels``: (file, its record pages, canon) -> {page: Label}.
LabelsFor = Callable[[dict[str, Any], list[Page], Any], dict[int, L.Label]]


@dataclass
class Section:
    """A run of one file's lines keyed by one dated heading (date None: code could not date it)."""

    file_index: int
    file: dict[str, Any]
    date: str | None
    kind: str
    facility: str | None
    lines: Lines = field(default_factory=list)
    #: Every date a heading inside the section stated (the running dates).
    dates: set[str] = field(default_factory=set)
    sid: str = ""
    #: Lines its file prints at the head of many pages (``heads.furniture``).
    furniture: frozenset[str] = frozenset()
    #: The dates of the heading lines it holds: its own opening and the per-page headers repeating it.
    heads: set[str] = field(default_factory=set)

    @property
    def name(self) -> str:
        return str(self.file["name"])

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
    def text(self) -> str:
        return "\n".join(t for _, _, t in self.lines)

    @property
    def start(self) -> Addr:
        return (self.lines[0][0], self.lines[0][1]) if self.lines else (0, 0)

    def body(self, furniture: frozenset[str] | None = None) -> str:
        """The section's words without page furniture (its file's, or the set given)."""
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
    residual: Lines
    #: page -> why the page is residual ("billing", "nonrecord", "undated").
    residual_pages: dict[int, str]
    #: Every line address of the file, for the partition invariant.
    every: list[Addr]
    #: Each run of residual pages that hold words (no opening line and no accepted label date keys them).
    undated: list[Section] = field(default_factory=list)
    #: page -> its accepted label, for the pages a reader labelled.
    labels: dict[int, L.Label] = field(default_factory=dict)
    #: Residual pages set aside as copies of an earlier residual page (``window_copies``).
    aside: list[Any] = field(default_factory=list)

    @property
    def name(self) -> str:
        return str(self.file["name"])


@dataclass
class _Run:
    """What the walk over one file's pages carries from page to page."""

    file_index: int
    file: dict[str, Any]
    canon: Any
    sections: list[Section] = field(default_factory=list)
    whole: dict[int, str] = field(default_factory=dict)
    held: dict[int, Lines] = field(default_factory=dict)
    starts: set[int] = field(default_factory=set)
    cur: Section | None = None
    title: str | None = None

    def new(self, date: str | None, kind: str, facility: str | None) -> Section:
        sec = Section(self.file_index, self.file, date, kind, facility)
        self.sections.append(sec)
        return sec


def cut_file(
    file_index: int, f: dict[str, Any], pages: list[Page], classes: Any, canon: Any, labels: LabelsFor | None = None
) -> FileCut:
    """The file's pages cut into sections and residual pages: a page with an opening line
    (``signals.opening``) by its lines, else by its label (``_by_label``), else by its page title
    (``heads.new_document``)."""
    bill = bool(f.get("bill"))  # the file was sorted as a bill: a page of it is billing unless it holds care
    record = [pg for pg in pages if not S.residual_page(pg.text, classes, bill)]
    page_labels = labels(f, record, canon) if labels is not None and record else {}
    run = _Run(file_index, f, canon)
    every: list[Addr] = []
    furn, mast = H.furniture(pages), H.masthead(pages)
    for pg in pages:
        numbered = list(enumerate(pg.text.splitlines()))
        every.extend((pg.number, n) for n, _ in numbered)
        if why := S.residual_page(pg.text, classes, bill):
            run.whole[pg.number] = why
            run.held[pg.number] = [(pg.number, n, ln) for n, ln in numbered]
            continue
        _page(run, pg, numbered, mast, page_labels.get(pg.number))
    from packs.law_ca.chronology.cut import held as HD  # held builds on this module

    HD.take_held(run.sections, run.held, run.whole, run.starts, page_labels, canon)
    residual = [ln for p in sorted(run.held) for ln in run.held[p]]
    undated = HD.undated_runs(file_index, f, pages, run.held, run.whole, run.starts, furn, canon)
    for p in sorted(run.held):
        run.whole.setdefault(p, "undated")
    for k, s in enumerate(run.sections, 1):
        s.furniture = furn
        s.sid = f"f{file_index:03d}s{k:03d}"
    return FileCut(file_index, f, run.sections, residual, run.whole, every, undated, page_labels)


def _page(run: _Run, pg: Page, numbered: list[tuple[int, str]], mast: frozenset[str], lab: L.Label | None) -> None:
    """One record page into the running file cut."""
    fac, top, summary, named, dated = _page_facts(pg, numbered, run.canon, mast, lab)
    prev, run.title = run.title, (named if named and not H.CONTINUED.search(named) else run.title)
    if not dated and lab is not None:
        run.cur = _by_label(run, lab, pg.number, numbered, fac)
        return
    if lab is None and H.new_document(named, prev, dated):
        run.cur = None  # this page starts a document no date keys: it does not ride into the note above
        run.starts.add(pg.number)
    here = _by_lines(run, pg.number, numbered, top, summary, fac)
    if run.cur is None:
        run.held[pg.number] = here


def _by_lines(run: _Run, page: int, numbered: list[tuple[int, str]], top: Any, summary: Any, fac: str | None) -> Lines:
    """One dated page cut by its opening lines (``cut_file``); the page's lines above its first heading.
    ``run.cur`` is the section running at its end."""
    lines = [ln for _, ln in numbered]
    here: Lines = []  # this page's lines above its first heading
    opened = False
    for i, (n, ln) in enumerate(numbered):
        cur = run.cur
        op = S.opening(ln, H.inked_before(lines, i), top=ln in top, summary=summary)
        if op is not None and cur is not None and op.date == cur.date and fac == cur.facility:
            cur.heads.add(op.date)
            op = None  # a per-page header repeating the running note's own date, never another date it printed
        if op is not None:
            new = Section(run.file_index, run.file, op.date, op.kind, fac)
            new.dates.add(op.date)
            new.heads.add(op.date)
            if not opened and here and (cur is None or all(H.headingish(t) for _, _, t in here)):
                if cur is not None:
                    del cur.lines[len(cur.lines) - len(here) :]
                new.lines.extend(here)
            run.cur, opened = new, True
            run.sections.append(new)
            new.lines.append((page, n, ln))
            continue
        if not opened:
            here.append((page, n, ln))
        if cur is None:
            continue
        if (o2 := S.opening(ln, H.inked_before(lines, i), top=True)) is not None:
            cur.dates.add(o2.date)
        cur.lines.append((page, n, ln))
    return here


def _page_facts(
    pg: Page, numbered: list[tuple[int, str]], canon: Any, mast: frozenset[str], lab: L.Label | None = None
) -> tuple[str | None, set[str], bool, str | None, bool]:
    """A page's (facility, top lines, is a discharge summary, page title, has an opening line).

    The facility, in this order: a letterhead line matching a firm facility name; the reader's facility
    where the page prints it; the first letterhead line with a facility word."""
    reader = lab.facility if lab is not None and lab.facility_printed else None
    fac = S.brand(pg.text, canon) or reader or S.facility(pg.text, canon) or None
    inked = [t for t in pg.text.split("\n") if t.strip()]
    top = set(H.top_lines(pg.text)) | set(inked[: H.TOP_LINES])
    summary = bool(S.DISCHARGE_SUMMARY.search("\n".join(S.letterhead(pg.text) + list(top))))
    lines = [ln for _, ln in numbered]
    dated = any(
        S.opening(ln, H.inked_before(lines, i), top=ln in top, summary=summary) is not None
        for i, (_, ln) in enumerate(numbered)
    )
    return fac, top, summary, H.page_title(inked[: H.TOP_LINES], mast, fac), dated


def _by_label(run: _Run, lab: L.Label, page: int, numbered: list[tuple[int, str]], fac: str | None) -> Section | None:
    """A page with no opening line, decided by its label; the running section after it.

    In this order: (s) two or more session headings whose dates code accepts: the page is cut by line at
    them (``sessions``, ``_by_sessions``); (b0) a page keyed only by its stay banner that starts no
    document continues a running section of the same stay and facility; (b) an accepted date other than
    the running section's, or another facility: a section of kind "page" opens at the page top; (c) the
    running section's date: the page continues it; (d) no date and no new document: the page continues the
    running section; (e) otherwise: residual."""
    cur = run.cur
    lines = [(page, n, ln) for n, ln in numbered]
    where = fac or lab.facility
    other_place = bool(cur and where and cur.facility and S.facility_key(where) != S.facility_key(cur.facility))
    if heads := SN.cuts([ln for _, ln in numbered], lab.sessions):  # (s)
        return _by_sessions(run, heads, lines, where, None if other_place else cur)
    if cur is not None and _inside_stay(lab, cur) and not lab.starts_document and not other_place:  # (b0)
        cur.lines.extend(lines)
        return cur
    if lab.date and (cur is None or lab.date != cur.date or other_place):  # (b)
        new = run.new(lab.date, "page", where)
        new.dates.add(lab.date)
        new.heads.add(lab.date)
        new.lines.extend(lines)
        return new
    same = lab.date is not None  # (c): with (b) passed, the running section's date and place
    undated = not lab.dates and not lab.starts_document and not other_place  # (d)
    if cur is not None and (same or undated):
        cur.lines.extend(lines)
        return cur
    run.held[page] = lines  # (e)
    if lab.starts_document or lab.dates or other_place:
        run.starts.add(page)
    return None


def _by_sessions(
    run: _Run, heads: list[tuple[int, str]], lines: Lines, where: str | None, cur: Section | None
) -> Section:
    """(s): a page of several sessions cut at its session headings, each line range keyed to its own date;
    the lines above the first heading continue the running section, else go with the first heading. A
    heading of the running section's own date and place continues it."""
    pre = lines[: heads[0][0]]
    if cur is not None:
        cur.lines.extend(pre)
        pre = []
    ends = [i for i, _ in heads[1:]] + [len(lines)]
    for (i, d), end in zip(heads, ends):
        place = S.facility_key(where or "")
        if cur is None or d != cur.date or (place and place != S.facility_key(cur.facility or where or "")):
            cur = run.new(d, "session", where)
            cur.dates.add(d)
        cur.heads.add(d)
        cur.lines.extend(pre + lines[i:end])
        pre = []
    assert cur is not None
    return cur


def _inside_stay(lab: L.Label, cur: Section) -> bool:
    """`lab` is keyed by its stay banner alone and the running section's date falls inside that stay."""
    if not lab.by_stay or lab.stay is None or not cur.date:
        return False
    admit, discharge = lab.stay
    return bool(admit and discharge and admit <= cur.date <= discharge)
