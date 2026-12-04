"""Code's half of the pleadings read: what stands, and what follows from it.

The read (``read.py``) returns values, each with the document and the page it
was read on. Here code keeps a value only when its cited page carries it:

* a name or a title stands only when its words are on the cited page, in order
  (``caption_read.verified``, the caption reader's own test);
* a filed date stands only when the cited page is a filed paper (it carries a
  filing mark) and the date is written on it; a date read off the page image
  alone stands only when a second, independent image read agrees
  (``stamp`` in :func:`checked`). A conformed copy's stamp counts; a draft's
  signature date never does;
* what kind of pleading a paper is, and which earlier pleading it amends, are
  code's, from the title's words and the filed order (:func:`kind_of`,
  :func:`amends`), never the model's;
* the causes of action are code's read of the pleading's cause-of-action
  headings (:func:`causes_in`); the model's list must name the same causes or
  none are printed.

A value that fails is dropped, never printed, and the drop is kept for SMD's
notes (``Checked.dropped``).
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field
from typing import Any, Callable

from ..caption_read import verified, words

#: The kinds of paper the chart lists as pleadings, closed.
COMPLAINT, CROSS = "complaint", "cross_complaint"
AMENDED_COMPLAINT, AMENDED_CROSS = "amended_complaint", "amended_cross_complaint"
DOE_AMENDMENT = "doe_amendment"
KINDS = (COMPLAINT, AMENDED_COMPLAINT, CROSS, AMENDED_CROSS, DOE_AMENDMENT)
#: A pleading's family: what an amendment of it stays.
FAMILY = {
    COMPLAINT: COMPLAINT,
    AMENDED_COMPLAINT: COMPLAINT,
    CROSS: CROSS,
    AMENDED_CROSS: CROSS,
}
ORDINALS = (
    "FIRST",
    "SECOND",
    "THIRD",
    "FOURTH",
    "FIFTH",
    "SIXTH",
    "SEVENTH",
    "EIGHTH",
    "NINTH",
    "TENTH",
    "ELEVENTH",
    "TWELFTH",
)
_ORD = r"(?:" + "|".join(ORDINALS) + r"|\d{1,2}(?:ST|ND|RD|TH))"
#: An optional "PLAINTIFF DANA VALE'S " before the paper's own name.
_WHOSE = r"(?:[A-Z0-9 .,&'\-]+?['’]S\s+)?"
_CORE = re.compile(
    rf"^{_WHOSE}(?:VERIFIED\s+)?(?:(?P<ord>{_ORD})\s+)?(?P<amended>AMENDED\s+)?(?P<cross>CROSS\s*-?\s*)?COMPLAINT\b"
)
_DOE = re.compile(
    rf"^{_WHOSE}AMENDMENT\s+TO\s+(?:THE\s+)?(?:(?:{_ORD})\s+)?(?:AMENDED\s+)?(?P<cross>CROSS\s*-?\s*)?COMPLAINT\b"
)
#: A filed paper's mark: the clerk's stamp, or a conformed copy's words.
FILED_MARK = re.compile(r"(?i)\b(?:e-?filed|filed|endorsed|conformed\s+copy|electronically\s+(?:filed|received))\b")
_MONTHS = {
    m: i
    for i, names in enumerate(
        (
            ("jan", "january"),
            ("feb", "february"),
            ("mar", "march"),
            ("apr", "april"),
            ("may",),
            ("jun", "june"),
            ("jul", "july"),
            ("aug", "august"),
            ("sep", "sept", "september"),
            ("oct", "october"),
            ("nov", "november"),
            ("dec", "december"),
        ),
        1,
    )
    for m in names
}
_MON = r"(?P<mon>" + "|".join(sorted(_MONTHS, key=len, reverse=True)) + r")\.?"
_DATE_FORMS = (
    re.compile(r"\b(?P<m>\d{1,2})[/\-.](?P<d>\d{1,2})[/\-.](?P<y>\d{4}|\d{2})\b"),
    re.compile(r"\b(?P<y>\d{4})-(?P<m>\d{1,2})-(?P<d>\d{1,2})\b"),
    re.compile(rf"(?i)\b{_MON}\s+(?P<d>\d{{1,2}})(?:st|nd|rd|th)?,?\s+(?P<y>\d{{4}})\b"),
    re.compile(rf"(?i)\b(?P<d>\d{{1,2}})(?:st|nd|rd|th)?\s+(?:day\s+of\s+)?{_MON},?\s+(?P<y>\d{{4}})\b"),
)
_PAGE = re.compile(r"\[p\.(\d+)\]")
#: A cause-of-action heading: "FIRST CAUSE OF ACTION (Negligence)", or the
#: Judicial Council form's "CAUSE OF ACTION—General Negligence".
_NUMBERED_CAUSE = re.compile(rf"(?i)^\s*{_ORD}\s+CAUSE\s+OF\s+ACTION\b(?P<rest>.*)$")
_FORM_CAUSE = re.compile(r"(?i)^\s*(?:\w+\s+)?CAUSE\s+OF\s+ACTION\s*[—–-]+\s*(?P<rest>.+)$")
_CAUSE_TAIL = re.compile(r"(?i)\s*(?:\(|\[|\bagainst\b|\bby\b|\bas\s+to\b).*$")
#: The fictitious names a complaint sues, never a party of the chart's own.
#: "Does 1 to 20", "DOE 1", "ROES 1 through 50, inclusive": the whole name, so a
#: company called "Roe Corp" is never one.
_NUM = r"(?:\d+|[ivxlc]+)"
FICTITIOUS = re.compile(
    rf"(?i)^\s*(?:and\s+)?(?:all\s+)?(?:does?|roes?|moes?)(?:\s+{_NUM}(?:\s*(?:through|thru|to|-|\u2013)\s*{_NUM})?)?"
    r"(?:\s*,?\s*inclusive)?\s*$"
)


def pages(text: str) -> dict[int, str]:
    """A document's text by page, from the ``[p.N]`` markers the pull writes.
    Text with no marker is page 1 (an email body, a Word file)."""
    cuts = list(_PAGE.finditer(text))
    if not cuts:
        return {1: text}
    out: dict[int, str] = {}
    for i, m in enumerate(cuts):
        end = cuts[i + 1].start() if i + 1 < len(cuts) else len(text)
        out[int(m.group(1))] = out.get(int(m.group(1)), "") + text[m.end() : end]
    return out


def on_page(page_text: str, value: Any) -> bool:
    """The value's words, in order, on the page."""
    return isinstance(value, str) and verified(value, words(page_text))


