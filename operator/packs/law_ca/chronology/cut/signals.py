"""What code reads off a line or a page before any visit is cut. $0, no model.

A copy of the old route's ``tasks.medchron.visits.signals``, its rules and thresholds unchanged, except that
dates are read by the chronology's one date reader (``chronology.values``: ``date_spans``, ``dates_listed``).

* dates in every spelling a record prints them, each as ISO ``YYYY-MM-DD``;
* the line that opens a section (``opening``): a date-of-service or author heading, an exam, study,
  collected, procedure or report date line, or an enumerated session line ("Visit 5, 04/02/2025",
  "Session 3"), never a signature, a next, last, return, follow-up, prior, previous or scheduled line,
  never "(continued)", never a stay banner ("Admission Date", "Admit", "Discharge Date": it names the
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
#: A line carrying any of these never opens a section: it names another visit (next, last, prior,
#: follow-up), a signature, or a continued note.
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
    """The opening `line` states, or None. `before` is the inked line above it on the page; `top` is
    whether it sits in the page's top share (a study date opens only there); `summary` is whether the page
    is a discharge summary."""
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


def clean(text: str) -> str:
    """A section's words without the furniture two prints differ in."""
    return PATIENT_BANNER.sub("", FAX_HEADER.sub("", without_furniture(strip_stamps(text or ""))))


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


def residual_page(text: str, classes: Any) -> str | None:
    """Why a page stays residual whole ("billing", "nonrecord"), or None."""
    if billing.is_billing(text):
        return "billing"
    if nonrecord(text, classes):
        return "nonrecord"
    return None
