"""One case's pages of the court-dates PDF (``printout.py``), as the firm's
recipe lays them out (``layout.py``): the heading and facts, then each section
the recipe names, in its order.

Split out of ``printout.py`` 2026-12-03, when the recipe took it near the
module ceiling. ``printout.py`` keeps the book (cover, layout engine, footer)
and the read-back; this module builds every section's HTML and the rows the
read-back reads.
"""

from __future__ import annotations

import html
import re
from typing import Any

from . import book, courtdates, percase, vocab
from .layout import DEFAULT, FILED, NOT_IN_FILE, Layout

COURT_HDR = ["Date", "Time", "What", "Source"]
DISC_HDR = ["Direction", "Set", "Party", "Date served", "Source", "Responses served", "Responses date",
            "Responses (source)"]  # fmt: skip
NO_DATES = "No upcoming court date in the court papers or on the calendar."
CAL_UNREAD = "The calendar could not be read for this case; the court papers' date is shown alone."
#: The 12-section discovery breakdown on a case's pages (``discovery12/``).
D12_HDR = ["Item", "Direction", "Party", "Served", "Due", "Response", "Extension", "Notes"]
D12_NOT_READ = "No discovery paper was found by name in the file; not read."
#: A case the reading service declined twice (discovery12/run.py, DECLINED_REASON).
D12_DECLINED = "Not read: the reading service declined this file; check it by hand"
#: The firm's sections (``layout.py``), read from the 12-section discovery the
#: job holds (``discovery12``): Disc Responses Due from every set's due date
#: (the sections and the status-list block), Depositions from its depositions
#: section. A case with no discovery read says so plainly; "Not in file" is
#: only ever a read that found nothing.
DISC_DUE_TITLE = "Disc Responses Due"
DEPO_TITLE = "Depositions"
DISC_DUE_HDR = ["Set", "Party", "Due"]
DEPO_HDR = ["", "Date Set", "Date Taken", "Transcript In"]
DEPO_ROWS = (("plaintiff", "Plaintiff"), ("defendants", "Defendants"))
#: A case the status list printed without a discovery read.
DISC_UNREAD = "Not read: this list does not read the discovery papers."
#: A held date whose paper is not named, under ``sourced_dates``: it still
#: prints, as "<date> (source not recorded)". A held date is never hidden.
SOURCE_NOT_RECORDED = "source not recorded"
_ISO = re.compile(r"\d{4}-\d{2}-\d{2}")
NEXT_LABEL = "Next court date"
PAPERS_SAY = "Court papers say"
#: A calendar row's label back to its kind (``courtdates.KINDS``).
_KIND_OF = {label: k for k, label in courtdates.KINDS}
_TIME = re.compile(r"^\s*(\d{1,2}):(\d{2})\s*([AP]M)?\s*$", re.I)

#: A run of this many characters with no space is broken with zero-width
#: spaces: the layout cannot fit a token wider than its column and would add
#: pages forever (2026-10-29, a 39-character file name in a discovery cell).
#: ``printout.text_of`` strips them again, so the review and the leak scan read
#: the text exactly as written.
_LONG = re.compile(r"\S{%d,}" % 16)
ZWSP = "​"


def case_name(m: dict[str, Any]) -> str:
    return str(m.get("case_name") or m.get("title") or "")


def _breakable(t: str) -> str:
    return _LONG.sub(lambda m: ZWSP.join(m.group(0)[i : i + 12] for i in range(0, len(m.group(0)), 12)), t)


def esc(v: Any) -> str:
    return html.escape(_breakable(str(book.clean(v) if v is not None else "")))


def table(header: list[str], rows: list[list[Any]]) -> str:
    head = "".join(f"<th>{esc(h)}</th>" for h in header)
    body = "".join("<tr>" + "".join(f"<td>{esc(c)}</td>" for c in r) + "</tr>" for r in rows)
    return f"<table><tr>{head}</tr>{body}</table>"


