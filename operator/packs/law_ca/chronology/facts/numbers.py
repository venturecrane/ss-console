"""Numbers in one spelling, for the fact list's merge and write checks and for the page check. $0, no I/O.

Ported from the old route (``runners/jobs/jobs/stages/visit_check_rules.py`` and
``medchron/update/values.py``) with both its readings: the fact list's (the default, the old ``v1``) and
the page check's (``page=True``, looser on spacing and reading every date the cut reads). The pack imports
only the standard library, ``workrunner.api`` and itself, so the code is copied, not shared. The parity
test (``runners/jobs/tests/test_chron_facts_parity.py``) runs both copies on the same made-up text until the
old route is removed.

A value is compared, never its spelling: dates, times, thousands and spinal levels in one spelling
(``prep``); 209.0 = 209, 02 = 2, 02/03/25 = 2/3/2025 (``norm_number``); a clock time as a time, never a
number (``fact_number_list``), matched on a 12-hour dial (``same_time``). Phone and fax numbers and
citations are never values.
"""

from __future__ import annotations

import re
from typing import Hashable, Iterable

from packs.law_ca.chronology.facts.dates import date_spans

Key = tuple[Hashable, int]

#: A citation as an entry prints it: "(Exhibit 4 - p. 3-5)" or "(FILE: a.pdf, p. 2)".
CITES = re.compile(r"\((?:Exhibit \d+[^()]*|FILE:[^()]*)\)")
#: An exhibit citation, loosely spelled, taken out before numbers are read.
CITE = re.compile(r"\(Exhibit (\d+)\s*(?:-\s*p\.\s*([0-9,\s\-]+?))?\s*(?:,\s*machine transcription)?\)")
NUM = re.compile(r"\d+(?:[.,/:]\d+)*")


def norm_number(tok: str) -> str:
    if re.fullmatch(r"\d+\.\d+", tok):
        whole, frac = tok.split(".")
        frac = frac.rstrip("0")
        return str(int(whole)) + ("." + frac if frac else "")
    parts = re.split(r"([/:,.])", tok)
    nums, seps = parts[0::2], parts[1::2]
    if not all(p.isdigit() for p in nums):
        return tok
    vals = [str(int(p)) for p in nums]
    if len(vals) == 3 and seps == ["/", "/"] and len(nums[2]) == 2:
        vals[2] = str(2000 + int(nums[2]))  # m/d/yy -> m/d/yyyy
    return "".join(v + (seps[i] if i < len(seps) else "") for i, v in enumerate(vals))


#: A clock time, two spellings: "h:mm" (with or without am/pm), or four
#: digits read as a 24-hour time ONLY beside a time cue ("at 0800", "@2015",
#: "0800 hrs", "0800h"). A bare four-digit number stays a number ("2015" is a
#: year as often as a time). Three kinds never equal one another: a 24-hour
#: time ("08:00", "20:15", "at 0800"), a 12-hour time with am/pm, and an hour
#: 1 to 12 with neither ("8:00": morning or evening). n/n is never read as a
#: date: "pain 3/10" and "strength 4/5" stay fractions. Unequal spellings stay
#: unequal (2026-12-02, decided in the visit-once plan, since replaced by
#: visit-first: fail toward keeping). Seconds are
#: read and kept ("08:00:15" is not "08:00:45", nor "08:00").
_CUED = re.compile(r"(?:(?<![a-z])at\s+|@\s*)(\d{4})(?!\d)|(?<![\d:./])(\d{4})\s*(?:hrs?\b|h\b)", re.I)
_HMM = re.compile(r"(?<![\d:./])(\d{1,2}):(\d{2})(?::(\d{2}))?(?![\d:])(?:\s*([ap])\.?\s?m\b\.?)?", re.I)


def _clock(hh: str, mm: str, ampm: str | None, military: bool, ss: str | None = None) -> str | None:
    h, m = int(hh), int(mm)
    if h > 23 or m > 59 or (ss is not None and int(ss) > 59):
        return None
    mm = mm + (f":{ss}" if ss is not None else "")
    if ampm:
        return f"t12 {h}:{mm}{ampm.lower()}m" if 1 <= h <= 12 else None
    if military or hh.startswith("0") or h == 0 or h >= 13:
        return f"t24 {h:02d}:{mm}"
    return f"t? {h}:{mm}"


def fact_number_list(text: str | None) -> list[str]:
    """`fact_numbers` with each occurrence kept, in reading order: times first
    (cued, then h:mm), then the other numbers. A value stated twice is listed twice."""
    t = CITE.sub("", text or "")
    out: list[str] = []

    def cued(m: re.Match[str]) -> str:
        d = m.group(1) or m.group(2)
        out.append(_clock(d[:2], d[2:], None, True) or d)
        return " "

    def hmm(m: re.Match[str]) -> str:
        c = _clock(m.group(1), m.group(2), m.group(4), False, m.group(3))
        if c is None:
            return m.group(0)
        out.append(c)
        return " "

    t = _HMM.sub(hmm, _CUED.sub(cued, t))
    return out + [norm_number(x) for x in NUM.findall(t)]


