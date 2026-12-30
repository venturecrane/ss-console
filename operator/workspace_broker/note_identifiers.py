"""Identifier corroboration for an SMD note: every identifier in the words SMD
has the Operator say must appear in the colleague's own request email (or
another message the firm sent in that conversation), or in the text of a
document filed with the note (``uncorroborated``'s ``thread`` and ``filed``).

WHY (2026-10-15). A note's words are SMD's, sent as recorded (since 2026-12-12 by
the broker itself, ``note_send``), so no gate downstream can tell a matter
number SMD typed wrong from one the firm wrote. The one place a note can be checked against the firm's own words is
here, at record time, against the anchor email the broker fetched itself. A
note naming a matter number the request never mentioned is the note most
likely to be about the wrong matter, and it is refused.

WHAT COUNTS AS AN IDENTIFIER. A faithful Python mirror of the overlay gate's
BLOCKING set (``outbound._BLOCKING_KINDS``: every ``IdKind`` except NAME):

* ``identifier_filter._A_NUMBER_RE``, ``_RECEIPT_RE``, ``_SSN_RE``, ``_CASE_RE``
  and ``_DATE_RES`` (the overlay's current forms, ordinal day suffixes
  included), canonicalized exactly as ``_canon_a_number`` / ``_canon_digits`` /
  ``_canon_date`` do, so "June 8, 2026" in a note matches "6/8/26" in the email;
* a DATE that is today or yesterday (UTC) is exempt, as the gate's
  ``_ambient_dates`` / ``_is_ambient`` exempt it: the clock vouches for it;
* NAME is excluded, as the gate excludes it: a note's greeting names the person
  the binding already locks the reply to;
* PAIR is not checked: the anchor is read text, and read text registers no
  associations (``ProvenanceRegister.add_read_text``), so the gate would judge
  none either.

PLUS bare matter-number-like digit runs (``identifier_filter.
_BARE_MATTER_NUMBER_RE``, three to ten digits). The overlay sees a bare number
only when a structured record registered it (``check``'s register-anchored pass)
and documents a fabricated bare number as its "residual blindness". A&P's matter
numbers are bare digit runs, so here every such run in the note, outside the
spans of the structured hits above, must appear as a digit run in the anchor.
That is stricter than the overlay on purpose: a refused note costs SMD one
rewrite; a note about the wrong matter costs the firm's trust.

Source of truth for the shapes: the overlay's ``shared/identifier_filter.py``,
the one copy, which the outbound gate runs. A shape change
there is a change here; ``tests/test_note_verbs.py`` pins the parity.
"""

from __future__ import annotations

import datetime
import re
from collections.abc import Iterable
from dataclasses import dataclass

from records_contract import dashes

# identifier_filter._A_NUMBER_RE / _RECEIPT_RE / _SSN_RE / _CASE_RE, verbatim.
_A_NUMBER_RE = re.compile(r"\bA#?[-\s]?(?:\d[-\s]?){8,9}\b")
_RECEIPT_RE = re.compile(r"\b[A-Z]{3}\d{10}\b")
_SSN_RE = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
_CASE_RE = re.compile(
    r"\b(?:\d{1,2}:\d{2}-[a-z]{2}-\d{3,6}"
    r"|No\.?\s?\d{2,4}-\d{2,6}"
    r"|\d{4}-[A-Z]{2}-\d{3,4}"
    r"|[A-Z]{2}-\d{4}-\d{4})\b",
    re.IGNORECASE,
)
# identifier_filter._YEAR and _DATE_RES (the overlay's, with ordinal day suffixes).
_YEAR = r"(?:,?\s+\d{4}|\s*-\s*(?:19|20)\d{2})\b"
_DATE_RES: tuple[re.Pattern[str], ...] = (
    re.compile(r"\b\d{1,2}/\d{1,2}/\d{2,4}\b"),
    re.compile(r"\b\d{1,2}-\d{1,2}-\d{2,4}\b"),
    re.compile(r"\b\d{4}-\d{2}-\d{2}(?![\d-])"),
    re.compile(
        r"\b(?:January|February|March|April|May|June|July|August|September|"
        r"October|November|December|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|"
        r"Nov|Dec)\.?(?:\s+|\s*-\s*)\d{1,2}(?:st|nd|rd|th)?" + _YEAR,
        re.IGNORECASE,
    ),
    re.compile(
        r"\b\d{1,2}(?:st|nd|rd|th)?(?:\s+|-)(?:January|February|March|April|May|June"
        r"|July|August|September|October|November|December|Jan|Feb|Mar|Apr|Jun"
        r"|Jul|Aug|Sep|Sept|Oct|Nov|Dec)\.?" + _YEAR,
        re.IGNORECASE,
    ),
)
_DATE_STRPTIME_FORMATS: tuple[str, ...] = (
    "%m/%d/%Y",
    "%m/%d/%y",
    "%m-%d-%Y",
    "%m-%d-%y",
    "%Y-%m-%d",
    "%B %d, %Y",
    "%B %d %Y",
    "%b %d, %Y",
    "%b %d %Y",
    "%d %B %Y",
    "%d %b %Y",
)
# identifier_filter._BARE_MATTER_NUMBER_RE, word-anchored for a scan of prose.
_BARE_RUN_RE = re.compile(r"(?<![0-9])\d{3,10}(?![0-9])")


