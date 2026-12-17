"""What code reads off a line or a page before any visit is cut. $0, no model.

A copy of the old route's ``jobs.medchron.visits.signals``, its rules and thresholds unchanged, except that
dates are read by the chronology's one date reader (``chronology.values``: ``date_spans``, ``dates_listed``).

* dates in every spelling a record prints them, each as ISO ``YYYY-MM-DD``;
* the line that opens a section (``opening``): a date-of-service or author heading, an exam, study,
  collected, procedure or report date line, or an enumerated session line ("Visit 5, 04/02/2025",
  "Session 3"), never a signature line or "(continued)", never a date its own words name as another
  (``other_date``: a next, follow-up or return appointment, last seen, scheduled, due, birth), never a stay banner ("Admission Date", "Admit", "Discharge Date": it names the
  stay), never mid-sentence;
* the facility a page is from, read off its letterhead: the firm's facility names (``canon``) first,
  else the first letterhead line carrying a facility word;
* encounter ids (CSN, FIN, encounter, visit, accession numbers);
* whether a page is billing (``billing``) or one of the firm's non-record page classes (a fax cover, a
  custodian's certificate): both stay residual, outside every visit.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from packs.law_ca.chronology import values
from packs.law_ca.chronology.cut import billing
from packs.law_ca.chronology.cut.canon import FACILITY_WORD
from packs.law_ca.chronology.cut.stamps import strip_stamps, without_furniture

#: Every date `text` prints as (start, end, ISO), in order of appearance.
date_spans = values.date_spans
#: Every date `text` prints, in order of appearance, as ISO, each once.
dates_in = values.dates_listed

#: The note's own date line: a date of service, a visit date, an author or note date, or a bare "Date:".
PRIMARY = re.compile(
    r"(?i)^\s*(?:date\s+of\s+(?:service|visit|encounter)|dates?\s+of\s+service|dos|service\s+date|visit\s+date|"
    r"encounter\s+date|note\s+date|author|note\s+by|creation\s+time|date)\b\s*[:#-]"
)
#: An exam, study, collected, procedure or report date line: keys a section only where no note date line
#: does (an imaging or lab report).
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
#: A line carrying any of these is a signature line or a continued note's header: it never opens a section,
#: and none of its dates keys a page.
_SIGNED = r"signed\s+by|dictated\s+by|electronically\s+signed|signed\s+on|continued"
SIGNED = re.compile(rf"(?i)\b(?:{_SIGNED})\b")
#: Words that name the date they label as another visit's or the patient's: they refuse only that date
#: (``other_date``), never another date on their line. A word that can also name the current visit
#: ("Follow-up visit", "Return visit", "Last Name", "Prior auth") refuses only with what makes it name
#: another: an appointment, an interval, a "seen", or nothing between it and its date.
_OTHER_DATE = (
    r"next|scheduled|due|birth|dob|lmp"
    r"|(?:follow[\s-]?up|return(?:ing|s)?)\s+(?:appt|appointment|date|scheduled|due)"
    r"|return(?:ing|s)?\s+(?:to\s+(?:clinic|the\s+office)\b|in|on)"
    r"|(?:last|prior|previous)\s+(?:seen|visit|appt|appointment|exam|encounter|dose|menstrual|treated)"
)
OTHER_DATE = re.compile(rf"(?i)\b(?:{_OTHER_DATE})\b")
#: One of these words as the last word before a date, or as a field's label (``Follow-up:``), labels it.
_OTHER_RIGHT_BEFORE = re.compile(r"(?i)\b(?:follow[\s-]?up|return(?:ing|s)?|last|prior|previous|rtc)\W*$")
#: Either: a heading carrying one of these anywhere names no note of its own.
NEVER = re.compile(rf"(?i)\b(?:{_SIGNED}|{_OTHER_DATE})\b")
#: Where one field of a printed line ends and the next begins: two or more spaces, a tab, a bar, a semicolon.
FIELD_BREAK = re.compile(r" {2,}|\t|\||;")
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
    """The opening `line` states, or None. `before` is the inked line above it on the page; `top` is
    whether it sits in the page's top share (a study date opens only there); `summary` is whether the page
    is a discharge summary. The heading's date is the line's first, and its own words must not name it as
    another visit's or the birth date (``other_date``); another date on the line does not matter."""
    if SIGNED.search(line) or _mid_sentence(line, before):
        return None
    spans = date_spans(line)
    if not spans or other_date(line, spans[0][0], spans[0][1]):
        return None
    dates = [spans[0][2]]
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


