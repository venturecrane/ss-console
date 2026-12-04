"""What code reads off a line or a page before any visit is cut. $0, no model.

* dates in every spelling a record prints them (03/04/2025, 03-04-2025,
  2025-03-04, March 4, 2025, 4 March 2025, 04-Mar-2025, 04-Mar-25, 04Mar2025,
  OCR's 3/ 4/ 2025 and 04-Mar-202502:15 PM), each as ISO ``YYYY-MM-DD``;
* the line that opens a section (``opening``): a date-of-service or author
  heading, an exam, study, collected, procedure or report date line, or an
  enumerated session line ("Visit 5, 04/02/2025", "Session 3"), never a
  signature, a next, last, return, follow-up, prior, previous or scheduled
  line, never "(continued)", never a stay banner ("Admission Date",
  "Admit", "Discharge Date": it names the stay), never mid-sentence;
* the facility a page is from, read off its letterhead: the firm's provider
  aliases (``stages/group.Canon``) first, else the first letterhead line
  carrying a facility word;
* encounter ids (CSN, FIN, encounter, visit, accession numbers);
* whether a page is billing (``update/billing_page``) or one of the firm's
  non-record page classes (a fax cover, a custodian's certificate): both go
  to the residual windows the writer reads as today.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from ..update import billing_page
from ..update.select import strip_stamps, without_furniture

MONTHS = {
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
_MON = "|".join(sorted(MONTHS, key=len, reverse=True))
_MDY = re.compile(r"(?<![\d/-])(\d{1,2})[/-](\d{1,2})[/-](\d{4}|\d{2})(?![\d/-])")
_ISO = re.compile(r"(?<![\d/-])(\d{4})-(\d{1,2})-(\d{1,2})(?![\d/-])")
_MDY_NAME = re.compile(rf"\b({_MON})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s+(\d{{4}})\b", re.I)
_DMY_NAME = re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+({_MON})\.?,?\s+(\d{{4}})\b", re.I)
#: 14-Jan-2026, 14-Jan-26, 14Jan2026, 14JAN26: the same separator (a hyphen or
#: none) on both sides of the month.
_DMON = re.compile(rf"(?<![\w/-])(\d{{1,2}})(-?)({_MON})\2(\d{{4}}|\d{{2}})(?![\w/-])", re.I)
#: The same with a time glued to its four-digit year ("14-Jun-202502:15 PM").
_DMON_TIME = re.compile(rf"(?<![\w/-])(\d{{1,2}})(-?)({_MON})\2(\d{{4}})(?=\d{{1,2}}:\d{{2}})", re.I)
#: 8/ 16/ 2025: an OCR space after each slash, digits on both sides of both.
_MDY_SPACED = re.compile(r"(?<![\d/-])(\d{1,2})/ +(\d{1,2})/ +(\d{4}|\d{2})(?![\d/-])")


def _iso(y: int, m: int, d: int) -> str | None:
    if y < 100:
        y += 2000
    if not (1 <= m <= 12 and 1 <= d <= 31 and 1900 <= y <= 2100):
        return None
    return f"{y:04d}-{m:02d}-{d:02d}"


def date_spans(text: str) -> list[tuple[int, int, str]]:
    """Every date `text` prints as (start, end, ISO), in order of appearance."""
    t = text or ""
    found: list[tuple[int, int, str]] = []

    def add(m: re.Match[str], y: str, mo: str, d: str) -> None:
        """One match; `mo` is a month number or a month name."""
        if iso := _iso(int(y), int(mo) if mo.isdigit() else MONTHS[mo.lower()], int(d)):
            found.append((m.start(), m.end(), iso))

    for m in _ISO.finditer(t):
        add(m, m.group(1), m.group(2), m.group(3))
    for rx in (_MDY, _MDY_SPACED):
        for m in rx.finditer(t):
            add(m, m.group(3), m.group(1), m.group(2))
    for m in _MDY_NAME.finditer(t):
        add(m, m.group(3), m.group(1), m.group(2))
    for m in _DMY_NAME.finditer(t):
        add(m, m.group(3), m.group(2), m.group(1))
    for rx in (_DMON, _DMON_TIME):
        for m in rx.finditer(t):
            add(m, m.group(4), m.group(3), m.group(1))
    return sorted(found)


def dates_in(text: str) -> list[str]:
    """Every date `text` prints, in order of appearance, as ISO, each once."""
    return list(dict.fromkeys(d for _, _, d in date_spans(text)))


#: The note's own date line: a date of service, a visit date, an author or
#: note date, or a bare "Date:" heading.
PRIMARY = re.compile(
    r"(?i)^\s*(?:date\s+of\s+(?:service|visit|encounter)|dates?\s+of\s+service|dos|service\s+date|visit\s+date|"
    r"encounter\s+date|note\s+date|author|note\s+by|creation\s+time|date)\b\s*[:#-]"
)
#: An exam, study, collected, procedure or report date line: keys a section
#: only where no note date line does (an imaging or lab report).
SECONDARY = re.compile(
    r"(?i)^\s*(?:(?:exam|study|collected|collection|procedure|report|surgery|operation|specimen|test)\s*"
    r"(?:date|time|date/time)?|date\s+of\s+(?:exam|study|procedure|surgery|operation|collection|report))\s*[:#-]"
)
#: An enumerated session line, its date on the same line ("Visit 5, 04/02/2025").
SESSION = re.compile(r"(?i)^\s*(?:visit|session|treatment|tx)\s*#?\s*\d+\b")
#: A stay banner names the stay, never a note; a discharge summary keys to it (``DISCHARGE``).
BANNER = re.compile(
    r"(?i)\b(?:admission\s+date|admit(?:ted|ting)?\b|discharge\s+date|date\s+of\s+(?:admission|discharge))"
)
DISCHARGE = re.compile(r"(?i)^\s*(?:discharge\s+date|date\s+of\s+discharge)\s*[:#-]")
DISCHARGE_SUMMARY = re.compile(r"(?i)\bdischarge\s+summary\b")
#: A line carrying any of these never opens a section: it names another
#: visit (next, last, prior, follow-up), a signature, or a continued note.
NEVER = re.compile(
    r"(?i)\b(?:signed\s+by|dictated\s+by|electronically\s+signed|signed\s+on|next|last|return(?:ing|s)?|"
    r"follow[\s-]?up|prior|previous|scheduled|continued|due|birth|dob)\b"
)
PRIMARY_KIND, SECONDARY_KIND, SESSION_KIND, DISCHARGE_KIND = "own", "study", "session", "discharge"


@dataclass(frozen=True)
class Opening:
    """A line that opens a section, the date it keys, and its kind."""

    date: str
    kind: str


def _mid_sentence(line: str, before: str) -> bool:
    """`line` continues a sentence the line before it left open."""
    b = before.rstrip()
    return bool(b) and b[-1].isalpha() and b[-1].islower() and line.lstrip()[:1].islower()


def opening(line: str, before: str = "", *, top: bool = False, summary: bool = False) -> Opening | None:
    """The opening `line` states, or None. `before` is the inked line above
    it on the page; `top` is whether it sits in the page's top share (a study
    date opens only there); `summary` is whether the page is a discharge summary."""
    if NEVER.search(line) or _mid_sentence(line, before):
        return None
    dates = dates_in(line)
    if not dates:
        return None
    if summary and DISCHARGE.match(line):
        return Opening(dates[0], DISCHARGE_KIND)
    if BANNER.search(line):
        return None
    if PRIMARY.match(line):
        return Opening(dates[0], PRIMARY_KIND)
    if SESSION.match(line):
        return Opening(dates[0], SESSION_KIND)
    if top and SECONDARY.match(line):
        return Opening(dates[0], SECONDARY_KIND)
    return None


#: An encounter number a record prints (CSN, FIN, encounter, visit or
#: accession number). It always holds a digit, so "Encounter date" is none.
ENCOUNTER_ID = re.compile(
    r"(?i)\b(?:csn|fin|acct|encounter\s*(?:#|no\.?|number|id)?|visit\s*(?:#|no\.?|number|id)|"
    r"accession\s*(?:#|no\.?|number)?)\s*[:#]?\s*((?=[a-z0-9-]*\d)[a-z0-9][a-z0-9-]{3,})\b"
)


def encounter_ids(text: str) -> frozenset[str]:
    return frozenset(m.group(1).upper() for m in ENCOUNTER_ID.finditer(text or ""))


#: A fax transmission header ("02/20/2026 10:05 FROM: (602) 555-0162 ... P. 003/152"):
#: the furniture two prints of one page differ in, like a print stamp.
FAX_HEADER = re.compile(r"(?im)^.*(?:\bFROM:\s*\(?\d{3}|\bP\.\s*\d{1,4}\s*/\s*\d{1,4}\b).*$")


#: A patient banner a page prints at its head or foot ("Patient: ... DOB: ... MRN: ..."):
#: one export prints it on the page-number line, another on its own line.
PATIENT_BANNER = re.compile(
    r"(?im)^.*\b(?:dob|date of birth)\b.*\b(?:mrn|acct|account|patient)\b.*$|^.*\bpatient\b.*\b(?:dob|mrn)\b.*$"
)


#: Words per shingle when two sections are compared (the 8-word shingles of the plan).
SHINGLE = 8


def shingles(text: str | None) -> set[str]:
    """The text's 8-token shingles, numbers kept: two flowsheets of one form
    that differ only in their values are different notes (``update/select.
    shingles`` drops digits, which suits matching one page's reprints, not
    telling apart notes that share their words)."""
    toks = re.findall(r"[a-z]+|\d+", (text or "").lower())
    return {" ".join(toks[i : i + SHINGLE]) for i in range(max(0, len(toks) - SHINGLE + 1))}


def clean(text: str) -> str:
    """A section's words without the furniture two prints differ in."""
    return PATIENT_BANNER.sub("", FAX_HEADER.sub("", without_furniture(strip_stamps(text or ""))))