def _date(y: str, m: int, d: str) -> dt.date | None:
    year = int(y) + (2000 if len(y) == 2 else 0)
    try:
        return dt.date(year, m, int(d))
    except ValueError:
        return None


def dates_on(page_text: str) -> set[dt.date]:
    """Every calendar date written on the page, in the forms court papers use."""
    out: set[dt.date] = set()
    for rx in _DATE_FORMS:
        for m in rx.finditer(page_text):
            g = m.groupdict()
            month = _MONTHS[g["mon"].lower()] if g.get("mon") else int(g["m"])
            got = _date(g["y"], month, g["d"])
            if got is not None:
                out.add(got)
    return out


def iso(value: Any) -> dt.date | None:
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return None
    try:
        return dt.date.fromisoformat(value)
    except ValueError:
        return None


def _upper(title: str) -> str:
    return " ".join(str(title).upper().replace("—", " ").split())


def kind_of(title: Any) -> str | None:
    """What kind of pleading the title names (:data:`KINDS`), or None for any
    other paper (an answer, a motion, a proof of service, a summons)."""
    t = _upper(title) if isinstance(title, str) else ""
    if _DOE.match(t):
        return DOE_AMENDMENT
    m = _CORE.match(t)
    if not m:
        return None
    amended = bool(m.group("amended"))
    if m.group("cross"):
        return AMENDED_CROSS if amended else CROSS
    return AMENDED_COMPLAINT if amended else COMPLAINT


def family(kind: str, title: str) -> str:
    """The family an amendment stays in; a Doe amendment's is the pleading it names."""
    if kind == DOE_AMENDMENT:
        m = _DOE.match(_upper(title))
        return CROSS if m and m.group("cross") else COMPLAINT
    return FAMILY[kind]


def ordinal(title: str) -> int:
    """0 for an original pleading; N for the Nth amended one ("Amended" alone is 1)."""
    m = _CORE.match(_upper(title))
    if not m or not m.group("amended"):
        return 0
    word = m.group("ord")
    if not word:
        return 1
    if word in ORDINALS:
        return ORDINALS.index(word) + 1
    return int(re.sub(r"\D", "", word))