def _label_fields(line: str, start: int, end: int) -> tuple[str, str, str]:
    """(own, borrowed, after) for the date printed at ``line[start:end]`` (``label_parts``): the words of its
    own field before it, the field before that when it lends the date its label, and the words after it."""
    others = [(s, e) for s, e, _ in date_spans(line) if e <= start or s >= end]
    left = max((e for _, e in others if e <= start), default=0)
    own = FIELD_BREAK.split(line[left:start])[-1]
    fields = [f.strip() for f in FIELD_BREAK.split(line[left:start]) if f.strip()]
    earlier = fields[:-1] if own.strip() else fields
    lends = bool(earlier) and (not own.strip() or earlier[-1].endswith(":"))
    nxt = min((s for s, _ in others if s >= end), default=len(line))
    after, brk = line[end:nxt], FIELD_BREAK.search(line, end, nxt)
    if brk is not None:
        after = line[end : brk.start()]
    elif nxt < len(line):
        after = ""
    return own, earlier[-1] if lends else "", after


def label_parts(line: str, start: int, end: int) -> tuple[str, str]:
    """(the words before, the words after) that label the date printed at ``line[start:end]``.

    Before: the words of its own field back to the date before it or a field break (``FIELD_BREAK``); and,
    when those are empty or the field before ends in a colon, that field too: a label set apart from its
    date by columns, a tab or a bar ("Next Appt:     06/10/2024", "DOI    04/01/2024") still labels it.
    After: its field's words after it, unless they run on into a later date's (then they label that date).
    "Visit Date: 05/06/2024 DOB 02/03/1975" labels the first date "Visit Date:" and the second "DOB"."""
    own, borrowed, after = _label_fields(line, start, end)
    return (f"{borrowed} {own}" if borrowed else own), after


def own_words(line: str, start: int, end: int) -> str:
    """The words that label the date printed at ``line[start:end]`` (``label_parts``), as one text."""
    before, after = label_parts(line, start, end)
    return f"{before} {after}"


def other_date(line: str, start: int, end: int) -> bool:
    """The words labelling the date at ``line[start:end]`` name it as another visit's or the birth date
    (``OTHER_DATE``), or end, right before it, in a word that does (``_OTHER_RIGHT_BEFORE``). A field the
    date borrows its label from ends right before it only when it is itself a label ("Follow-up:"); a field
    holding a value ("Visit Type: Follow-up") names the visit's kind, not another date."""
    own, borrowed, after = _label_fields(line, start, end)
    if OTHER_DATE.search(f"{borrowed} {own} {after}"):
        return True
    last = own if own.strip() else (borrowed if borrowed.endswith(":") else "")
    return bool(_OTHER_RIGHT_BEFORE.search(last.rstrip(" :#-")))


#: An encounter number a record prints (CSN, FIN, encounter, visit or accession number). It always holds
#: a digit, so "Encounter date" is none.
ENCOUNTER_ID = re.compile(
    r"(?i)\b(?:csn|fin|acct|encounter\s*(?:#|no\.?|number|id)?|visit\s*(?:#|no\.?|number|id)|"
    r"accession\s*(?:#|no\.?|number)?)\s*[:#]?\s*((?=[a-z0-9-]*\d)[a-z0-9][a-z0-9-]{3,})\b"
)


def encounter_ids(text: str) -> frozenset[str]:
    return frozenset(m.group(1).upper() for m in ENCOUNTER_ID.finditer(text or ""))


