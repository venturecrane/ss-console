"""The firm's own sections of a case's Upcoming Dates page (``layout.py``):
the Discovery table, the Depositions table and the Defendants dates, as the
firm's second markup (2026-12-03) lays them out.

They read the values the status list puts on each shown matter
(``upcoming.py``: ``discovery``, ``depositions``, ``defendant_dates``), each date
``{date, tag, source}``. A case that holds none of them (a list built before
those values existed, or a replay) falls back to the 12-section discovery read
the task holds (``discovery12``).

No source column prints here, so a date the task holds carries its paper inline,
"2026-02-01 (Notice.pdf)" (``printpage.inline``; under ``sourced_dates`` one
naming no paper says "source not recorded"), and a date it does not hold prints
"Not in file". A computed due date always shows the date it was computed from,
and one footnote under the table says how Due is set. Nothing prints that the
task does not hold.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

from . import book, courtdates, respdue
from .discdetails import SCREEN as FIRM_ENTRY  # the tag of a due date the firm entered itself
from .discsets import PROPOUNDED, RECEIVED
from .layout import NOT_IN_FILE

DISC_TITLE = "Discovery"
DISC_HDR = ["Direction", "Set", "Party", "Date served", "Due", "Served"]
DEPO_TITLE = "Depositions"
DEPO_HDR = ["Name", "Date Set", "Date Taken", "Transcript in"]
#: How a set's direction prints: served on the firm's client, or by it.
DIRECTION = {RECEIVED: "Received", PROPOUNDED: "Propounded"}
DUE_NOTE = (
    "Due is the firm's Discovery Details entry where there is one; otherwise it is worked out from the date served"
)
#: A case the status list printed without a discovery read (no ``discovery``, no ``discovery12``).
DISC_UNREAD = "Not read: this list does not read the discovery papers."
D12_NOT_READ = "No discovery paper was found by name in the file; not read."
#: A case the reading service declined twice (discovery12/run.py, DECLINED_REASON).
D12_DECLINED = "Not read: the reading service declined this file; check it by hand"
_ROLE_ORDER = {"plaintiff": 0, "defendant": 1, "defendants": 1}


#: The dated values each row holds (the read-back looks for every one, ``printpage.held_dates``).
DEF_KEYS = ("filed", "sent_for_service", "served", "answered")
DISC_KEYS = ("served", "due", "responses_served")
DEPO_KEYS = ("date_set", "date_taken", "transcript_in")


def held(v: Any, sourced: bool = False, none: str = NOT_IN_FILE) -> str:
    """A held date with its paper inline; ``none`` when none is held."""
    from .printpage import inline  # printpage imports this module

    return inline(v, sourced) or none


def _d12(m: dict[str, Any]) -> dict[str, Any] | None:
    d = m.get("discovery12")
    return d if isinstance(d, dict) else None


def disc_unread(m: dict[str, Any]) -> str:
    """Why the case's discovery was not read ("" when it was): the sections
    say so instead of "Not in file"."""
    if isinstance(m.get("discovery"), dict):
        return ""
    d = _d12(m)
    if d is None:
        return DISC_UNREAD
    if d.get("declined"):
        return D12_DECLINED
    return "" if d.get("read") else D12_NOT_READ


# ---- Discovery ------------------------------------------------------------------------------------
def _set_name(r: dict[str, Any]) -> str:
    name, kind = str(r.get("set") or ""), str(r.get("kind") or "")
    if kind and kind.split()[0].lower() not in name.lower():
        return " ".join(x for x in (kind, name) if x)
    return name or kind


def _due(v: Any, sourced: bool, ours: bool = True) -> tuple[str, str]:
    """(the Due cell, the rule a computed date was worked out by, "" for the firm's own entry)."""
    v = v if isinstance(v, dict) else {}
    if not v.get("date"):
        return NOT_IN_FILE, ""
    basis = v.get("basis") or {}
    on = basis.get("served")
    if v.get("tag") == FIRM_ENTRY or not on or _worked_out(on, basis.get("method"), ours) != v["date"]:
        return held(v, sourced), ""  # not the date served's own proposal: its paper (Discovery Details) says so
    other = respdue.other_reading(dt.date.fromisoformat(str(on)), basis.get("method"), ours)
    or_else = f"or {other} if the 2 court days for electronic service {'still' if ours else 'no longer'} count"
    said = "; ".join(x for x in (f"from served {on}", or_else if other else "", book._src(v)) if x)
    return f"{v['date']} ({said})", str(basis.get("rule") or "")


def _worked_out(on: str, method: Any, ours: bool) -> str:
    """The due date the served date works out to (``respdue.due_from_service``)."""
    try:
        due = respdue.due_from_service(dt.date.fromisoformat(str(on)), method, ours=ours)[0]
    except ValueError:
        return ""
    return due.isoformat() if due else ""


def disc_rows(m: dict[str, Any], sourced: bool = False) -> tuple[list[list[str]], list[str]]:
    """The Discovery table's rows (``DISC_HDR``) and each computed due date's rule, once each."""
    got = m.get("discovery")
    if not isinstance(got, dict):
        return _d12_disc_rows(m, sourced), []
    rows, rules = [], []
    for r in got.get("rows") or []:
        due, rule = _due(r.get("due"), sourced, r.get("direction") != PROPOUNDED)
        if rule and rule not in rules:
            rules.append(rule)
        direction = DIRECTION.get(str(r.get("direction") or ""), "")
        rows.append([direction, _set_name(r), str(r.get("party") or ""), held(r.get("served"), sourced), due,
                     held(r.get("responses_served"), sourced)])  # fmt: skip
    return rows, rules


def _answered(e: dict[str, Any]) -> Any:
    """The date responses (or a deposition) went forward: the read's response, where it found one."""
    r = e.get("response") or {}
    return r if str(r.get("value") or "").lower() == "yes" else None


def _d12_entries(m: dict[str, Any], depositions: bool) -> list[dict[str, Any]]:
    d = _d12(m) or {}
    secs: dict[str, Any] = (d.get("sections") or {}) if not disc_unread(m) else {}
    out = [e for k, es in secs.items() if (k == "depositions") == depositions for e in es or []]
    if not depositions:
        out += list(d.get("status_rows") or [])
    return [e for e in out if isinstance(e, dict)]


def _d12_disc_rows(m: dict[str, Any], sourced: bool) -> list[list[str]]:
    """The 12-section read's written sets, for a case holding no ``discovery``: the dates as the read found them."""
    return [
        [str(e.get("direction") or ""), str(e.get("item") or ""), str(e.get("party") or ""),
         held(e.get("served"), sourced), held(e.get("due"), sourced), held(_answered(e), sourced)]
        for e in _d12_entries(m, depositions=False)
    ]  # fmt: skip


def discovery_html(m: dict[str, Any], esc: Any, table: Any, sourced: bool = False) -> str:
    rows, rules = disc_rows(m, sourced)
    why = disc_unread(m)
    parts = [f"<h2>{esc(DISC_TITLE)}</h2>"]
    if why:
        return "".join([*parts, f"<p>{esc(why)}</p>"])
    if not rows:
        return "".join([*parts, f"<p>{esc(NOT_IN_FILE)}</p>"])
    note = DUE_NOTE + (": " + "; ".join(rules) if rules else "") + "."
    return "".join([*parts, table(DISC_HDR, rows), f"<p class='note'>{esc(note)}</p>"])


# ---- Depositions ----------------------------------------------------------------------------------
#: A case whose calendar was not read, or not all of it: the section's line, and
#: the cell of a date the calendar might hold. Neither says "Not in file".
DEPO_UNREAD = "The calendar could not be read for this case; a deposition on it may be missing here."
CELL_UNREAD, CELL_PARTLY = "Calendar not read", "Calendar partly read"


def _calendar_said(m: dict[str, Any]) -> tuple[str, str]:
    """(the section's line, an undated calendar cell), as the case's calendar was read."""
    got = m.get("depositions")
    if not isinstance(got, dict) or got.get("calendar_read", True):
        return "", NOT_IN_FILE
    return (courtdates.CAL_PARTLY, CELL_PARTLY) if got.get("calendar_partly_read") else (DEPO_UNREAD, CELL_UNREAD)


def depo_rows(m: dict[str, Any], sourced: bool = False) -> list[list[str]]:
    """One row per deponent, by name (``DEPO_HDR``): plaintiffs, then defendants, then witnesses."""
    got = m.get("depositions")
    if isinstance(got, dict):
        none = _calendar_said(m)[1]
        return [
            [str(r.get("deponent") or r.get("role") or ""), held(r.get("date_set"), sourced, none),
             held(r.get("date_taken"), sourced, none), held(r.get("transcript_in"), sourced)]
            for r in got.get("rows") or []
        ]  # fmt: skip
    es = _d12_entries(m, depositions=True)
    es.sort(key=lambda e: _ROLE_ORDER.get(_depo_side(e), 2))
    return [[str(e.get("item") or ""), held(e.get("due"), sourced), held(_answered(e), sourced), book.NOT_READ_YET]
            for e in es]  # fmt: skip


def _depo_side(e: dict[str, Any]) -> str:
    words = f"{e.get('item') or ''} {e.get('notes') or ''}".lower()
    return "plaintiff" if "plaintiff" in words else ("defendant" if "defendant" in words else "witness")


def depositions_html(m: dict[str, Any], esc: Any, table: Any, sourced: bool = False) -> str:
    parts = [f"<h2>{esc(DEPO_TITLE)}</h2>"]
    why = "" if isinstance(m.get("depositions"), dict) else disc_unread(m)
    if why:
        return "".join([*parts, f"<p>{esc(why)}</p>"])
    rows, unread = depo_rows(m, sourced), _calendar_said(m)[0]
    if rows:
        parts.append(table(DEPO_HDR, rows))
    if unread or not rows:
        parts.append(f"<p>{esc(unread or NOT_IN_FILE)}</p>")
    return "".join(parts)


# ---- Defendants -----------------------------------------------------------------------------------
def defendant_values(m: dict[str, Any], d: dict[str, Any]) -> dict[str, Any]:
    """The defendant's dates as the status list holds them (``upcoming.defendant_dates``),
    matched by its place on the matter; the read's own values where the matter holds none."""
    mine = [x for x in m.get("defendants") or [] if isinstance(x, dict)]
    held = m.get("defendant_dates")
    i = next((n for n, x in enumerate(mine) if x is d), None)
    if isinstance(held, list) and i is not None and i < len(held) and isinstance(held[i], dict):
        return held[i]
    return {"filed": m.get("complaint_filed"), "sent_for_service": d.get("sent_for_service"),
            "served": d.get("served"), "answered": d.get("answered")}  # fmt: skip