def _tidy(text: str) -> str:
    text = " ".join(text.strip(" \t:.-–—()[]").split())
    text = re.sub(r"(?i)^for\s+", "", text)
    return text.title() if text.isupper() else text


def causes_in(text: str) -> list[str]:
    """The pleading's causes of action, in order, from its own headings."""
    lines = text.splitlines()
    out: list[str] = []
    for i, line in enumerate(lines):
        m = _NUMBERED_CAUSE.match(line) or _FORM_CAUSE.match(line)
        if not m:
            continue
        rest = _CAUSE_TAIL.sub("", _tidy(m.group("rest")))
        if not _tidy(rest):
            nxt = next((x for x in lines[i + 1 : i + 4] if x.strip() and not _PAGE.fullmatch(x.strip())), "")
            rest = _CAUSE_TAIL.sub("", _tidy(nxt))
        rest = _tidy(rest)
        if rest and rest.lower() not in (c.lower() for c in out):
            out.append(rest)
    return out


def same_causes(model: list[str], code: list[str]) -> bool:
    def key(xs: list[str]) -> list[str]:
        return sorted(" ".join(words(x)) for x in xs)

    return bool(code) and key(model) == key(code)


@dataclass
class Pleading:
    """One pleading as code keeps it. ``None`` is a value not found."""

    title: str
    kind: str
    family: str
    ordinal: int
    doc: int
    filed: dt.date | None = None
    filed_by: list[str] = field(default_factory=list)
    against: list[str] = field(default_factory=list)
    causes: list[str] | None = None
    #: A Doe amendment's (fictitious name, true name).
    doe: tuple[str, str] | None = None
    #: The pleading it amends, by its index in filed order; None for an original.
    amends: int | None = None


@dataclass
class Counsel:
    party: str
    firm: str | None
    attorney: str | None
    paper: str
    date: dt.date | None
    doc: int


@dataclass
class Checked:
    pleadings: list[Pleading]
    counsel: list[Counsel]
    #: (what, why) for each value code refused: SMD's notes, never the firm's.
    dropped: list[tuple[str, str]] = field(default_factory=list)
    #: The pleadings the read named that code could not stand on their own pages:
    #: a chart without them is held for SMD, never filed short a row.
    lost: list[str] = field(default_factory=list)
    #: SMD's notes on copies of one pleading kept as one row.
    merged: list[str] = field(default_factory=list)


#: A second, independent read of a page image's filed date: (doc, page) -> ISO date or None.
StampRead = Callable[[int, int], "str | None"]


def _ref(v: Any) -> tuple[int, int] | None:
    if not isinstance(v, dict):
        return None
    try:
        return int(v["doc"]), int(v.get("page") or 1)
    except (KeyError, TypeError, ValueError):
        return None


class _Pages:
    """Each cited document's text by page, read once."""

    def __init__(self, texts: dict[int, str]) -> None:
        self.texts = texts
        self._paged: dict[int, dict[int, str]] = {}

    def page(self, doc: int, page: int) -> str:
        if doc not in self._paged:
            self._paged[doc] = pages(self.texts.get(doc, ""))
        return self._paged[doc].get(page, "")


def _own(v: Any, doc: int) -> tuple[int, int] | None:
    """The value's cite, only when it is on the pleading's own document: a row
    never takes another paper's filed date, filer, defendant or Doe names."""
    ref = _ref(v)
    return ref if ref is not None and ref[0] == doc else None


def _name(v: Any, src: _Pages, doc: int) -> str | None:
    ref = _own(v, doc)
    name = str((v or {}).get("name") or "").strip() if isinstance(v, dict) else ""
    return name if ref and name and on_page(src.page(*ref), name) else None


#: How many lines under the filing mark its date may sit on (a stamp's date line).
STAMP_LINES = 2


def stamp_dates(page_text: str) -> set[dt.date]:
    """The dates on a filing mark's own line or the next two: the stamp, never
    a hearing date or a signature date elsewhere on a stamped page."""
    lines = page_text.splitlines()
    out: set[dt.date] = set()
    for i, line in enumerate(lines):
        if FILED_MARK.search(line):
            out |= dates_on("\n".join(lines[i : i + 1 + STAMP_LINES]))
    return out