@dataclass(frozen=True)
class Hit:
    kind: str
    raw: str
    canonical: str
    span: tuple[int, int]


def _canon_digits(raw: str) -> str:
    """identifier_filter._canon_digits."""
    return re.sub(r"[^0-9A-Za-z]", "", raw).upper()


def _canon_a_number(raw: str) -> str:
    """identifier_filter._canon_a_number."""
    return "A" + re.sub(r"\D", "", raw)


def _canon_date(raw: str) -> str | None:
    """identifier_filter._canon_date."""
    s = re.sub(r"\s+", " ", raw.strip()).rstrip(".")
    s = s.replace(".", "")
    if re.search(r"[A-Za-z]", s):
        s = re.sub(r"\s*-\s*", " ", s)
    s = re.sub(r"\b(\d{1,2})(?:st|nd|rd|th)\b", r"\1", s, flags=re.IGNORECASE)
    for fmt in _DATE_STRPTIME_FORMATS:
        try:
            return datetime.datetime.strptime(s, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return None


def structured(text: str) -> list[Hit]:
    """identifier_filter._extract(text, include_names=False): every structured
    identifier the overlay gate would block on."""
    hits: list[Hit] = []
    if not isinstance(text, str) or not text:
        return hits
    for m in dashes.finditer(_A_NUMBER_RE, text):
        hits.append(Hit("a_number", m.group(0), _canon_a_number(m.group(0)), m.span()))
    for m in _RECEIPT_RE.finditer(text):
        hits.append(Hit("receipt_number", m.group(0), _canon_digits(m.group(0)), m.span()))
    for m in dashes.finditer(_SSN_RE, text):
        hits.append(Hit("ssn", m.group(0), _canon_digits(m.group(0)), m.span()))
    for m in dashes.finditer(_CASE_RE, text):
        hits.append(Hit("case_number", m.group(0), _canon_digits(m.group(0)), m.span()))
    for pat in _DATE_RES:
        for m in dashes.finditer(pat, text):
            canon = _canon_date(m.group(0))
            if canon:
                hits.append(Hit("date", m.group(0), canon, m.span()))
    return [h for h in hits if h.canonical]


def _inside(span: tuple[int, int], spans: Iterable[tuple[int, int]]) -> bool:
    return any(a <= span[0] and span[1] <= b for a, b in spans)


def bare_runs(text: str, *, outside: Iterable[tuple[int, int]] = ()) -> list[Hit]:
    """Three-to-ten-digit runs not inside one of ``outside``'s spans."""
    spans = list(outside)
    return [
        Hit("bare_number", m.group(0), m.group(0), m.span())
        for m in _BARE_RUN_RE.finditer(text or "")
        if not _inside(m.span(), spans)
    ]


def ambient_dates(now: datetime.datetime | None = None) -> frozenset[str]:
    """outbound._ambient_dates: UTC today and yesterday."""
    today = (now or datetime.datetime.now(datetime.timezone.utc)).date()
    return frozenset({today.isoformat(), (today - datetime.timedelta(days=1)).isoformat()})


def uncorroborated(
    note: str,
    anchor: str,
    *,
    now: datetime.datetime | None = None,
    filed: Iterable[str] = (),
    thread: Iterable[str] = (),
) -> list[Hit]:
    """The identifiers in ``note`` that neither ``anchor`` (the request's
    subject and body as text), nor any of ``thread`` (each other message the
    firm sent in that conversation), nor any of ``filed`` (the text of each
    document this delivery files) carries. Empty means every identifier
    corroborates.

    ``thread`` (2026-12-02): a note answering an attorney's follow-up was
    refused the request's own matter number, which the follow-up did not
    repeat. The firm's earlier messages in the same conversation vouch too.

    ``filed`` (2026-12-02): three of five real delivery notes in one evening
    were refused for true facts the filed documents state (a prior accident's
    dates, a statute number, a page cite), none of which the request email
    carried. A number or date is now vouched for by the request OR by the
    documents being filed with the note, each text scanned on its own (never
    joined, so no run is made across two documents), and by nothing else: not
    the matter's other files.

    A filed document vouches for a bare number by its digit runs, with two
    exceptions (2026-12-03, when filed PDFs began to be read):

    * a CODE, a filed token whose digits are joined to letters ("CIV-010",
      "25CV01234"), vouches only as that whole token: the note's token holding
      the number must be the same code, case aside. So a form number CIV-010
      cannot vouch for a matter number 010;
    * a run inside one of the filed text's own dates or case numbers vouches
      for nothing on its own: a revision date's year is not a bare year. Those
      identifiers still match whole, by canonical form.

    Every other filed run vouches as a run, so "$100,000.00" vouches for
    "$100,000", "pp. 318-320" for "page 318" and "section 4127(a)" for
    "section 4127": true numbers like those the 2026-12-02 notes were refused
    for. The request and thread channels keep every digit run: "Matter 203795"
    and "No. 24-203795" in the firm's own email both vouch for 203795."""
    note_hits = structured(note)
    firm = [anchor or "", *(t for t in thread if isinstance(t, str))]
    docs = [t for t in filed if isinstance(t, str)]
    known = {h.canonical for src in (*firm, *docs) for h in structured(src)}
    known_runs = {m.group(0) for src in firm for m in _BARE_RUN_RE.finditer(src)}
    codes: set[str] = set()
    for src in docs:
        runs, found = _filed_runs_and_codes(src)
        known_runs |= runs
        codes |= found
    ambient = ambient_dates(now)
    out = [h for h in note_hits if h.canonical not in known and not (h.kind == "date" and h.canonical in ambient)]
    out += [
        h
        for h in bare_runs(note, outside=[h.span for h in note_hits])
        if h.canonical not in known_runs and _token_at(dashes.fold(note), h.span).upper() not in codes
    ]
    return out


#: A token whose digits are joined to letters, with at most a hyphen between:
#: a form number or a court's case number ("CIV-010", "25CV01234").
_CODE_RE = re.compile(r"[A-Za-z]-?\d|\d-?[A-Za-z]")


def _strip_token(raw: str) -> str:
    """A whitespace-delimited token without the punctuation around it:
    "(CIV-010]," is "CIV-010"."""
    return re.sub(r"^[^0-9A-Za-z]+|[^0-9A-Za-z]+$", "", raw)


def _token_at(text: str, span: tuple[int, int]) -> str:
    """The whole token of ``text`` that holds ``span``."""
    start = span[0]
    while start > 0 and not text[start - 1].isspace():
        start -= 1
    end = span[1]
    while end < len(text) and not text[end].isspace():
        end += 1
    return _strip_token(text[start:end])


def _filed_runs_and_codes(text: str) -> tuple[set[str], set[str]]:
    """A filed text's (digit runs that vouch alone, codes upper-cased). A token
    overlapping one of the text's own structured identifiers gives neither."""
    spans = [h.span for h in structured(text)]
    runs: set[str] = set()
    codes: set[str] = set()
    for m in re.finditer(r"\S+", text):
        tok = m.group(0)
        if not any(c.isdigit() for c in tok) or any(a < m.end() and m.start() < b for a, b in spans):
            continue
        if _CODE_RE.search(dashes.fold(tok)):
            codes.add(_strip_token(dashes.fold(tok)).upper())
        if not _CODE_RE.search(tok):
            runs |= {r.group(0) for r in _BARE_RUN_RE.finditer(tok)}
    return runs, codes


def new_message_scan(note: str, *, now: datetime.datetime | None = None) -> tuple[list[str], list[Hit]]:
    """A new-message note has no request email to corroborate against
    (2026-10-16). Returns (every distinct bare digit run, in order of first
    appearance; every structured identifier that is not an ambient date).
    The runs must each be a Smokeball matter or a number SMD declared plain
    (``note_verbs``); the structured ones are listed in the dry run SMD reads
    and bound into its digest, since nothing on the seat can vouch for them."""
    hits = structured(note)
    ambient = ambient_dates(now)
    others = [h for h in hits if not (h.kind == "date" and h.canonical in ambient)]
    runs: list[str] = []
    for h in bare_runs(note, outside=[h.span for h in hits]):
        if h.canonical not in runs:
            runs.append(h.canonical)
    return runs, others


__all__ = ["Hit", "ambient_dates", "bare_runs", "new_message_scan", "structured", "uncorroborated"]
