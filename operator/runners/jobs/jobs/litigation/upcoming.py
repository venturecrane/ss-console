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
    ``{calendar_read, details_read, rows: [{deponent, role, date_set,
    date_taken, transcript_in}]}``, one row per deponent; ``role`` is
    plaintiff, defendant or witness.
``defendant_dates``
    ``[{name, filed, sent_for_service, served, answered}]``, one per defendant
    on the list, from the read's cited values (``filed`` is the complaint's
    filing date).

Every date there is ``{date, tag, source: {name}}``; ``tag`` is one of
``TAGS``. A value with no date (``date`` None) prints "Not in file", and an
empty ``rows`` list prints "Not in file" for the section. The state keeps
none of this: like the calendar's court dates, it is read fresh for each list.
"""

from __future__ import annotations

import datetime as dt
from typing import Any, Callable

from . import depos, discdetails, discsets, respdue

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


def add(
    shown: list[dict[str, Any]],
    calendar: dict[str, list[dict[str, Any]]] | None,
    details: dict[str, list[dict[str, Any]]],
    files_of: Callable[[str], list[dict[str, Any]]],
    text_of: respdue.TextOf,
    today: dt.date,
) -> list[dict[str, Any]]:
    """``shown`` with ``discovery``, ``depositions`` and ``defendant_dates`` set on each matter, in place."""
    for m in shown:
        mid = str(m.get("matter_id"))
        mine, files = details.get(mid), files_of(mid)
        m["discovery"] = discsets.discovery(m, mine, files, text_of)
        events = calendar.get(mid) if calendar is not None else None
        m["depositions"] = depos.depositions(m, events, mine, files, today)
        m["defendant_dates"] = defendant_dates(m)
    return shown


def for_run(run: Any, shown: list[dict[str, Any]], seat: Any) -> list[dict[str, Any]]:
    """``add`` from a litigation run's own reads (``bookstages``, ``discovery12``):
    the calendar ``courtdates.pull`` already saved, and the screens read now."""
    from . import courtdates, inventory

    def files_of(mid: str) -> list[dict[str, Any]]:
        try:
            return inventory.files_of(run.data, mid)
        except FileNotFoundError:  # a matter this run did not list: no file is claimed
            return []

    ids = [str(m["matter_id"]) for m in shown]
    cal = courtdates.pull(seat, ids, run.data, run.log)  # already on disk: nothing is read again
    # A court-dates-only list shows no discovery: its screens are not read, so
    # a screen read failing cannot fail it.
    court_only = getattr(run, "_court_only", lambda: False)()
    details = {} if court_only else discdetails.pull(seat, ids, run.data, run.log)
    return add(shown, cal, details, files_of, run._text_of, run.today)