def _filed(v: Any, src: _Pages, stamp: StampRead | None, doc: int) -> tuple[dt.date | None, str]:
    """(the filed date, why it was refused or "")."""
    ref, when = _ref(v), iso((v or {}).get("date") if isinstance(v, dict) else None)
    if ref is None or when is None:
        return None, "no dated cite"
    if ref[0] != doc:
        return None, "the date is cited from another paper"
    text = src.page(*ref)
    if when in stamp_dates(text):
        return when, ""
    if (v or {}).get("from_image") and stamp is not None and iso(stamp(*ref)) == when:
        return when, ""
    return None, "the date is not a filing mark's date on its cited page"


def _doe(v: Any, src: _Pages, doc: int) -> tuple[str, str] | None:
    ref = _own(v, doc)
    if not ref or not isinstance(v, dict):
        return None
    text = src.page(*ref)
    fict, true = str(v.get("fictitious_name") or ""), str(v.get("true_name") or "")
    return (fict.strip(), true.strip()) if on_page(text, fict) and on_page(text, true) else None


def _pleading(raw: dict[str, Any], src: _Pages, stamp: StampRead | None, out: Checked) -> Pleading | None:
    ref, title = _ref(raw), str(raw.get("title") or "").strip()
    kind, dropped = kind_of(title), out.dropped
    if ref is None or kind is None or not on_page(src.page(*ref), title):
        dropped.append((f"pleading {title or '(untitled)'}", "not a pleading title on its cited page"))
        if kind is not None:
            out.lost.append(title)
        return None
    p = Pleading(title, kind, family(kind, title), ordinal(title), ref[0])
    p.filed, why = _filed(raw.get("filed"), src, stamp, p.doc)
    if why:
        dropped.append((f"{title}: filed date", why))
    for key in ("filed_by", "against"):
        for v in raw.get(key) or []:
            got = _name(v, src, p.doc)
            if got is None:
                dropped.append((f"{title}: {key.replace('_', ' ')}", "the name is not on the pleading's own page"))
            elif got not in getattr(p, key):
                getattr(p, key).append(got)
    code = causes_in(src.texts.get(ref[0], ""))
    said = [str(c) for c in raw.get("causes") or [] if isinstance(c, str)]
    if kind != DOE_AMENDMENT:
        p.causes = code if same_causes(said, code) else None
        if p.causes is None:
            dropped.append((f"{title}: causes of action", "the read's causes are not the pleading's own headings"))
    if kind == DOE_AMENDMENT:
        p.doe = _doe(raw.get("doe"), src, p.doc)
        if p.doe is None:
            dropped.append((f"{title}: Doe names", "the fictitious and true names are not on its cited page"))
    return p


def amends(rows: list[Pleading]) -> None:
    """Set each amended pleading's ``amends`` to the pleading it amends, in
    code: the newest earlier pleading of its family one ordinal before it, the
    same filer's for a cross-complaint; a Doe amendment, the newest earlier
    pleading of its family. ``rows`` are in filed order."""
    for i, p in enumerate(rows):
        if p.ordinal == 0 and p.kind != DOE_AMENDMENT:
            continue
        for j in range(i - 1, -1, -1):
            q = rows[j]
            if q.kind == DOE_AMENDMENT or q.family != p.family:
                continue
            if p.family == CROSS and p.filed_by and q.filed_by and not set(p.filed_by) & set(q.filed_by):
                continue
            if p.kind == DOE_AMENDMENT or q.ordinal == p.ordinal - 1:
                p.amends = j
                break


def _order(p: Pleading) -> tuple[int, dt.date, int, int]:
    return (p.filed is None, p.filed or dt.date.max, 0 if p.kind != DOE_AMENDMENT else 1, p.ordinal)


#: The line that closes a counsel block: "Attorneys for Defendant ACME".
_FOR = re.compile(r"(?i)\b(?:attorneys?|counsel)\s+(?:of\s+record\s+)?for\b")
_SERVICE = re.compile(r"(?i)\bproof\s+of\s+(?:electronic\s+)?service\b|\bservice\s+list\b")


