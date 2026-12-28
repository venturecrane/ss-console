"""`courtdates`: the court dates on the firm's own calendar, merged into the list.

WHY (2026-10-29). The list's "Next court date" came only from court papers a
model read (``read.py``). A case whose trial and settlement
conference were set by an order never saved to the file showed no court date,
although both dates sat on the matter's Smokeball calendar, entered by
LawToolBox. The deadlines report already reads that calendar with no model
(``deadlines/pull.py``); the status list never did.

What this adds: every calendar entry on each listed matter
(``GET /events?MatterId=``, the only call that proves a matter link; read-only,
$0), sorted into the dates an attorney asks about: trial, pretrial conference,
settlement conference, mediation, case management conference, other hearings,
the discovery cutoff and the expert exchange. What an entry IS, a model reads
from its words, once (``calread.py``); this module does the dates. Each shown
date names its source.

The merge never touches the stored values: ``shown`` returns copies whose
"Next court date" is the earliest upcoming court date from either source, and
the court papers' value stays in the state exactly as read. When the papers
give an upcoming date the calendar does not have, both are shown and the case
is flagged.
"""

from __future__ import annotations

import copy
import datetime as dt
import json
from pathlib import Path
from typing import Any, Callable

from .tools import dump

CALENDAR_NAME = "calendar.json"
LTB = "Smokeball calendar (LawToolBox)"
STAFF = "Smokeball calendar"
PAPERS_LABEL = "court papers"
#: In print order (2026-12-03, the firm's order): trial, the pretrial
#: conference, settlement, case management, mediation, other hearings.
KINDS = (
    ("trial", "Trial"),
    ("pretrial", "Pre-trial"),
    ("msc", "Settlement conference"),
    ("cmc", "Case management conference"),
    ("mediation", "Mediation"),
    ("hearing", "Hearing"),
    ("discovery_cutoff", "Discovery cutoff"),
    ("expert_exchange", "Expert exchange"),
)
LABEL = dict(KINDS)
#: The kinds a court sets and holds: the "Next court date" is the earliest of these.
COURT = ("trial", "pretrial", "msc", "hearing", "cmc")
DISAGREE = "Check: the court papers give a court date the calendar does not have"


def _ltb(e: dict[str, Any]) -> bool:
    return bool(e.get("ltb")) or "LawToolBox" in (e.get("additionalData") or {})


def event(e: dict[str, Any]) -> dict[str, Any]:
    """The event the entry is, as it was read (``calread.py``): ``{}`` for a
    deleted entry, a task or paper about an event, or one taken off."""
    r = e.get("reading")
    return r if r and r["itself"] and not r["off"] and not e.get("isDeleted") else {}


def kind(e: dict[str, Any]) -> str | None:
    """The date kind one read entry is, or None when it is not one."""
    k = event(e).get("is")
    return k if k in LABEL else None


def _moved_to(e: dict[str, Any]) -> str:
    """The other day a read entry says its event goes to, or ""."""
    return e["reading"].get("day") or ""


def day_of(e: dict[str, Any]) -> str | None:
    """The day a read entry's event is on, in ISO form: the one it says it
    moved to, else its own."""
    try:
        return dt.date.fromisoformat(_moved_to(e) or str(e.get("startTime") or "")[:10]).isoformat()
    except ValueError:
        return None


def _time(e: dict[str, Any]) -> str:
    """The entry's time as written (startTime is local to its own zone); ""
    when its event moved to another day, whose time it does not give."""
    s = str(e.get("startTime") or "")
    if _moved_to(e) or e.get("allDay") or len(s) < 16 or s[11:16] == "00:00":
        return ""
    h, mi = int(s[11:13]), s[14:16]
    return f"{(h - 1) % 12 + 1}:{mi} {'AM' if h < 12 else 'PM'}"


#: Kinds whose set event is a timed entry: when the matter's calendar has a
#: timed one, an all-day entry of the same kind is a task or reminder about it,
#: never the event (2026-10-30: a case printed an all-day CMC task on 11-03 as
#: its next court date; the hearing was the timed entry on 11-17). A case
#: holds many hearings and pretrial conferences, so an all-day one of either
#: yields only to a timed one on the same day (2026-12-03: a timed hearing in
#: March hid an all-day motion hearing in February).
TIMED_FIRST = (*COURT, "mediation")
#: The kinds a case holds several of: an all-day one yields only to a timed one
#: on its own day.
SAME_DAY = ("hearing", "pretrial")