LETTERHEAD_LINES = 4


def letterhead(text: str) -> list[str]:
    """The first inked lines of a page, its stamps and fax header aside."""
    return [ln.strip() for ln in clean(text).splitlines() if ln.strip()][:LETTERHEAD_LINES]


def brand(text: str, canon: Any) -> str:
    """The firm's alias label a letterhead line of the page matches, or ''."""
    for ln in letterhead(text):
        hit = canon.brand(ln) if canon is not None else None
        if hit:
            return str(hit)
    return ""


def printed(name: str | None, text: str) -> bool:
    """`name` is printed on the page `text`, case, spacing and punctuation aside."""
    key = facility_key(name or "")
    return bool(key) and f" {key} " in f" {facility_key(text)} "


def near(a: str, b: str, most: int = 2) -> bool:
    """Two facility keys at most `most` edits apart (an OCR "northgaet" for "northgate")."""
    if abs(len(a) - len(b)) > most:
        return False
    row = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        prev, row[0] = row[0], i
        for j, cb in enumerate(b, 1):
            prev, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, prev + (ca != cb))
    return row[-1] <= most


#: Words a facility key drops before one key is matched as part of another
#: ("Mesa Verde Hospital Gilbert" and its "... Emergency Department").
DEPARTMENT_WORDS = frozenset(
    {"emergency", "department", "dept", "er", "ed", "radiology", "imaging", "laboratory", "lab",
     "outpatient", "inpatient", "clinic", "of", "the"}
)  # fmt: skip