def fact_numbers(text: str | None) -> set[str]:
    """`numbers` with clock times read as times (see `_CUED`): the one number
    normalisation the collapse and its falsifier share."""
    return set(fact_number_list(text))


#: A CLINICAL value is a lab, vital or dose: a number carrying a unit, a
#: blood pressure, or a number after a vital or lab name. Page, fax, print
#: date, record-number and time digits carry none of these, so two copies of
#: one record that differ only in their fax stamp state the same values.
_UNIT = r"mg/dl|mmol/l|g/dl|meq/l|u/l|mg|mcg|ug|meq|ml|cc|units?|iu|mmhg|bpm|kg|lbs?|cm|mm|%|°\s?[fc]"
_WITH_UNIT = re.compile(rf"(?<![\d.])(\d+(?:\.\d+)?)\s*({_UNIT})(?![a-z])", re.I)
_BP = re.compile(r"(?<![\d/])(\d{3})\s*/\s*(\d{2,3})(?![\d/])")
_BP_NAMED = re.compile(r"\b(?:bp|blood pressure)\b\D{0,12}?(\d{2,3})\s*/\s*(\d{2,3})(?![\d/])", re.I)
_NAMED = re.compile(
    r"\b(pulse|heart rate|hr|temp(?:erature)?|resp(?:iratory rate|irations)?|rr|spo2|o2 sat(?:uration)?|"
    r"weight|wt|height|bmi|glucose|a1c|hgb|hemoglobin|wbc|platelets?|creatinine|inr|pain)\b"
    r"[^\d\n]{0,15}?(\d+(?:\.\d+)?)",
    re.I,
)


def clinical_values(text: str | None) -> set[str]:
    """The labs, vitals and doses `text` states, one spelling each."""
    t = CITE.sub("", text or "")
    out = {f"{norm_number(n)} {u.lower().replace(' ', '')}" for n, u in _WITH_UNIT.findall(t)}
    out |= {f"bp {a}/{b}" for a, b in _BP.findall(t) + _BP_NAMED.findall(t)}
    out |= {f"{k.lower()[:4]} {norm_number(n)}" for k, n in _NAMED.findall(t)}
    return out


_MONTH_NAMES = (("jan", "january"), ("feb", "february"), ("mar", "march"), ("apr", "april"), ("may",),
                ("jun", "june"), ("jul", "july"), ("aug", "august"), ("sep", "sept", "september"),
                ("oct", "october"), ("nov", "november"), ("dec", "december"))  # fmt: skip