def _by_kind(events: list[dict[str, Any]]) -> dict[str, list[tuple[str, dict[str, Any]]]]:
    """Each date kind's entries with their days, without one that says it moved
    and gives no day when a later one of its kind stands. Every hearing stays:
    a later one may be another motion's."""
    out: dict[str, list[tuple[str, dict[str, Any]]]] = {}
    for e in events:
        k = kind(e)
        if k is not None and (day := day_of(e)):
            out.setdefault(k, []).append((day, e))
    last = {k: max(day for day, _e in rows) for k, rows in out.items()}
    return {
        k: [(day, e) for day, e in rows if k == "hearing" or not e["reading"]["moved"] or day == last[k]]
        for k, rows in out.items()
    }


def upcoming(events: list[dict[str, Any]], today: dt.date) -> dict[str, dict[str, Any]]:
    """Per kind, the earliest entry on or after ``today``, a timed entry
    outranking every all-day one of a ``TIMED_FIRST`` kind, and one that sits
    on its day outranking one that only says it moved there:
    ``{kind: {date, time, what, source}}``."""
    cands: dict[str, list[dict[str, Any]]] = {}
    for k, day, e in [
        (k, day, e)
        for k, rows in _by_kind(events).items()
        for day, e in sorted(rows, key=lambda r: bool(_moved_to(r[1])))
    ]:
        if day < today.isoformat():
            continue
        cands.setdefault(k, []).append(
            {
                "date": day,
                "time": _time(e),
                "what": " ".join(str(e.get("subject") or "").split()),
                "source": LTB if _ltb(e) else STAFF,
            }
        )
    out: dict[str, dict[str, Any]] = {}
    for k, rows in cands.items():
        if k in SAME_DAY:
            timed = {r["date"] for r in rows if r["time"]}
            rows = [r for r in rows if r["time"] or r["date"] not in timed]
        elif k in TIMED_FIRST and any(r["time"] for r in rows):
            rows = [r for r in rows if r["time"]]
        out[k] = min(rows, key=lambda r: (r["date"], r["time"] or "99"))
    return out


def _dates_on(events: list[dict[str, Any]]) -> set[str]:
    """The days the calendar holds a court date or mediation on (a rule
    deadline on the same day is not agreement)."""
    return {day for k, rows in _by_kind(events).items() if k in (*COURT, "mediation") for day, _e in rows}


#: What a list says of a case whose calendar, or part of it, was not read.
CAL_UNREAD = "The calendar could not be read for this case; the court papers' date is shown alone."
CAL_PARTLY = "Part of the calendar could not be read for this case; a date on it may be missing here."


def how_read(events: list[dict[str, Any]] | None) -> tuple[bool, bool]:
    """(every entry was read, only some were). No calendar at all is neither."""
    got = ["reading" in e for e in events or []]
    return events is not None and all(got), any(got) and not all(got)


def unread_note(court_dates: dict[str, Any]) -> str:
    """The line a merge (``merge``) owes the reader, "" for a calendar read whole."""
    if court_dates.get("read"):
        return ""
    return CAL_PARTLY if court_dates.get("partly_read") else CAL_UNREAD