def sourced(v: Any) -> str:
    """One of the firm's dates with the paper it was read from, "2026-03-05
    (Answer.pdf)"; "2026-03-05 (source not recorded)" for a date naming no
    paper; "Not in file" for no date."""
    v = v if isinstance(v, dict) else {}
    if not v.get("date"):
        return NOT_IN_FILE
    return f"{v['date']} ({book._src(v) or SOURCE_NOT_RECORDED})"


def inline(v: Any, sourced: bool) -> str:
    """A date whose source has no column of its own: the date, then in
    brackets its method (if any) and its source, "2026-02-01 (personal; POS.pdf)";
    under ``sourced_dates`` one naming no paper says "source not recorded"."""
    v = v if isinstance(v, dict) else {}
    if not v.get("date"):
        return ""
    src = book._src(v) or (SOURCE_NOT_RECORDED if sourced else "")
    said = "; ".join(str(x) for x in (v.get("method") or v.get("event"), src) if x)
    return f"{v['date']} ({said})" if said else str(v["date"])


def held_dates(m: dict[str, Any], lay: Layout) -> list[tuple[str, str]]:
    """Every date the case holds, with its source ("" for none): the read-back
    looks for each on the case's pages, whatever the recipe prints. The one
    choice a recipe makes here is which calendar kinds the court dates show
    (``kinds``); the next court date and the papers' date are always held."""
    vs: list[Any] = [m.get("next_court_date"), m.get("complaint_filed")]
    cd = m.get("court_dates") or {}
    if cd.get("flag"):
        vs.append(cd.get("papers"))
    rows = [r for label, r in cd.get("rows") or [] if lay.kind_kept(_KIND_OF.get(label))]
    vs += [{"date": r.get("date"), "source": {"name": r.get("source")} if r.get("source") else None} for r in rows]
    for d in m.get("defendants") or []:
        if isinstance(d, dict):
            vs += [d.get("sent_for_service"), d.get("served"), d.get("answered")]
    if not isinstance(m.get("discovery12"), dict):  # a 12-section read supersedes the list's rows (``d12_held``)
        vs += list(m.get("discovery_propounded") or [])
        for r in m.get("discovery_served_on_client") or []:
            vs += [r, r.get("responses_served")]
    out = [(str(v["date"]), book._src(v)) for v in vs if isinstance(v, dict) and v.get("date")]
    return out + d12_held(m)


def dates_in(cells: list[Any]) -> list[str]:
    """Every ISO date the cells print (the read-back reads them)."""
    return [d for c in cells for d in _ISO.findall(str(c or ""))]


# ---- court dates ------------------------------------------------------------------------------
def _next(m: dict[str, Any], cal: dict[str, Any]) -> list[Any] | None:
    nxt = m.get("next_court_date") or {}
    if not nxt.get("date"):
        return None
    same = cal.get("date") == nxt["date"]
    t = (cal.get("time") or "") if same else ""
    what = str(nxt.get("event") or "")
    if t and what.startswith(f"{t}, "):
        what = what[len(t) + 2 :]
    return [NEXT_LABEL, nxt["date"], t, what, book._src(nxt) or ""]


def _minutes(t: Any) -> int:
    """'8:30 AM' as minutes past midnight; an all-day row (no time) sorts last."""
    got = _TIME.match(str(t or ""))
    if not got:
        return 24 * 60
    h, half = int(got.group(1)), (got.group(3) or "").upper()
    if half:
        h = h % 12 + (12 if half == "PM" else 0)
    return h * 60 + int(got.group(2))


def _kind_rows(cd: dict[str, Any], lay: Layout) -> list[list[Any]]:
    rows = [(label, r) for label, r in cd.get("rows") or [] if lay.kind_kept(_KIND_OF.get(label))]
    if lay.order == "date":
        rows.sort(key=lambda lr: (str(lr[1].get("date") or ""), _minutes(lr[1].get("time"))))
    else:  # the recipe's own order of kinds; the calendar's order without one
        rows.sort(key=lambda lr: lay.kind_rank(_KIND_OF.get(lr[0])))
    return [[label, r["date"], r["time"], r["what"], r["source"]] for label, r in rows]