MONTHS = {m: i for i, names in enumerate(_MONTH_NAMES, 1) for m in names}
_MON = "|".join(sorted(MONTHS, key=len, reverse=True))
_MDY_NAME = re.compile(rf"\b({_MON})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s+(\d{{4}})\b", re.I)
_DMY_NAME = re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+({_MON})\.?,?\s+(\d{{4}})\b", re.I)
_ISO = re.compile(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b")
_DASHED = re.compile(r"\b(\d{1,2})-(\d{1,2})-(\d{2}|\d{4})\b")
_THOUSANDS = re.compile(r"(?<![\d.,/:])(\d{1,3})((?:,\d{3})+)(?![\d,])")
#: A phone or fax number: never a clinical number.
_PHONE = re.compile(r"(?i)(?<![\d/.])(?:\+?1[\s.-]?)?(?:\(\d{3}\)\s*\d{3}[\s.-]?\d{4}|\d{3}[.-]\d{3}[.-]\d{4})(?![\d/])|"
                    r"\b(?:phone|fax|tel|ph|cell)\b\W{0,4}\d{10}\b")  # fmt: skip
#: A spinal level in any spelling ("C6-7", "C6-C7", "C67", "C6 7", "L5-S1"): one spelling.
_LEVEL = re.compile(r"(?<![A-Za-z0-9])([CTL])(\d{1,2})\s?[-\u2013/]?\s?([CTLS]?)(\d{1,2})(?!\d)", re.I)
#: Run first: "C67" (two single digits run together) before the spaced spellings.
_LEVEL_RUN = re.compile(r"(?<![A-Za-z0-9])([CTL])(\d)()(\d)(?![\d.])", re.I)
_NEXT = {"C": "T", "T": "L", "L": "S"}
_LAST = {"C": 7, "T": 12, "L": 5}
#: OCR's space inside a word a number sits beside ("67 y ear old").
_OCR_YEAR = re.compile(r"(?i)\b(y)\s+(ears?)\b")


def _level(m: re.Match[str]) -> str:
    a, b = m.group(1).upper(), (m.group(3) or m.group(1)).upper()
    n1, n2 = int(m.group(2)), int(m.group(4))
    if (b == a and n2 == n1 + 1) or (b == _NEXT.get(a) and n1 == _LAST.get(a) and n2 == 1):
        return f"{a}{n1}-{b}{n2}"
    return m.group(0)


FILE_CITE = re.compile(r"\(FILE:\s*((?:(?!,\s*p\.).)+?)((?:,\s*p\.\s*[0-9,\s\-]+)+)\)")
EX_CITE = re.compile(r"\(Exhibit (\d+)(?:\s*-\s*p\.\s*([0-9,\s\-]+?))?\s*\)")
TRAILING_CITES = re.compile(r"(?:\s*" + CITES.pattern + r")+\.?\s*$")
#: Spaces around a slash between two numbers ("6 /10", "128 / 84"): one value, printed loosely.
_SLASH = re.compile(r"(?<=\d)[ \t]*/[ \t]*(?=\d)")
#: A score out of ten in words ("6 of 10", "6 out of 10"): the same value as "6/10".
_OUT_OF_TEN = re.compile(r"(?i)\b(\d{1,2})\s+(?:out\s+)?of\s+10\b(?![./]?\d)")
#: A comma between two numbers with no space, not a thousands separator ("68,21", "Sep 5,2024").
_BARE_COMMA = re.compile(r"(?<=\d),(?=\d)(?!\d{3}(?!\d))")
#: Two table cells printed with no space between them (2026-12-05): a date's year run into the next
#: date ("Oct 09, 2024Sep 05, 2024", "10/09/202409/05/2024"), or a score out of ten run into the next
#: ("-3/107/10"). Read as one number, a true value is "on no page"; set apart, each is itself.
_GLUED_YEAR = re.compile(
    r"(\b\d{1,2}/\d{1,2}/\d{4}(?=\d)|\b[A-Z][a-z]{2,8}\.? \d{1,2}, \d{4}(?=\d)|\d{4}(?=[A-Z][a-z]{2,8}\.? \d))"
)
_GLUED_TEN = re.compile(r"(?<=\d/10)(?=\d{1,2}/10(?:\b|\d{1,2}/10))")


def unglue(t: str) -> str:
    """Adjacent table cells set apart (``_GLUED_YEAR``, ``_GLUED_TEN``): two dates, a date and the
    number printed after it, and two or more n/10 scores in a run."""
    return _GLUED_TEN.sub(" ", _GLUED_YEAR.sub(r"\1 ", t))


def _dates(t: str) -> str:
    """Every date the cut reads (``visits.signals``), in one spelling (m/d/yyyy), a time
    glued to its year set apart."""
    out, at = [], 0
    for a, b, iso in date_spans(t):
        if a >= at:
            y, m, d = iso.split("-")
            out += [t[at:a], f"{int(m)}/{int(d)}/{y}", " " * t[b : b + 1].isdigit()]
            at = b
    return "".join([*out, t[at:]])


def prep(text: str, *, page: bool = False) -> str:
    """Citations out; dates in one spelling (m/d/yyyy); thousands separators out. The fact list's reading
    (the old route's ``v1``) stops there. The page check's (`page`) also closes a slash between numbers up,
    reads a score "of 10" as "/10", spaces a bare comma between numbers, sets glued table cells apart, and
    reads every date the cut reads (``dates.date_spans``)."""
    t = CITES.sub(" ", text or "")
    t = _PHONE.sub(" ", t)
    if page:
        t = _dates(_BARE_COMMA.sub(", ", _OUT_OF_TEN.sub(r"\1/10", unglue(_SLASH.sub("/", t)))))
    t = _LEVEL.sub(_level, _LEVEL_RUN.sub(_level, _OCR_YEAR.sub(r"\1\2", t)))
    t = _MDY_NAME.sub(lambda m: f"{MONTHS[m.group(1).lower()]}/{int(m.group(2))}/{m.group(3)}", t)
    t = _DMY_NAME.sub(lambda m: f"{MONTHS[m.group(2).lower()]}/{int(m.group(1))}/{m.group(3)}", t)
    t = _ISO.sub(lambda m: f"{int(m.group(2))}/{int(m.group(3))}/{m.group(1)}", t)
    t = _DASHED.sub(lambda m: f"{int(m.group(1))}/{int(m.group(2))}/{m.group(3)}", t)
    return _THOUSANDS.sub(lambda m: m.group(1) + m.group(2).replace(",", ""), t)


def key_of(tok: str) -> str:
    """A time keys as ``t HH:MM`` (AM/PM resolved when stated), never as a number."""
    m = re.fullmatch(r"t24 (\d{2}):(\d{2}(?::\d{2})?)", tok)
    if m:
        return f"t {int(m.group(1)):02d}:{m.group(2)}"
    m = re.fullmatch(r"t12 (\d{1,2}):(\d{2}(?::\d{2})?)([ap])m", tok)
    if m:
        return f"t {int(m.group(1)) % 12 + (12 if m.group(3) == 'p' else 0):02d}:{m.group(2)}"
    m = re.fullmatch(r"t\? (\d{1,2}):(\d{2}(?::\d{2})?)", tok)
    return f"t {int(m.group(1)):02d}:{m.group(2)}" if m else tok


def number_keys(text: str, *, page: bool = False) -> list[str]:
    """The values `text` states outside its citations, one key each (``prep``'s `page`)."""
    return sorted({key_of(t) for t in fact_numbers(prep(text, page=page))})


def same_time(k: str) -> set[str]:
    """A value's spellings as a clock time on a 12-hour dial: "t 20:15", "t 08:15",
    "8:15 pm" and a bare "2015" or "0815" are one time; any other value is itself."""
    m = re.fullmatch(r"t (\d{2}):(\d{2}(?::\d{2})?)", k) or re.fullmatch(r"(\d{1,2})(\d{2})", k)
    if not m or int(m.group(1)) > 23 or int(m.group(2)[:2]) > 59:
        return {k}
    return {k, f"t12 {int(m.group(1)) % 12}:{m.group(2)}"}


def in_pool(k: str, pool: set[str]) -> bool:
    return k in pool or bool(same_time(k) & {x for p in pool for x in same_time(p)})


def key_pool(text: str) -> set[str]:
    """Every value `text` states, each spelling once, in the page check's reading."""
    return {key_of(t) for t in fact_number_list(prep(text, page=True))}


def values(text: str) -> set[str]:
    """The labs, vitals and doses `text` states, in the page check's reading."""
    return clinical_values(prep(text, page=True))


def value_number(cv: str) -> str:
    """The number of a clinical value (``bp 142/88`` -> 142/88, ``10 mg`` -> 10)."""
    return next((norm_number(t) for t in cv.split() if any(c.isdigit() for c in t)), "")


def expand(spec: str, cap: int = 500) -> list[int]:
    out: list[int] = []
    for part in (spec or "").split(","):
        a, _, b = part.strip().partition("-")
        try:
            lo, hi = int(a), int(b or a)
        except ValueError:
            continue
        out.extend(range(lo, min(hi, lo + cap) + 1))
    return out


def file_name(raw: str) -> str:
    return re.sub(r"\s*\[fileId [^\]]*\]", "", raw).strip()


def cites_of(text: str, alias: dict[str, Hashable] | None = None) -> set[Key]:
    """(file, page) of every citation; a FILE name maps through `alias` (name -> exhibit).
    One bracket may hold several, split at ";" ("(Exhibit 1 - p. 2; Exhibit 3 - p. 4)")."""
    out: set[Key] = set()
    for m in CITES.finditer(text or ""):
        for piece in m.group(0)[1:-1].split(";"):
            one = f"({piece.strip()})"
            for name, spec in FILE_CITE.findall(one):
                k = file_name(name)
                k2: Hashable = (alias or {}).get(k, k)
                out |= {(k2, p) for g in re.split(r",\s*p\.\s*", spec) for p in expand(g.strip(", p."))}
            for ex, spec in EX_CITE.findall(one):
                out |= {(int(ex), p) for p in expand(spec)}
    return out


def page_spec(pages: list[int]) -> str:
    """Sorted pages in the house form: a run of consecutive pages as one range ("3-5, 9")."""
    runs: list[list[int]] = []
    for p in pages:
        if runs and p == runs[-1][-1] + 1:
            runs[-1].append(p)
        else:
            runs.append([p])
    return ", ".join(f"{r[0]}-{r[-1]}" if len(r) > 1 else str(r[0]) for r in runs)


def cite_text(pages: Iterable[Key]) -> str:
    """``(Exhibit 4 - p. 3-5, 15)`` per exhibit; ``(FILE: name, p. 2)`` for a file with no number."""
    by: dict[Hashable, list[int]] = {}
    for k, p in sorted(set(pages), key=lambda kp: (str(type(kp[0])), str(kp[0]), kp[1])):
        by.setdefault(k, []).append(p)
    return " ".join(f"(Exhibit {k} - p. {page_spec(ps)})" if isinstance(k, int)
                    else f"(FILE: {k}, p. {page_spec(ps)})" for k, ps in by.items())  # fmt: skip


__all__ = ["CITES", "EX_CITE", "FILE_CITE", "TRAILING_CITES", "cite_text", "cites_of", "clinical_values",
           "fact_numbers", "in_pool", "key_pool", "norm_number", "number_keys", "page_spec", "prep", "values",
           "value_number"]  # fmt: skip
