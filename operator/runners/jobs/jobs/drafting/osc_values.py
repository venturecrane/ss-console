"""The court's values in a response to an Order to Show Cause: the OSC hearing
date, its department, the case management conference date, and what the OSC is
about, each read from the court's own papers in the matter's file and checked
there by code (design 2026-12-03, kind 3).

One model call reads the court papers (their text, by page) and returns dated
notices, each citing a document and a page. Code keeps a value only when:

* the cited document is a COURT PAPER: its text names a superior court and
  carries this matter's case number, word for word (``caption_read.verified``).
  An email, a letter or a note is never one, so a date found only in an email
  is refused;
* the date is written on the cited page (``dates_on``), in any of the ways a
  court prints a date; a department is printed there after "Dept." or
  "Department"; the subject is the court's own words, contiguous on that page.

When papers disagree (an OSC continued twice) the newest paper wins: the paper's
own date when it prints one, else the date in its file name. A value no paper
sets is None, and the document carries the attorney marker in its place. No
value is ever taken from the model without its page.

The firm's calendar (``litigation/courtdates``, $0) is compared with the papers'
OSC hearing date only: when it disagrees, the papers' date prints and the reply
states both.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from .caption_read import verified, words

STAGE = "osc-values"
MAX_TOKENS = 4_000
#: What one read sends at most, newest papers first.
BUDGET_CHARS = 200_000
HEARING, CMC = "osc_hearing", "cmc"
DATED = (HEARING, CMC)
COURT = re.compile(r"(?i)\bsuperior\s+court\b|\bcourt\s+of\s+the\s+state\b")
#: A file the pull read as email (or a saved message) is never a court paper.
EMAIL_EXT = (".msg", ".eml")
_HEADERS = re.compile(r"(?im)^\s*(?:from|sent|to|subject)\s*:")
_MONTHS = {
    m: i
    for i, names in enumerate(
        (
            ("january", "jan"),
            ("february", "feb"),
            ("march", "mar"),
            ("april", "apr"),
            ("may",),
            ("june", "jun"),
            ("july", "jul"),
            ("august", "aug"),
            ("september", "sep", "sept"),
            ("october", "oct"),
            ("november", "nov"),
            ("december", "dec"),
        ),
        start=1,
    )
    for m in names
}
_WORDY = re.compile(r"(?i)\b([a-z]{3,9})\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+((?:19|20)\d{2})\b")
_SLASHED = re.compile(r"\b(\d{1,2})[/.-](\d{1,2})[/.-](\d{4}|\d{2})\b")
_DEPT = re.compile(r"(?i)\b(?:dept\.?|department)\s*(?:no\.?\s*)?:?\s*([A-Z0-9][A-Z0-9-]{0,5})\b")
_PAGE = re.compile(r"(?m)^\[p\.(\d+)\][^\n]*$")
SYSTEM = (
    "THE COURT'S DATES FOR A RESPONSE TO AN ORDER TO SHOW CAUSE. You read the court papers in a case file, each "
    "marked '=== DOCUMENT <id>: <name> ===' and each page marked [p.N]. Find every place a court paper SETS or "
    "CONTINUES the hearing on an Order to Show Cause (OSC), and every place one sets or continues a Case "
    "Management Conference (CMC). Copy only what the page prints; never infer, compute or correct a date. Reply "
    "with ONE JSON object and nothing else:\n"
    '{"notices": [{"value": "osc_hearing" | "cmc", "date": "YYYY-MM-DD", "time": str|null, "department": str|null, '
    '"doc": "<id>", "page": int, "paper_date": "YYYY-MM-DD"|null}], '
    '"subject": {"text": str, "doc": "<id>", "page": int} | null}\n'
    "time is the hearing's time exactly as the page prints it (e.g. \"8:30 a.m.\"), or null. department is the department the page names for that hearing, as printed after 'Dept.' or 'Department' "
    '(e.g. "14"). paper_date is the date the paper itself was filed or issued, when the page prints it. subject '
    'is the court\'s own words saying what the OSC is about (e.g. "re: Failure to File Proof of Service"), copied '
    "exactly from one page, or null."
)
RETRY = "Reply with the JSON object only."


class ValuesUnread(RuntimeError):
    """The read did not return its JSON after one retry: our machinery's."""


@dataclass(frozen=True)
class Paper:
    """A court paper of this matter: its pages' text and how new it is."""

    id: str
    name: str
    pages: dict[int, str]
    dated: str

    @property
    def text(self) -> str:
        return "\n".join(self.pages[n] for n in sorted(self.pages))


def pages_of(text: str) -> dict[int, str]:
    marks = list(_PAGE.finditer(text))
    if not marks:
        return {1: text} if text.strip() else {}
    ends = [m.start() for m in marks[1:]] + [len(text)]
    return {int(m.group(1)): text[m.end() : e].strip() for m, e in zip(marks, ends)}


