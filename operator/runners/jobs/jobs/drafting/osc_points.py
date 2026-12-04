"""The attorney's points for a response to an Order to Show Cause, taken from
his own email word for word (design 2026-12-03, kind 3).

He writes his points in the request: "1) We served Kell on 9/2. 2) The hearing
is 12/12. 3) We ask the Court to discharge the OSC." The response prints them in
his order and in his words. One model call says where each point starts and
ends; code then proves each one:

* every point is a run of his email, character for character (only the white
  space between words may differ: an email wraps its lines), and what is placed
  is the email's own run, so the document carries his bytes, never the model's;
* the points come in the email's order, and no two overlap;
* every line of the email that no point uses is listed in the attorney notes.

A point the model rewords, merges from two places or reorders is refused; the
call is asked once more with the refusal, and a second refusal fails the job to
SMD (our machinery). An email with no points holds the job for SMD.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Callable

STAGE = "osc-points"
MAX_TOKENS = 4_000
SYSTEM = (
    "THE ATTORNEY'S POINTS FOR A RESPONSE TO AN ORDER TO SHOW CAUSE. You read an attorney's email asking for a "
    "response to an Order to Show Cause. List each point he wants the response to make, in the order he wrote "
    "them. Copy each point EXACTLY as it appears in the email, character for character: never reword, correct, "
    'join, summarize or reorder. Leave out his numbering label ("1)", "2.", "(a)"), greetings, the request '
    'itself ("Please prepare a response to the OSC on 2291") and his signature. When the email makes no point '
    'for the response, return an empty list. Reply with ONE JSON object and nothing else: {"points": [str]}'
)
RETRY = "Reply with the JSON object only."
#: A numbering label before a point: "1)", "2.", "(a)", "a.", "-", "*".
_LABEL = re.compile(r"^\s*(?:\(?\d{1,2}[.)]|\(?[a-z][.)]|[-*•])\s*$", re.I)


#: Between two of his points only white space and the next point's numbering
#: label may sit ("2)", "(b)", "-"): other words there are a point the read
#: dropped or cut short.
_GAP_LABEL = re.compile(r"^\s*(?:\(?\d{1,2}[.)]|\(?[a-z][.)]|[-*•])?\s*$", re.I)


class PointsUnproven(RuntimeError):
    """A point is not a run of his email, in order, after one retry."""


@dataclass(frozen=True)
class Point:
    """One of his points: where it sits in his email, and its text there."""

    start: int
    end: int
    text: str


@dataclass
class Points:
    points: list[Point]
    #: His email's lines (or the parts of lines) no point uses, for the notes.
    unused: list[str] = field(default_factory=list)


def _pattern(text: str) -> re.Pattern[str] | None:
    """``text`` as a pattern its own words match in order, any white space between."""
    words = text.split()
    return re.compile(r"\s+".join(re.escape(w) for w in words)) if words else None


def prove(email: str, claimed: list[str]) -> Points:
    """Each claimed point found in ``email`` after the last one's end. Raises
    ``PointsUnproven`` naming the first point that is not there."""
    out: list[Point] = []
    at = 0
    for i, text in enumerate(claimed, 1):
        pat = _pattern(text)
        m = pat.search(email, at) if pat else None
        if m is None:
            elsewhere = pat.search(email) if pat else None
            why = "comes before the point it follows" if elsewhere else "is not in the email word for word"
            raise PointsUnproven(f"point {i} {why}")
        out.append(Point(m.start(), m.end(), email[m.start() : m.end()]))
        at = m.end()
    for i, (a, b) in enumerate(zip(out, out[1:]), 1):
        left = [ln for ln in email[a.end : b.start].splitlines() if ln.strip() and not _GAP_LABEL.match(ln)]
        if left:
            raise PointsUnproven(f"point {i} or {i + 1} leaves out the email's words: {' '.join(left[0].split())[:80]}")
    return Points(out, unused(email, out))


def unused(email: str, points: list[Point]) -> list[str]:
    """The email's text no point covers, line by line, without blank lines and
    bare numbering labels."""
    covered = [False] * len(email)
    for p in points:
        covered[p.start : p.end] = [True] * (p.end - p.start)
    rest = "".join(c if not covered[i] else "\n" for i, c in enumerate(email))
    return [" ".join(ln.split()) for ln in rest.splitlines() if ln.strip() and not _LABEL.match(ln)]


def parse(text: str) -> list[str] | None:
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        obj = json.loads(text[start : end + 1])
    except ValueError:
        return None
    raw = obj.get("points") if isinstance(obj, dict) else None
    if not isinstance(raw, list) or not all(isinstance(x, str) for x in raw):
        return None
    return [x for x in raw if x.strip()]


def read(doorway: Any, model: str, email: str, log: Callable[[str], None]) -> Points:
    """His points, proven. An empty list is returned as no points (the caller
    holds the job). A ``LimitHold`` passes through."""
    messages: list[dict[str, Any]] = [{"role": "user", "content": f"THE EMAIL:\n\n{email}"}]
    refusal = ""
    for attempt in range(2):
        res = doorway.call(STAGE, model=model, system=SYSTEM, messages=messages, max_tokens=MAX_TOKENS, effort="")
        claimed = parse(res.text)
        if claimed is None:
            refusal = "the answer was not the JSON object"
            follow = RETRY
        else:
            try:
                return prove(email, claimed)
            except PointsUnproven as exc:
                refusal = str(exc)
                follow = f"Refused: {refusal}. Copy each point exactly as the email writes it, in its order. {RETRY}"
        if attempt == 1:
            break
        log(f"  osc points: {refusal}; asked once more")
        messages = [*messages, {"role": "assistant", "content": res.text or "{}"}, {"role": "user", "content": follow}]
    raise PointsUnproven(refusal)


#: A point about the OSC hearing says "hearing"; one about the CMC names it. A
#: date in any other point (when service was made, when the OSC issued) is his
#: fact, never compared.
_HEARING_WORDS = re.compile(r"(?i)\bhearing\b")
_CMC_WORDS = re.compile(r"(?i)\bCMC\b|case\s+management")
_MONTH = (
    r"(january|february|march|april|may|june|july|august|september|october|november|december|"
    r"jan|feb|mar|apr|jun|jul|aug|sept?|oct|nov|dec)"
)
#: A month and day with or without a year: "12/12", "12/12/25", "December 12", "Dec. 12, 2025".
_MD_SLASH = re.compile(r"(?<![\d/])(\d{1,2})/(\d{1,2})(?:/(\d{2}|\d{4}))?(?![\d/])")
_MD_WORDY = re.compile(rf"(?i)\b{_MONTH}\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?\b(?:,?\s+((?:19|20)\d{{2}}))?")
#: A case number as a court prints one: letters and digits together ("25CV01234", "CV-0001").
_CASE_TOKEN = re.compile(r"\b(?=[A-Za-z0-9-]*\d)(?=[A-Za-z0-9-]*[A-Za-z])[A-Za-z0-9][A-Za-z0-9-]{4,}[A-Za-z0-9]\b")
_MONTH_NO = {
    k: i
    for i, ks in enumerate(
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
        start=1,
    )
    for k in ks
}


def _month_days(text: str) -> list[tuple[int, int, int, int | None]]:
    """(where, month, day, year or None) for every date the point writes."""
    out = []
    for m in _MD_SLASH.finditer(text):
        y = int(m.group(3)) if m.group(3) else None
        out.append((m.start(), int(m.group(1)), int(m.group(2)), (y + 2000 if y is not None and y < 100 else y)))
    for m in _MD_WORDY.finditer(text):
        yr = int(m.group(3)) if m.group(3) else None
        out.append((m.start(), _MONTH_NO[m.group(1).lower()], int(m.group(2)), yr))
    return [(at, mo, d, y) for at, mo, d, y in out if 1 <= mo <= 12 and 1 <= d <= 31]


def _dates_for(text: str, kinds: list[str]) -> list[tuple[str, int, int, int | None]]:
    """Each date with the value it is about: the point's one kind, or, when the
    point names both the hearing and the CMC, the nearer of the two words before
    the date (a date with neither word before it is compared with nothing)."""
    pats = {"cmc": _CMC_WORDS, "osc_hearing": _HEARING_WORDS}
    out = []
    for at, mo, d, y in _month_days(text):
        if len(kinds) == 1:
            out.append((kinds[0], mo, d, y))
            continue
        before = {k: max((m.end() for m in pats[k].finditer(text, 0, at)), default=-1) for k in kinds}
        k = max(before, key=lambda kk: before[kk])
        if before[k] >= 0:
            out.append((k, mo, d, y))
    return out


def _said(mo: int, d: int, y: int | None) -> str:
    import calendar

    return f"{calendar.month_name[mo]} {d}" + (f", {y}" if y else "")


def _paper(name: str) -> str:
    return re.sub(r"(?i)\.(pdf|docx?|tiff?|png|jpe?g)$", "", name).strip()


def source_noun(name: str) -> str:
    """What the reply calls the paper ("The court's notice gives ..."), from its name."""
    low = name.lower()
    for word, noun in (("notice", "notice"), ("minute", "minute order"), ("order", "order"), ("ruling", "ruling")):
        if word in low:
            return noun
    return "paper"


def _date_differences(
    i: int, dates: list[tuple[int, int, int | None]], k: str, court: dict[str, Any]
) -> list[dict[str, Any]]:
    """Point ``i``'s dates about ``k`` that are not the court's ``k`` date."""
    import datetime as dt

    day = dt.date.fromisoformat(court["date"])
    return [
        {
            "kind": "point_date",
            "point": i,
            "what": "CMC" if k == "cmc" else "hearing",
            "given": _said(mo, d, y),
            "court": _said(day.month, day.day, day.year if y else None),
            "paper": _paper(court["name"]),
            "source": source_noun(court["name"]),
        }
        for mo, d, y in dates
        if (mo, d) != (day.month, day.day) or (y is not None and y != day.year)
    ]


def differences(points: list[Point], values: dict[str, Any], case_number: str) -> list[dict[str, Any]]:
    """Where a point's date for the hearing or the CMC, or a case number it
    writes, is not the court papers'. Code only; the document is never changed:
    each is one statement in the reply ("Left as you wrote it")."""
    out: list[dict[str, Any]] = []
    want = re.sub(r"[^A-Za-z0-9]", "", case_number).upper()
    for i, p in enumerate(points, 1):
        kinds = [k for k, pat in (("cmc", _CMC_WORDS), ("osc_hearing", _HEARING_WORDS)) if pat.search(p.text)]
        dated = _dates_for(p.text, kinds) if kinds else []
        for k in kinds:
            court = values.get(k)
            if court:
                out += _date_differences(i, [(mo, d, y) for kk, mo, d, y in dated if kk == k], k, court)
        for tok in _CASE_TOKEN.findall(p.text) if want else []:
            got = re.sub(r"[^A-Za-z0-9]", "", tok).upper()
            looks = bool(re.search(r"\d{3}", got)) and len(got) >= 6
            if looks and got != want:
                out.append({"kind": "point_case", "point": i, "given": tok, "court": case_number})
    return out


def as_json(points: Points) -> dict[str, Any]:
    return {"points": [p.__dict__ for p in points.points], "unused": points.unused}


def from_json(doc: dict[str, Any]) -> Points:
    return Points([Point(int(p["start"]), int(p["end"]), str(p["text"])) for p in doc["points"]], list(doc["unused"]))


__all__ = [
    "Point",
    "Points",
    "PointsUnproven",
    "as_json",
    "differences",
    "from_json",
    "parse",
    "prove",
    "read",
    "source_noun",
    "unused",
]
