"""`respdue`: the rules a written discovery set's response due date is worked
out by, and the words that name a set. $0: no model reads anything here.
The rows themselves are built in ``discsets.py``.

From the date a set was served: 30 days (CCP 2030.260(a), 2031.260(a),
2033.250(a)), plus the days the method of service adds, the method read from
the set's own proof of service: mail +5 calendar days within California, +10
when an address on the proof is in another state, +20 when one is outside the
United States (CCP 1013(a)); electronic service +2 court
days (CCP 1010.6(a)(3)(B)) until ``ESERVICE_DAYS_END``; overnight delivery +2 court days (CCP 1013(c));
fax +2 court days (CCP 1013(e)); personal service none. The last day moves to
the next court day when it is not one (CCP 2016.060, ``courtdays.py``).
A proof that names no method, or more than one (a printed check-box form), is
30 days from service, labelled "computed".
"""

from __future__ import annotations

import datetime as dt
import re
from typing import Callable

from . import courtdays, discdetails as dd

TAG_PAPERS = "papers"
TAG_COMPUTED = "computed"
#: A date read from a file's own name ("Form Interrogatories Set One - 11-17-2026.pdf").
TAG_FILE_NAME = "file name"
RESPONSE_DAYS = 30
KINDS = (dd.INTERROGATORIES, dd.DOCUMENTS, dd.ADMISSIONS)
_KIND_OF = (
    (dd.INTERROGATORIES, re.compile(r"(?i)interrogator|\b[fs]?rogs?\b")),
    (dd.DOCUMENTS, re.compile(r"(?i)production|inspection|\brfps?\b|\bdocuments?\b")),
    (dd.ADMISSIONS, re.compile(r"(?i)admission|\brfas?\b")),
)
#: method: (how a proof of service says it, calendar days, court days, the rule).
METHODS: dict[str, tuple[re.Pattern[str], int, int, str]] = {
    "mail": (
        re.compile(
            r"(?i)\bby\s+(first[- ]class\s+|u\.?\s?s\.?\s+)?mail\b|\bdeposit(ed|ing)?\b[^.]{0,60}\b(united states|u\.?\s?s\.?)\s+(mail|postal)"
        ),
        5,
        0,
        "CCP 1013(a)",
    ),
    "electronic": (
        re.compile(
            r"(?i)\belectronic(ally)?\s+(service|served|transmi\w+|mail)\b|\be-?service\b|\bby\s+e-?mail\b|\be-?served\b"
        ),
        0,
        2,
        "CCP 1010.6(a)(3)(B)",
    ),
    "overnight": (
        re.compile(r"(?i)\bovernight\s+(delivery|courier|mail)\b|\bfederal\s+express\b|\bfedex\b|\bexpress\s+mail\b"),
        0,
        2,
        "CCP 1013(c)",
    ),
    "fax": (re.compile(r"(?i)\bby\s+(fax|facsimile)\b|\bfacsimile\s+transmission\b"), 0, 2, "CCP 1013(e)"),
    "personal": (
        re.compile(r"(?i)\bpersonal(ly)?\s+(service|served|deliver\w*)\b|\bhand[- ]deliver\w*\b"),
        0,
        0,
        "CCP 1011",
    ),
}
#: The day the two court days electronic service adds are gone: Assembly Bill 540 (Stats. 2026, ch. 263) amends
#: CCP 1010.6 "to eliminate the two-day extension" (the Judicial Council Rules Committee's notice of 2026-11-13,
#: https://courts.ca.gov/system/files/file/rules-20261116-noticeandagenda.pdf). Mail, overnight and fax are in
#: CCP 1013. Whether a set served before that day keeps the two days for a period ending after it is not known to
#: be settled, so neither side is told a date it could be wrong to rely on (``due_from_service``).
ESERVICE_DAYS_END = dt.date(2027, 1, 1)
_POS = re.compile(r"(?i)proof\s+of\s+(electronic\s+)?service")
#: Where a mailed paper went (CCP 1013(a)): +5 calendar days when the place of
#: address and of mailing are in California, +10 when either is elsewhere in
#: the United States, +20 when either is outside it.
#: https://leginfo.legislature.ca.gov/faces/codes_displaySection.xhtml?lawCode=CCP&sectionNum=1013
PLACE_CA, PLACE_US, PLACE_ABROAD = "within California", "outside California", "outside the United States"
MAIL_DAYS = {PLACE_CA: 5, PLACE_US: 10, PLACE_ABROAD: 20}
_STATE_NAMES = {
    "alabama": "AL", "alaska": "AK", "arizona": "AZ", "arkansas": "AR", "california": "CA", "colorado": "CO",
    "connecticut": "CT", "delaware": "DE", "florida": "FL", "georgia": "GA", "hawaii": "HI", "idaho": "ID",
    "illinois": "IL", "indiana": "IN", "iowa": "IA", "kansas": "KS", "kentucky": "KY", "louisiana": "LA",
    "maine": "ME", "maryland": "MD", "massachusetts": "MA", "michigan": "MI", "minnesota": "MN",
    "mississippi": "MS", "missouri": "MO", "montana": "MT", "nebraska": "NE", "nevada": "NV",
    "new hampshire": "NH", "new jersey": "NJ", "new mexico": "NM", "new york": "NY", "north carolina": "NC",
    "north dakota": "ND", "ohio": "OH", "oklahoma": "OK", "oregon": "OR", "pennsylvania": "PA",
    "rhode island": "RI", "south carolina": "SC", "south dakota": "SD", "tennessee": "TN", "texas": "TX",
    "utah": "UT", "vermont": "VT", "virginia": "VA", "washington": "WA", "west virginia": "WV",
    "wisconsin": "WI", "wyoming": "WY", "district of columbia": "DC",
}  # fmt: skip
_STATE_CODES = set(_STATE_NAMES.values())
#: An address's state as its last line writes it: "Reno, NV 89501", "Reno, Nevada 89501".
_ZIP_STATE = re.compile(r"\b([A-Z]{2})\.?,?\s+\d{5}(?:-\d{4})?\b")
_NAMED_STATE = re.compile(
    r"(?i)\b(" + "|".join(sorted(_STATE_NAMES, key=len, reverse=True)).replace(" ", r"\s+") + r")\.?,?\s+\d{5}\b"
)
#: A foreign address: its line ends with the country ("Tijuana, Baja California,
#: Mexico"), or the proof says the place is outside the United States. A country
#: word inside a line ("9 India St", "La Canada Flintridge") is not one.
_ABROAD = re.compile(
    r"(?i)\boutside\s+(of\s+)?the\s+united\s+states\b|"
    r"(?<!new\s)\b(mexico|canada|united\s+kingdom|australia|philippines|japan|china|germany|france|india|korea)"
    r"\W*$"
)
TextOf = Callable[[str, str], "str | None"]
_ORDINALS = {
    "one": 1, "first": 1, "two": 2, "second": 2, "three": 3, "third": 3, "four": 4, "fourth": 4,
    "five": 5, "fifth": 5, "six": 6, "sixth": 6, "seven": 7, "seventh": 7, "eight": 8, "eighth": 8,
    "nine": 9, "ninth": 9, "ten": 10, "tenth": 10,
}  # fmt: skip
_SET_AFTER = re.compile(r"(?i)\bset\s*(?:no\.?|number|#)?\s*([a-z]+|\d+)\b")
_SET_BEFORE = re.compile(r"(?i)\b([a-z]+|\d+(?:st|nd|rd|th))\s+set\b")
#: A date written in a file's name: 11-17-2026, 11.17.26, 2026-11-17.
_NAME_DATE = re.compile(r"(?<!\d)(\d{1,2})[-._](\d{1,2})[-._](\d{4}|\d{2})(?!\d)|(?<!\d)(\d{4})-(\d{2})-(\d{2})(?!\d)")