def same_place(a: str, b: str) -> bool:
    """Two facility keys name one place: with DEPARTMENT_WORDS dropped, each
    keeps at least two words and one's words are all in the other's."""
    x, y = (set(k.split()) - DEPARTMENT_WORDS for k in (a, b))
    return len(x) >= 2 and len(y) >= 2 and (x <= y or y <= x)


def facility(text: str, canon: Any) -> str:
    """The facility a page's letterhead names: the firm's alias label when one
    matches, else the first letterhead line with a facility word, as the firm
    canon spells it; '' when the letterhead names none."""
    from ...stages.group import FACILITY_WORD

    if hit := brand(text, canon):
        return hit
    head = letterhead(text)
    for ln in head:
        if FACILITY_WORD.search(ln) and not dates_in(ln) and len(ln) <= 80:
            name = canon(ln) if canon is not None else ln
            return re.sub(r"\s+", " ", name).strip()
    return ""


def facility_key(name: str) -> str:
    """One spelling of a facility name for keying a visit (never name words alone:
    "Lakeside Urgent Care" and "Lakeside Imaging Associates" stay two)."""
    return re.sub(r"[^a-z0-9]+", " ", (name or "").lower()).strip()


def nonrecord(text: str, cfg: Any) -> bool:
    """The page is one of the firm's non-record page classes (a fax cover, a certificate)."""
    classes = (cfg.get("nonrecord", "page_classes") if cfg is not None else None) or []
    for c in classes:
        for pat in c.get("patterns") or []:
            if re.search(str(pat), text or ""):
                return True
    return False


def residual_page(text: str, cfg: Any) -> str | None:
    """Why a page goes to the residual windows whole, or None."""
    if billing_page.is_billing(text):
        return "billing"
    if nonrecord(text, cfg):
        return "nonrecord"
    return None