def court_rows(m: dict[str, Any], lay: Layout = DEFAULT) -> list[list[Any]]:
    """The case's court-date rows, ``[label, date, time, what, source]``: the
    next court date first, then (where the papers and the calendar disagree)
    the papers' date, then each kind the calendar holds that the recipe keeps.
    With ``next_row`` off the next date has no row of its own when another row
    is the same event (``event_of``). With ``sourced_dates`` a row naming no
    source says "source not recorded" in its Source column."""
    cd = m.get("court_dates") or {}
    nxt = _next(m, cd.get("calendar") or {})
    rest: list[list[Any]] = []
    papers = cd.get("papers")
    if cd.get("flag") and papers:
        rest.append([PAPERS_SAY, papers.get("date"), "", papers.get("event") or "", book._src(papers)])
    rest += _kind_rows(cd, lay)
    keep = nxt and (lay.next_row or event_of(nxt) not in {event_of(r) for r in rest})
    out = [nxt, *rest] if nxt and keep else rest
    if lay.sourced_dates:
        out = [[*r[:4], r[4] or SOURCE_NOT_RECORDED] for r in out]
    return out


def event_of(r: list[Any]) -> tuple[str, str, str]:
    """A row's event: its date, time and subject. One event is one row; two
    events on one day (a trial and an all-day mediation) are two."""
    return str(r[1] or ""), str(r[2] or ""), " ".join(str(r[3] or "").split()).casefold()


def _dates_html(m: dict[str, Any], lay: Layout) -> str:
    cd = m.get("court_dates") or {}
    parts = [f"<h2>{esc(lay.title)}</h2>"]
    rows = court_rows(m, lay)
    if not rows:
        parts.append(f"<p>{esc(NO_DATES)}</p>")
    elif lay.label_column:
        parts.append(table(["", *COURT_HDR], rows))
    else:
        parts.append(table(COURT_HDR, [r[1:] for r in rows]))
    if cd.get("flag"):
        parts.append(f"<p class='flag'>{esc(cd['flag'])}</p>")
    if cd and not cd.get("read"):
        parts.append(f"<p>{esc(CAL_UNREAD)}</p>")
    return "".join(parts)


# ---- defendants, discovery, notes ---------------------------------------------------------------
#: A defendant's date columns: the value each is read from, and its source
#: column (``FILED``, the answer's filed date, has none).
SENT = "Sent out for service"
_DEF_DATES = {SENT: "sent_for_service", "Served": "served", "Answered": "answered", FILED: "answered"}
_DEF_SRC = {SENT: f"{SENT} (source)", "Served": "Served (source)", "Answered": "Answered (source)"}


def _def_cell(col: str, cols: list[str], cells: list[Any], d: dict[str, Any], lay: Layout) -> Any:
    """A date whose source column is left out carries its source inline; a
    source column under ``sourced_dates`` says when no paper is named."""
    v = d.get(_DEF_DATES.get(col, ""))
    if col in _DEF_DATES and _DEF_SRC.get(col) not in cols and isinstance(v, dict) and v.get("date"):
        return inline(v, lay.sourced_dates)
    if col == FILED:
        return NOT_IN_FILE
    cell = cells[percase.DEF_COLS.index(col)]
    dated = next((k for k, s in _DEF_SRC.items() if s == col), None)
    if dated and lay.sourced_dates and not cell and (d.get(_DEF_DATES[dated]) or {}).get("date"):
        return SOURCE_NOT_RECORDED
    return cell


def _def_rows(drows: list[tuple[list[Any], dict[str, Any]]], lay: Layout) -> tuple[list[str], list[list[Any]]]:
    cols = list(lay.columns or percase.DEF_COLS)
    return cols, [[_def_cell(c, cols, cells, d, lay) for c in cols] for cells, d in drows]


