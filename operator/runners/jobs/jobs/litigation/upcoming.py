"""`upcoming`: the firm's discovery, depositions and defendant dates beside the
court dates, on the copies the list SHOWS (``shown.json``), as
``courtdates.shown`` puts its merge.

Three keys on each shown matter, built at $0 from what the run already holds
(the calendar read, the files list, the papers' cited values) and the firm's
Discovery Details screen (``discdetails.pull``):

``discovery`` (``discsets.py``)
    ``{details_read, rows: [{direction, kind, set, party, served, due,
    responses_served}]}``: every written discovery set, both directions, by due
    date. ``due`` also carries ``basis: {served, method, rule}``. A set whose
    ``responses_served`` has no date is one whose responses are still due.
``depositions`` (``depos.py``)
    ``{calendar_read, calendar_partly_read, details_read, rows: [{deponent,
    role, date_set, date_taken, transcript_in}]}``, one row per deponent; ``role`` is
    plaintiff, defendant or witness.
``defendant_dates``
    ``[{name, filed, sent_for_service, served, answered}]``, one per defendant
    on the list, from the read's cited values (``filed`` is the complaint's
    filing date).

Every date there is ``{date, tag, source: {name}}``; ``tag`` is one of
``TAGS``. Each passes the gates' own date rules first (``gate``): a refused
one is "Not in file" with ``refused`` (the rule) and ``refused_date``. A
deponent row whose name fits two people carries ``note``. A value with no date (``date`` None)
prints "Not in file", and an
empty ``rows`` list prints "Not in file" for the section. The state keeps
none of this: like the calendar's court dates, it is read fresh for each list.
"""

from __future__ import annotations

import datetime as dt
from typing import Any, Callable

from . import depos, discdetails, discsets, gates, respdue

#: Every source tag a printed date carries.
TAGS = (
    depos.TAG_CALENDAR,
    discdetails.SCREEN,
    respdue.TAG_PAPERS,
    respdue.TAG_COMPUTED,
    respdue.TAG_FILE_NAME,
    depos.TAG_SAVED,
)
DEFENDANT_FIELDS = ("filed", "sent_for_service", "served", "answered")


def _read_value(v: Any) -> dict[str, Any]:
    """A read's value in the printed shape. One naming no paper keeps its date
    with no source (it prints "source not recorded"); a held date is never
    dropped for lack of a source (review of #4367)."""
    v = v if isinstance(v, dict) else {}
    src = v.get("source") if isinstance(v.get("source"), dict) else None
    date = discdetails.to_iso(v.get("date"))
    if not date:
        return dict(depos.NONE)
    out = {"date": date, "tag": respdue.TAG_PAPERS, "source": {"name": str(src.get("name") or "")} if src else None}
    return {**out, "method": v["method"]} if v.get("method") else out


def defendant_dates(m: dict[str, Any]) -> list[dict[str, Any]]:
    filed = _read_value(m.get("complaint_filed"))
    return [
        {
            "name": str(d.get("name") or ""),
            "filed": dict(filed),
            **{f: _read_value(d.get(f)) for f in DEFENDANT_FIELDS[1:]},
        }
        for d in m.get("defendants") or []
        if isinstance(d, dict)
    ]


def gate(v: dict[str, Any], today: dt.date, ahead: bool = False, unsourced: bool = False) -> dict[str, Any]:
    """``v``, or "Not in file" with ``refused`` naming the rule when the gates'
    own date rules (``gates.date_problems``) refuse it: a date with no source,
    not YYYY-MM-DD, or in the future where only a past date can be true (a
    set served, responses served, a deposition taken, a transcript in, a
    defendant's dates). ``ahead``: a date that may be in the future (a due
    date, a deposition's Date Set). ``unsourced``: a held date that may name
    no paper (a defendant's date; it prints "source not recorded")."""
    bad = [
        r
        for r in gates.date_problems("upcoming", v, today.isoformat(), "")
        if not (ahead and r == "future date") and not (unsourced and r == "date without source")
    ]
    if not bad:
        return v
    keep = {k: v[k] for k in ("basis",) if k in v}
    return {**depos.NONE, **keep, "refused": bad[0], "refused_date": v.get("date")}


def _gate_rows(
    rows: list[dict[str, Any]], fields: tuple[str, ...], ahead: tuple[str, ...], today: dt.date, unsourced: bool = False
) -> None:
    for r in rows:
        for f in fields:
            r[f] = gate(r[f], today, f in ahead, unsourced)


def deposed(m: dict[str, Any], events: Any, details: Any, files: Any, today: dt.date) -> dict[str, Any]:
    """The matter's depositions (``depos.py``), every date passed through ``gate``."""
    got = depos.depositions(m, events, details, files, today)
    _gate_rows(got["rows"], depos.FIELDS, ("date_set",), today)
    return got


def add(
    shown: list[dict[str, Any]],
    calendar: dict[str, list[dict[str, Any]]] | None,
    details: dict[str, list[dict[str, Any]]],
    files_of: Callable[[str], list[dict[str, Any]]],
    text_of: respdue.TextOf,
    today: dt.date,
) -> list[dict[str, Any]]:
    """``shown`` with ``discovery``, ``depositions`` and ``defendant_dates`` set
    on each matter, in place, every date passed through ``gate``."""
    for m in shown:
        mid = str(m.get("matter_id"))
        mine, files = details.get(mid), files_of(mid)
        m["discovery"] = discsets.discovery(m, mine, files, text_of)
        _gate_rows(m["discovery"]["rows"], ("served", "due", "responses_served"), ("due",), today)
        events = calendar.get(mid) if calendar is not None else None
        m["depositions"] = deposed(m, events, mine, files, today)
        m["defendant_dates"] = defendant_dates(m)
        _gate_rows(m["defendant_dates"], DEFENDANT_FIELDS, (), today, unsourced=True)
    return shown


def for_run(
    run: Any, ms: list[dict[str, Any]], seat: Any, calendar: dict[str, list[dict[str, Any]]]
) -> list[dict[str, Any]]:
    """The matters as a litigation run shows them (``bookstages``,
    ``discovery12``): the court dates merged, then ``add`` from its own reads:
    the read calendar (``calread.calendar``), and the screens read now."""
    from . import courtdates, inventory

    shown = courtdates.shown(ms, calendar, run.today)

    def files_of(mid: str) -> list[dict[str, Any]]:
        try:
            return inventory.files_of(run.data, mid)
        except FileNotFoundError:  # a matter this run did not list: no file is claimed
            return []

    ids = [str(m["matter_id"]) for m in shown]
    # A court-dates-only list shows no discovery: its screens are not read, so
    # a screen read failing cannot fail it.
    court_only = getattr(run, "_court_only", lambda: False)()
    details = {} if court_only else discdetails.pull(seat, ids, run.data, run.log)
    return add(shown, calendar, details, files_of, run._text_of, run.today)