def _year(y: str) -> int:
    n = int(y)
    return n + 2000 if n < 100 else n


def _date(y: int, m: int, d: int) -> dt.date | None:
    try:
        return dt.date(y, m, d)
    except ValueError:
        return None


def dates_on(text: str) -> set[dt.date]:
    """Every whole date ``text`` prints: "December 15, 2025", "Dec. 15, 2025",
    "12/15/2025", "12-15-25"."""
    out: set[dt.date] = set()
    for m in _WORDY.finditer(text or ""):
        month = _MONTHS.get(m.group(1).lower())
        d = _date(int(m.group(3)), month, int(m.group(2))) if month else None
        if d:
            out.add(d)
    for m in _SLASHED.finditer(text or ""):
        d = _date(_year(m.group(3)), int(m.group(1)), int(m.group(2)))
        if d:
            out.add(d)
    return out


def departments_on(text: str) -> set[str]:
    return {m.group(1).upper() for m in _DEPT.finditer(text or "")}


def long_date(d: dt.date) -> str:
    return f"{d:%B} {d.day}, {d.year}"


def _name_date(name: str) -> str:
    from .caption import _dated

    return _dated({"name": name})


def court_papers(rows: list[dict[str, Any]], case_number: str) -> list[Paper]:
    """The wall-passed documents that are this matter's court papers, newest
    first: a court named in the text and the case number, word for word."""
    want = case_number.strip()
    out = []
    for r in rows:
        name, ext = str(r.get("name") or ""), str(r.get("ext") or "").lower()
        if not want or r.get("kind") == "email" or ext in EMAIL_EXT or name.lower().endswith(EMAIL_EXT):
            continue
        text = Path(str(r["text_path"])).read_text(encoding="utf-8", errors="replace")
        head = text[:4000]
        if len(_HEADERS.findall(head)) >= 2 or not COURT.search(text):
            continue
        if not verified(want, words(text)):
            continue
        out.append(Paper(str(r.get("id") or name), name, pages_of(text), _name_date(name)))
    return sorted(out, key=lambda p: (p.dated, p.name), reverse=True)


def prompt_text(papers: list[Paper]) -> str:
    parts, size = [], 0
    for p in papers:
        block = f"=== DOCUMENT {p.id}: {p.name} ===\n" + "\n".join(f"[p.{n}]\n{t}" for n, t in sorted(p.pages.items()))
        if parts and size + len(block) > BUDGET_CHARS:
            break
        parts.append(block[:BUDGET_CHARS])
        size += len(block)
    return "\n\n".join(parts)


def parse(text: str) -> dict[str, Any] | None:
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        obj = json.loads(text[start : end + 1])
    except ValueError:
        return None
    if not isinstance(obj, dict) or not isinstance(obj.get("notices", []), list):
        return None
    return {"notices": [n for n in obj.get("notices") or [] if isinstance(n, dict)], "subject": obj.get("subject")}


def read(doorway: Any, model: str, papers: list[Paper], log: Callable[[str], None]) -> dict[str, Any]:
    """The read's answer, parsed (unchecked). Raises ``ValuesUnread``; a
    ``LimitHold`` passes through."""
    messages: list[dict[str, Any]] = [{"role": "user", "content": prompt_text(papers)}]
    for attempt in range(2):
        res = doorway.call(STAGE, model=model, system=SYSTEM, messages=messages, max_tokens=MAX_TOKENS, effort="")
        got = parse(res.text)
        if got is not None:
            return got
        if attempt == 0:
            log("  osc values: the answer was not the JSON object; asked once more")
            messages = [
                *messages,
                {"role": "assistant", "content": res.text or "{}"},
                {"role": "user", "content": RETRY},
            ]
    raise ValuesUnread("the court papers' read did not return its JSON after one retry")


def _iso(v: Any) -> dt.date | None:
    try:
        return dt.date.fromisoformat(str(v)[:10])
    except ValueError:
        return None


def _clock(text: str) -> str:
    """A time as compared: no spaces, dots or case ("8:30 a.m." is "8:30am")."""
    return re.sub(r"[\s.]", "", text).lower()


def _page(papers: dict[str, Paper], n: dict[str, Any], refused: list[str], what: str) -> tuple[Paper, str] | None:
    paper = papers.get(str(n.get("doc") or ""))
    if paper is None:
        refused.append(f"{what}: cited to a document that is not one of this matter's court papers")
        return None
    try:
        page = paper.pages.get(int(n.get("page") or 0))
    except (TypeError, ValueError):
        page = None
    if page is None:
        refused.append(f"{what}: cited to a page {paper.name} does not have")
        return None
    return paper, page