#: A fax transmission header ("02/20/2026 10:05 FROM: (602) 555-0162 ... P. 003/152"): the furniture two
#: prints of one page differ in, like a print stamp.
FAX_HEADER = re.compile(r"(?im)^.*(?:\bFROM:\s*\(?\d{3}|\bP\.\s*\d{1,4}\s*/\s*\d{1,4}\b).*$")
#: A patient banner a page prints at its head or foot ("Patient: ... DOB: ... MRN: ...").
PATIENT_BANNER = re.compile(
    r"(?im)^.*\b(?:dob|date of birth)\b.*\b(?:mrn|acct|account|patient)\b.*$|^.*\bpatient\b.*\b(?:dob|mrn)\b.*$"
)
#: Words per shingle when two sections are compared.
SHINGLE = 8


def shingles(text: str | None) -> set[str]:
    """The text's 8-token shingles, numbers kept: two flowsheets of one form that differ only in their
    values are different notes."""
    toks = re.findall(r"[a-z]+|\d+", (text or "").lower())
    return {" ".join(toks[i : i + SHINGLE]) for i in range(max(0, len(toks) - SHINGLE + 1))}


def unstamped(text: str) -> str:
    """A page's words without its stamps, fax header and print lines; its patient banner kept (a banner may
    print the date of service beside the name and birth date)."""
    return FAX_HEADER.sub("", without_furniture(strip_stamps(text or "")))


def clean(text: str) -> str:
    """A section's words without the furniture two prints differ in."""
    return PATIENT_BANNER.sub("", unstamped(text))


LETTERHEAD_LINES = 4


def letterhead(text: str) -> list[str]:
    """The first inked lines of a page, its stamps and fax header aside."""
    return [ln.strip() for ln in clean(text).splitlines() if ln.strip()][:LETTERHEAD_LINES]


def brand(text: str, canon: Any) -> str:
    """The firm's facility name a letterhead line of the page matches, or ''."""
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


#: Words a facility key drops before one key is matched as part of another.
DEPARTMENT_WORDS = frozenset(
    {"emergency", "department", "dept", "er", "ed", "radiology", "imaging", "laboratory", "lab",
     "outpatient", "inpatient", "clinic", "of", "the"}
)  # fmt: skip


def same_place(a: str, b: str) -> bool:
    """Two facility keys name one place: with DEPARTMENT_WORDS dropped, each keeps at least two words and
    one's words are all in the other's."""
    x, y = (set(k.split()) - DEPARTMENT_WORDS for k in (a, b))
    return len(x) >= 2 and len(y) >= 2 and (x <= y or y <= x)


def facility(text: str, canon: Any) -> str:
    """The facility a page's letterhead names: the firm's name when one matches, else the first letterhead
    line with a facility word, as the firm canon spells it; '' when the letterhead names none."""
    if hit := brand(text, canon):
        return hit
    for ln in letterhead(text):
        if FACILITY_WORD.search(ln) and not dates_in(ln) and len(ln) <= 80:
            name = canon(ln) if canon is not None else ln
            return re.sub(r"\s+", " ", name).strip()
    return ""


def facility_key(name: str) -> str:
    """One spelling of a facility name for keying a visit (never name words alone: "Lakeside Urgent Care"
    and "Lakeside Imaging Associates" stay two)."""
    return re.sub(r"[^a-z0-9]+", " ", (name or "").lower()).strip()


def nonrecord(text: str, classes: Any) -> bool:
    """The page is one of the firm's non-record page classes (a fax cover, a certificate): `classes` is
    the firm's list of {"name", "patterns"}."""
    for c in classes or []:
        for pat in c.get("patterns") or []:
            if re.search(str(pat), text or ""):
                return True
    return False


def residual_page(text: str, classes: Any, bill: bool = False) -> str | None:
    """Why a page stays residual whole ("billing", "nonrecord"), or None. `bill` is whether the page's file
    was sorted as a bill: there a page is billing unless it holds care (``billing.clinical``)."""
    if billing.is_billing(text) or (bill and not billing.clinical(text)):
        return "billing"
    if nonrecord(text, classes):
        return "nonrecord"
    return None