def _defendants_html(drows: list[tuple[list[Any], dict[str, Any]]], lay: Layout) -> str:
    """``drows``: each defendant's cells (``percase.DEF_COLS``) and its values."""
    if not drows:
        return f"<h2>Defendants</h2><p>{esc(percase.NO_DEFENDANTS)}</p>"
    if lay.columns is None and not lay.sourced_dates:
        return "<h2>Defendants</h2>" + table(percase.DEF_COLS, [c for c, _d in drows])
    return "<h2>Defendants</h2>" + table(*_def_rows(drows, lay))


def _d12(m: dict[str, Any]) -> dict[str, Any] | None:
    d = m.get("discovery12")
    return d if isinstance(d, dict) else None


def disc_unread(m: dict[str, Any]) -> str:
    """Why the case's discovery was not read ("" when it was): the firm's
    sections say so instead of "Not in file"."""
    d = _d12(m)
    if d is None:
        return DISC_UNREAD
    if d.get("declined"):
        return D12_DECLINED
    return "" if d.get("read") else D12_NOT_READ


def disc_due_rows(m: dict[str, Any]) -> list[list[Any]]:
    """Each discovery set with a response due date, ``[set, party, due]``: the
    12-section read's sets (a deposition is not a response) and the sets the
    status list holds that no section took (``status_rows``)."""
    d = _d12(m) or {}
    secs: dict[str, Any] = (d.get("sections") or {}) if not disc_unread(m) else {}
    entries = [e for k, es in secs.items() if k != "depositions" for e in es or []]
    entries += list(d.get("status_rows") or [])
    return [[e.get("item"), e.get("party"), sourced(e.get("due"))] for e in entries if (e.get("due") or {}).get("date")]


def _disc_due_html(m: dict[str, Any]) -> str:
    rows, why = disc_due_rows(m), disc_unread(m)
    parts = [f"<h2>{esc(DISC_DUE_TITLE)}</h2>"]
    if why:
        parts.append(f"<p>{esc(why)}</p>")
    if rows or not why:
        parts.append(table(DISC_DUE_HDR, rows) if rows else f"<p>{esc(NOT_IN_FILE)}</p>")
    return "".join(parts)


def _depo_side(e: dict[str, Any]) -> str:
    """Whose deposition an entry is: as its own words name the deponent, else
    by direction (a notice served on the firm's client deposes the plaintiff)."""
    words = f"{e.get('item') or ''} {e.get('notes') or ''}".lower()
    if "plaintiff" in words:
        return "plaintiff"
    if "defendant" in words:
        return "defendants"
    return "plaintiff" if "client" in str(e.get("direction") or "").lower() else "defendants"


def _taken(e: dict[str, Any]) -> Any:
    """The date a deposition went forward: its response, where the read found one."""
    r = e.get("response") or {}
    return r if str(r.get("value") or "").lower() == "yes" else None


def _joined(vs: list[Any]) -> str:
    got = [sourced(v) for v in vs if isinstance(v, dict) and v.get("date")]
    return "; ".join(got) if got else NOT_IN_FILE


def depo_rows(m: dict[str, Any]) -> list[list[Any]]:
    """The Depositions table from the read's depositions section, a row each
    for the plaintiff and the defendants: Date Set (the date the notice sets,
    its due date), Date Taken (the response the read found) and Transcript In
    (no read gathers it yet: "Not read yet")."""
    es = ((_d12(m) or {}).get("sections") or {}).get("depositions") or []
    out = []
    for key, label in DEPO_ROWS:
        mine = [e for e in es if isinstance(e, dict) and _depo_side(e) == key]
        out.append(
            [label, _joined([e.get("due") for e in mine]), _joined([_taken(e) for e in mine]), book.NOT_READ_YET]
        )
    return out


def _depo_html(m: dict[str, Any]) -> str:
    why = disc_unread(m)
    return f"<h2>{esc(DEPO_TITLE)}</h2>" + (f"<p>{esc(why)}</p>" if why else table(DEPO_HDR, depo_rows(m)))


def section_dates(m: dict[str, Any], lay: Layout) -> list[str]:
    """Every date the firm's own sections print for the case (the check reads them back)."""
    cells = [r[2] for r in disc_due_rows(m)] if lay.shows("disc_responses_due") else []
    if lay.shows("depositions") and not disc_unread(m):
        cells += [c for r in depo_rows(m) for c in r[1:]]
    return dates_in(cells)