def method_in(text: str | None) -> str | None:
    """The one method of service the paper's proof of service names; None when
    it has no proof of service, names none, or names more than one."""
    if not text:
        return None
    heads = list(_POS.finditer(text))
    if not heads:
        return None
    pos = text[heads[-1].start() :]
    hits = [k for k, (rx, *_r) in METHODS.items() if rx.search(pos)]
    return hits[0] if len(hits) == 1 else None


def mail_place(text: str | None) -> str:
    """Where a mailed set went, from its proof of service's addresses (CCP
    1013(a)): ``PLACE_ABROAD`` when one is outside the United States,
    ``PLACE_US`` when one is in another state, else ``PLACE_CA``. Read line
    by line: a line with a US state and ZIP is a US address, whatever else it
    says ("La Canada Flintridge, CA 91011", "9 India St, San Diego, CA 92101");
    a country counts only on a line with none. Unsure is California, the
    earlier due date."""
    heads = list(_POS.finditer(text or ""))
    pos = (text or "")[heads[-1].start() :] if heads else ""
    states: set[str] = set()
    abroad = False
    for line in pos.splitlines():
        here = {m.group(1) for m in _ZIP_STATE.finditer(line) if m.group(1) in _STATE_CODES}
        here |= {_STATE_NAMES[" ".join(m.group(1).lower().split())] for m in _NAMED_STATE.finditer(line)}
        states |= here
        abroad = abroad or (not here and bool(_ABROAD.search(line)))
    if abroad:
        return PLACE_ABROAD
    return PLACE_US if states - {"CA"} else PLACE_CA