def merge(m: dict[str, Any], events: list[dict[str, Any]] | None, today: dt.date) -> dict[str, Any]:
    """One matter's court dates from both sources:
    ``{next, papers, calendar, rows, flag, read, partly_read}``. ``events``
    carry their readings, an unread one none; None means the calendar was not
    read for this matter. An unread entry on the papers' own day may be that
    date, so the calendar is not said to lack it."""
    read, partly = how_read(events)
    papers = m.get("next_court_date") if isinstance(m.get("next_court_date"), dict) else {}
    pd = str((papers or {}).get("date") or "")
    p_up = bool(pd) and pd >= today.isoformat()
    cal = upcoming(events or [], today)
    court = sorted((cal[k] for k in COURT if k in cal), key=lambda r: (r["date"], r["time"] or "99"))
    c_next = court[0] if court else None
    flag = ""
    unread = {str(e.get("startTime") or "")[:10] for e in events or [] if "reading" not in e}
    if p_up and events is not None and pd not in _dates_on(events) | unread:
        flag = DISAGREE
    nxt: dict[str, Any] | None = None
    if c_next and (not p_up or c_next["date"] <= pd):
        both = p_up and pd == c_next["date"]
        what = c_next["what"] if not both else ((papers or {}).get("event") or c_next["what"])
        src = c_next["source"] + (f"; {_papers_src(papers)}" if both else "")
        nxt = {"date": c_next["date"], "event": _when(c_next["time"], what), "source": {"name": src}}
    elif p_up:
        nxt = copy.deepcopy(papers)
    rows = [(LABEL[k], cal[k]) for k, _l in KINDS if k in cal]
    return {
        "next": nxt,
        "papers": papers if p_up else None,
        "calendar": c_next,
        "rows": rows,
        "flag": flag,
        "read": read,
        "partly_read": partly,
    }


def _when(t: str, what: str) -> str:
    return ", ".join(x for x in (t, what) if x)


def _papers_src(papers: dict[str, Any] | None) -> str:
    s = (papers or {}).get("source") or {}
    return ", ".join(x for x in (s.get("name"), s.get("doc_date")) if x) or PAPERS_LABEL


def shown(
    ms: list[dict[str, Any]], calendar: dict[str, list[dict[str, Any]]] | None, today: dt.date
) -> list[dict[str, Any]]:
    """Copies of the final values as the list shows them: "Next court date"
    is the merged one, ``court_dates`` carries the merge, and a disagreement,
    or a calendar not wholly read, becomes a matter flag (the workbooks' case
    notes). ``calendar`` None (not read) changes nothing."""
    if calendar is None:
        return ms
    out = []
    for m in ms:
        c = copy.deepcopy(m)
        got = merge(m, calendar.get(str(m.get("matter_id"))), today)
        c["court_dates"] = got
        c["next_court_date"] = got["next"] or {"date": None, "event": None, "source": None}
        if got["flag"]:
            c["matter_flags"] = [*(c.get("matter_flags") or []), _disagree_text(got)]
        if note := unread_note(got):
            c["matter_flags"] = [*(c.get("matter_flags") or []), note]
        out.append(c)
    return out


def _disagree_text(got: dict[str, Any]) -> str:
    p, c = got["papers"] or {}, got["calendar"]
    cal = f"{c['date']} ({_when(c['time'], c['what'])})" if c else "no upcoming court date"
    if not c and not got["read"]:
        cal = "no upcoming court date in the part that was read"
    return f"{DISAGREE}: court papers {p.get('date')} ({p.get('event') or ''}); calendar {cal}"


# ---- the read ----------------------------------------------------------------------------------
def pull(seat: Any, matter_ids: list[str], data: Path, log: Callable[[str], None]) -> dict[str, list[dict[str, Any]]]:
    """Every calendar entry on each matter, read-only and resumable: a matter
    already in ``data/calendar.json`` is not read again. A matter whose read
    raised is left out (its papers' value stands)."""
    from ..arrivals import getter, paged

    path = data / CALENDAR_NAME
    have: dict[str, Any] = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    try:
        get = getter(seat) if seat is not None else None
    except Exception as exc:  # noqa: BLE001 - an offline replay's seat cannot list: every case shows "not read"
        log(f"[calendar] this seat cannot read the calendar ({type(exc).__name__})")
        get = None
    if get is None:
        return have
    keep = ("startTime", "endTime", "allDay", "subject", "isDeleted")
    for i, mid in enumerate(matter_ids, 1):
        if mid in have:
            continue
        try:
            rows = paged(get, "/events", MatterId=mid)
        except Exception as exc:  # noqa: BLE001 - counted; the list still builds from the papers
            log(f"[calendar] a matter's calendar read raised {type(exc).__name__}")
            continue
        have[mid] = [
            {**{k: e.get(k) for k in keep}, "ltb": "LawToolBox" in (e.get("additionalData") or {})}
            for e in rows
            if isinstance(e, dict)
        ]
        if i % 25 == 0:
            dump(path, have)
            log(f"[calendar] {i}/{len(matter_ids)} matters read")
    dump(path, have)
    return have