def headings(m: dict[str, Any], lay: Layout) -> list[str]:
    """The case's section headings in print order (the check finds each on its pages)."""
    names = {
        "dates": lay.title,
        "defendants": "Defendants",
        "discovery": "Discovery (12 sections)" if _d12(m) is not None else "Discovery",
        "case_notes": "Case notes" if book.case_notes_text(m) else "",
        "disc_responses_due": DISC_DUE_TITLE,
        "depositions": DEPO_TITLE,
    }
    return [h for h in (names[s] for s in lay.sections_for(m)) if h]


def _discovery_html(m: dict[str, Any], disc: list[list[Any]], discovery_note: str, lay: Layout) -> str:
    if isinstance(m.get("discovery12"), dict):
        return discovery12_html(m["discovery12"], lay.sourced_dates)
    if lay.sourced_dates:  # a date's own Source column says when no paper is named
        disc = [[*r[:4], r[4] or (SOURCE_NOT_RECORDED if r[3] else ""), *r[5:7],
                 r[7] or (SOURCE_NOT_RECORDED if r[6] else "")] for r in disc]  # fmt: skip
    parts = ["<h2>Discovery</h2>"]
    if discovery_note:
        parts.append(f"<p>{esc(discovery_note)}</p>")
    parts.append(table(DISC_HDR, disc) if disc else "<p>None listed.</p>")
    return "".join(parts)


def _notes_html(m: dict[str, Any]) -> str:
    notes = book.case_notes_text(m)
    return f"<h2>Case notes</h2><p>{esc(notes)}</p>" if notes else ""


def _facts(m: dict[str, Any], lay: Layout) -> list[tuple[str, Any]]:
    filed, why = percase.complaint(m)
    v = m.get("complaint_filed")
    if lay.sourced_dates and isinstance(v, dict) and v.get("date"):
        filed = inline(v, True)
    fs: list[tuple[str, Any]] = [
        ("Matter #", m.get("number")),
        ("Responsible (Smokeball)", m.get("responsible") or ""),
        ("Court / case no.", " ".join(x for x in (m.get("court"), m.get("case_number")) if x)),
        ("Complaint filed", filed + (f" ({why})" if why else "")),
        ("Case status", book._status(m)),
    ]
    if book._status(m) == vocab.NOT_FILED:
        fs.append(("Not filed: where it stands", book.not_filed_text(m)))
    return fs


def settled_before_suit(m: dict[str, Any]) -> bool:
    """A recorded settlement: every defendant on the case carries the
    Settled status or a dated settlement. Words in notes never count."""
    ds = [d for d in m.get("defendants") or [] if isinstance(d, dict)]
    return bool(ds) and all(d.get("status") == vocab.D_SETTLED or (d.get("settled") or {}).get("date") for d in ds)


def suit_line(m: dict[str, Any], lay: Layout) -> str:
    """A Not filed case with no complaint, under a recipe naming ``no_suit``:
    that line where the case records a settlement (``settled_before_suit``),
    else the neutral "No complaint filed"."""
    if not lay.no_suit or book._status(m) != vocab.NOT_FILED or book._date(m.get("complaint_filed")):
        return ""
    return lay.no_suit if settled_before_suit(m) else percase.NO_COMPLAINT


def case_html(
    m: dict[str, Any],
    drows: list[tuple[list[Any], dict[str, Any]]],
    disc: list[list[Any]],
    discovery_note: str,
    lay: Layout = DEFAULT,
) -> str:
    parts = [f"<h1>{esc(m.get('number'))} {esc(case_name(m))}</h1>"]
    parts.append("".join(f"<p><b>{esc(k)}:</b> {esc(v)}</p>" for k, v in _facts(m, lay)))
    if line := suit_line(m, lay):
        parts.append(f"<p class='flag'>{esc(line)}</p>")
    build = {
        "dates": lambda: _dates_html(m, lay),
        "defendants": lambda: _defendants_html(drows, lay),
        "discovery": lambda: _discovery_html(m, disc, discovery_note, lay),
        "case_notes": lambda: _notes_html(m),
        "disc_responses_due": lambda: _disc_due_html(m),
        "depositions": lambda: _depo_html(m),
    }
    parts += [build[s]() for s in lay.sections_for(m)]
    return "<body>" + "".join(parts) + "</body>"