def due_from_service(
    served: dt.date, method: str | None, place: str = PLACE_CA, ours: bool = True
) -> tuple[dt.date, str]:
    """(the due date, the rule it was worked out by) for a set served on
    ``served``; ``place``: where a mailed set went (``mail_place``). ``ours``:
    the firm's side answers it. Where the two electronic-service days may or
    may not still count (served before ``ESERVICE_DAYS_END``, ending on or
    after it), the firm's own response is due on the earlier date and the
    other side is late only after the later one (``other_reading``: the date not given)."""
    if method is None:
        due = courtdays.roll_forward(served + dt.timedelta(days=RESPONSE_DAYS))
        return (
            due,
            f"{RESPONSE_DAYS} days from service ({courtdays.ROLL_RULE}); the papers do not show how it was served",
        )
    _rx, cal, court, rule = METHODS[method]
    if method == "mail":
        cal = MAIL_DAYS[place]
    last = served + dt.timedelta(days=RESPONSE_DAYS + cal)
    due = courtdays.add_court_days(last, court) if court else courtdays.roll_forward(last)
    if method == "electronic" and due >= ESERVICE_DAYS_END:
        without = courtdays.roll_forward(last)
        ended = f"the 2 court days for electronic service end {ESERVICE_DAYS_END} (AB 540, Stats. 2026, ch. 263)"
        if served >= ESERVICE_DAYS_END:
            return without, f"served by {method}: {RESPONSE_DAYS} days; {ended} ({courtdays.ROLL_RULE})"
        whose = "the side served answers by the earlier date" if ours else "a response is late after the later date"
        return without if ours else due, (
            f"served by {method} before {ESERVICE_DAYS_END}: {RESPONSE_DAYS} days, {whose}; {ended}, and whether they "
            f"still count for papers served before then is to be confirmed ({courtdays.ROLL_RULE})"
        )
    extra = f" + {cal} days" if cal else (f" + {court} court days" if court else "")
    where = f" {place}" if method == "mail" and place != PLACE_CA else ""
    return due, f"served by {method}{where}: {RESPONSE_DAYS} days{extra} ({rule}; {courtdays.ROLL_RULE})"


def other_reading(served: dt.date, method: str | None, ours: bool) -> dt.date | None:
    """The second arguable due date of a set whose electronic-service days may or may not still count; None
    for every set with one date."""
    if method != "electronic" or served >= ESERVICE_DAYS_END:
        return None
    mine, theirs = (due_from_service(served, method, ours=x)[0] for x in (ours, not ours))
    return theirs if theirs != mine else None


def kind_of(set_name: str) -> str | None:
    return next((k for k, rx in _KIND_OF if rx.search(set_name or "")), None)


def set_no(text: str) -> int | None:
    """The set's number as its name writes it ("Set One", "Set No. 2", "Second Set")."""
    for rx in (_SET_AFTER, _SET_BEFORE):
        for m in rx.finditer(text or ""):
            w = m.group(1).lower()
            n = int(re.sub(r"\D", "", w)) if w[0].isdigit() else _ORDINALS.get(w)
            if n:
                return n
    return None


def name_date(name: str) -> str | None:
    """The last date written in a file's name, ISO; None when it has none."""
    found = None
    for m in _NAME_DATE.finditer(name or ""):
        try:
            if m.group(4):
                found = dt.date(int(m.group(4)), int(m.group(5)), int(m.group(6))).isoformat()
            else:
                y = int(m.group(3)) + (2000 if len(m.group(3)) == 2 else 0)
                found = dt.date(y, int(m.group(1)), int(m.group(2))).isoformat()
        except ValueError:
            continue
    return found