def _ymd(issued: dt.date | None, dated: str) -> str:
    """A paper's date as digits only ("20270220"), whether code read it printed
    on the paper or from its file name ("2027-02-20" and "20270110" sort alike)."""
    return issued.strftime("%Y%m%d") if issued else re.sub(r"\D", "", dated or "")


def check(answer: dict[str, Any], papers: list[Paper]) -> dict[str, Any]:
    """The values that stand, each with its paper and page, and the refused
    ones named for the notes."""
    by_id = {p.id: p for p in papers}
    rank = {p.id: i for i, p in enumerate(papers)}  # 0 is the newest
    refused: list[str] = []
    kept: dict[str, list[tuple[tuple[str, int, str], dict[str, Any]]]] = {k: [] for k in (*DATED, "department", "time")}
    for n in answer.get("notices") or []:
        what = str(n.get("value") or "")
        if what not in DATED:
            continue
        label = "the OSC hearing date" if what == HEARING else "the case management conference date"
        got, day = _page(by_id, n, refused, label), _iso(n.get("date"))
        if got is None:
            continue
        paper, page = got
        if day is None or day not in dates_on(page):
            refused.append(f"{label}: {n.get('date')} is not written on {paper.name} p. {n.get('page')}")
            continue
        issued = _iso(n.get("paper_date"))
        issued_ok = issued is not None and any(issued in dates_on(t) for t in paper.pages.values())
        key = (_ymd(issued if issued_ok else None, paper.dated), -rank[paper.id], day.isoformat())
        at = {"doc": paper.id, "name": paper.name, "page": int(n["page"])}
        kept[what].append((key, {"date": day.isoformat(), **at}))
        tm = " ".join(str(n.get("time") or "").split())
        if what == HEARING and tm:
            if _clock(tm) and _clock(tm) in _clock(page):
                kept["time"].append((key, {"value": tm, **at}))
            else:
                refused.append(f"the hearing time: {tm} is not printed on {paper.name} p. {n['page']}")
        dept = str(n.get("department") or "").strip().upper()
        if what == HEARING and dept:
            if dept in departments_on(page):
                kept["department"].append((key, {"value": dept, **at}))
            else:
                refused.append(f"the department: {dept} is not printed after Dept. on {paper.name} p. {n['page']}")
    out: dict[str, Any] = {k: (max(v, key=lambda kv: kv[0])[1] if v else None) for k, v in kept.items()}
    # The time and the department stand only from the notice the hearing date
    # stands from; another notice's would describe another hearing (the marker stays).
    chosen = max((kv[0] for kv in kept[HEARING]), default=None)
    for k in ("time", "department"):
        out[k] = next((v for key, v in kept[k] if key == chosen), None)
    out["subject"] = _subject(answer.get("subject"), by_id, refused)
    out["refused"] = refused
    return out


def _subject(s: Any, by_id: dict[str, Paper], refused: list[str]) -> dict[str, Any] | None:
    if not isinstance(s, dict) or not str(s.get("text") or "").strip():
        return None
    got = _page(by_id, s, refused, "what the OSC is about")
    if got is None:
        return None
    paper, page = got
    text = " ".join(str(s["text"]).split())
    if len(text) > 200 or not verified(text, words(page)):
        refused.append(f"what the OSC is about: the words are not on {paper.name} p. {s.get('page')}")
        return None
    return {"text": text, "doc": paper.id, "name": paper.name, "page": int(s["page"])}


_OSC = re.compile(r"\bOSC\b|order\s+to\s+show\s+cause", re.I)


def calendar_dates(events: list[dict[str, Any]], today: dt.date) -> list[dt.date]:
    """The OSC hearings on the firm's calendar on or after ``today``: a court
    hearing entry (``courtdates.kind``) whose subject names an OSC."""
    from ..litigation import courtdates

    out = set()
    for e in events:
        if courtdates.kind(e) != "hearing" or not _OSC.search(str(e.get("subject") or "")):
            continue
        day = _iso(e.get("startTime"))
        if day and day >= today:
            out.add(day)
    return sorted(out)


def calendar_statement(papers_date: str | None, cal: list[dt.date], name: str) -> dict[str, str] | None:
    """The reply's statement when the calendar's OSC hearing is not the papers'
    (``name``: the paper that sets it)."""
    from .osc_points import _paper, source_noun

    day = _iso(papers_date)
    if day is None or not cal or day in cal:
        return None
    return {
        "kind": "calendar",
        "court": long_date(day),
        "paper": _paper(name),
        "source": source_noun(name),
        "calendar": ", ".join(long_date(d) for d in cal),
    }


__all__ = [
    "CMC",
    "HEARING",
    "Paper",
    "ValuesUnread",
    "calendar_dates",
    "calendar_statement",
    "check",
    "court_papers",
    "dates_on",
    "departments_on",
    "long_date",
    "pages_of",
    "read",
]