# ---- the 12-section discovery ----------------------------------------------------------------------
def _dated(v: Any, extra: str = "", sourced_only: bool = False) -> str:
    """A date with the paper it was read from: '2026-03-05 (paper.pdf, 2026-03-05)';
    with ``sourced_only`` one naming no paper says "(source not recorded)"."""
    v = v if isinstance(v, dict) else {}
    src = book._src(v)
    if sourced_only and v.get("date") and not src and not v.get("unconfirmed"):
        return " ".join(x for x in (str(v["date"]), f"({SOURCE_NOT_RECORDED})", extra) if x)
    if v.get("unconfirmed"):  # the gates could not find it in its paper (discovery12/sections.py)
        from .discovery12.sections import UNCONFIRMED

        return " ".join(x for x in (UNCONFIRMED, f"({src})" if src else "", extra) if x)
    d = str(v.get("date") or "")
    if not d:
        return extra
    return " ".join(x for x in (d, f"({src})" if src else "", extra) if x)


def d12_rows(entries: list[dict[str, Any]], sourced_only: bool = False) -> list[list[Any]]:
    rows = []
    for e in entries:
        resp = e.get("response") or {}
        ext = e.get("extension") or {}
        rows.append(
            [
                e.get("item"),
                e.get("direction"),
                e.get("party"),
                _dated(e.get("served"), sourced_only=sourced_only),
                _dated(e.get("due"), sourced_only=sourced_only),
                " ".join(x for x in (str(resp.get("value") or ""), _dated(resp, sourced_only=sourced_only)) if x),
                _dated(ext, str(ext.get("detail") or ""), sourced_only),
                e.get("notes"),
            ]
        )
    return rows


def discovery12_html(d: dict[str, Any], sourced_only: bool = False) -> str:
    """Every section with its entries, or 'None in file'; every date naming its paper."""
    from .discovery12 import sections as d12

    from .discovery12.complete import STATUS_LABEL, none_text

    parts = ["<h2>Discovery (12 sections)</h2>"]
    if d.get("declined"):
        parts.append(f"<p class='flag'>{esc(D12_DECLINED)}</p>")
    elif not d.get("read"):
        parts.append(f"<p>{esc(D12_NOT_READ)}</p>")
    else:
        for key, label in d12.SECTIONS:
            got = (d.get("sections") or {}).get(key) or []
            parts.append(f"<h3>{esc(label)}</h3>")
            parts.append(table(D12_HDR, d12_rows(got, sourced_only)) if got else f"<p>{esc(none_text(d, key))}</p>")
    if d.get("status_rows"):  # complete.py: sets the status list holds that no section took
        parts.append(f"<h3>{esc(STATUS_LABEL)}</h3>" + table(D12_HDR, d12_rows(d["status_rows"], sourced_only)))
    if d.get("declined") or not d.get("read"):
        return "".join(parts)
    for f in d.get("flags") or []:
        parts.append(f"<p class='flag'>{esc(f)}</p>")
    return "".join(parts)


def d12_held(m: dict[str, Any]) -> list[tuple[str, str]]:
    """Every date the case's discovery prints, sections and the status-list
    block alike, with its source (the check reads them back)."""
    from .discovery12 import sections as d12

    d = m.get("discovery12")
    if not isinstance(d, dict):
        return []
    vs = [v for e in d.get("status_rows") or [] for f in d12.DATED if (v := e.get(f) or {}).get("date")]
    if d.get("read") and not d.get("declined"):
        vs = [v for _p, v in d12.dated_values(d)] + vs
    return [(str(v.get("date")), book._src(v)) for v in vs]