def counsel_blocks(page_text: str, party: str) -> list[str]:
    """The counsel blocks that name the party: each runs from the line after the
    last "attorneys for" line to its own "attorneys for <party>" line (the next
    line too, when the party's name runs onto it)."""
    lines, out, start = page_text.splitlines(), [], 0
    for i, line in enumerate(lines):
        m = _FOR.search(line)
        if m is None:
            continue
        tail = line[m.end() :]
        nxt = lines[i + 1] if i + 1 < len(lines) else ""
        if on_page(tail, party):
            out.append("\n".join(lines[start : i + 1]))
        elif on_page(f"{tail}\n{nxt}", party):
            out.append("\n".join(lines[start : i + 2]))
        start = i + 1
    return out


def _counsel(raw: dict[str, Any], src: _Pages, dropped: list) -> Counsel | None:
    ref = _ref(raw)
    party = str(raw.get("party") or "").strip()
    if ref is None or not on_page(src.page(*ref), party):
        dropped.append((f"counsel for {party or '(unnamed)'}", "the party is not on its cited page"))
        return None
    page = src.page(*ref)
    paper = str(raw.get("paper") or "other")
    blocks = counsel_blocks(page, party)
    if blocks:
        text = "\n".join(blocks)
    elif paper == "proof_of_service" or _SERVICE.search(page):
        # A service list names every side's counsel on one page: with no block
        # tying a firm to this party, the page is no source of its counsel.
        dropped.append((f"counsel for {party}", "a service list with no attorneys-for block naming the party"))
        return None
    else:
        text = page
    firm = str(raw.get("firm") or "").strip() or None
    attorney = str(raw.get("attorney") or "").strip() or None
    firm = firm if firm and on_page(text, firm) else None
    attorney = attorney if attorney and on_page(text, attorney) else None
    when = iso(raw.get("date"))
    when = when if when in dates_on(page) else None
    return Counsel(party, firm, attorney, paper, when, ref[0])


def _same(a: Pleading, b: Pleading) -> bool:
    """Two copies of one pleading: one kind, ordinal and filer, and one filed
    date where both have one (a Doe amendment, the same names too)."""
    return (
        (a.kind, a.family, a.ordinal, a.doe) == (b.kind, b.family, b.ordinal, b.doe)
        and set(a.filed_by) == set(b.filed_by)
        and (a.filed is None or b.filed is None or a.filed == b.filed)
    )


def _found(p: Pleading) -> tuple[bool, int]:
    """Which copy is kept: the conformed one (its filed date stood), then the fuller."""
    return p.filed is not None, len(p.against) + len(p.causes or []) + (p.doe is not None)


def merge_copies(rows: list[Pleading], notes: list[str]) -> list[Pleading]:
    """One row per pleading, keeping the conformed copy of each."""
    out: list[Pleading] = []
    for p in rows:
        twin = next((q for q in out if _same(p, q)), None)
        if twin is None:
            out.append(p)
            continue
        keep, other = (p, twin) if _found(p) > _found(twin) else (twin, p)
        out[out.index(twin)] = keep
        notes.append(f"{keep.title}: doc {other.doc} is a copy of doc {keep.doc}; one row kept (doc {keep.doc})")
    return out


def checked(raw: dict[str, Any], texts: dict[int, str], stamp: StampRead | None = None) -> Checked:
    """What of the read stands on its cited pages, in filed order."""
    src, out = _Pages(texts), Checked([], [])
    rows = [_pleading(r, src, stamp, out) for r in raw.get("pleadings") or [] if isinstance(r, dict)]
    out.pleadings = sorted(merge_copies([p for p in rows if p is not None], out.merged), key=_order)
    amends(out.pleadings)
    counsel = [_counsel(r, src, out.dropped) for r in raw.get("counsel") or [] if isinstance(r, dict)]
    out.counsel = [c for c in counsel if c is not None]
    return out


__all__ = [
    "AMENDED_COMPLAINT",
    "AMENDED_CROSS",
    "COMPLAINT",
    "CROSS",
    "DOE_AMENDMENT",
    "FICTITIOUS",
    "KINDS",
    "Checked",
    "Counsel",
    "Pleading",
    "amends",
    "causes_in",
    "checked",
    "counsel_blocks",
    "dates_on",
    "kind_of",
    "merge_copies",
    "on_page",
    "ordinal",
    "pages",
    "stamp_dates",
]
