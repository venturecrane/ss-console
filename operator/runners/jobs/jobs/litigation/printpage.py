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
#: The firm's sections (``layout.py``): the fields of a case they read. A later
#: read fills them; until then each prints "Not in file".
DISC_DUE_KEY = "disc_responses_due"  # [{set, party, due: {date, source}}]
DEPOSITIONS_KEY = "depositions"  # {plaintiff|defendants: {date_set, date_taken, transcript_in: {date, source}}}
DISC_DUE_HDR = ["Set", "Party", "Due"]
DEPO_HDR = ["", "Date Set", "Date Taken", "Transcript In"]
DEPO_ROWS = (("plaintiff", "Plaintiff"), ("defendants", "Defendants"))
DEPO_FIELDS = ("date_set", "date_taken", "transcript_in")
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
    """A date with the paper it was read from, "2026-03-05 (Answer.pdf)"; "Not
    in file" for no date, or a date that names no source."""
    v = v if isinstance(v, dict) else {}
    src = book._src(v)
    return f"{v['date']} ({src})" if v.get("date") and src else NOT_IN_FILE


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
    already carries its date and time: one event, one row. With
    ``sourced_dates`` a row naming no source prints "Not in file" for its date."""
    cd = m.get("court_dates") or {}
    nxt = _next(m, cd.get("calendar") or {})
    rest: list[list[Any]] = []
    papers = cd.get("papers")
    if cd.get("flag") and papers:
        rest.append([PAPERS_SAY, papers.get("date"), "", papers.get("event") or "", book._src(papers)])
    rest += _kind_rows(cd, lay)
    keep = nxt and (lay.next_row or (nxt[1], nxt[2]) not in {(r[1], r[2]) for r in rest})
    out = [nxt, *rest] if nxt and keep else rest
    if lay.sourced_dates:
        out = [[r[0], r[1] if r[4] else NOT_IN_FILE, *r[2:]] for r in out]
    return out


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
#: A defendant's date columns and the value each is read from.
_DEF_DATES = {"Served": "served", "Answered": "answered", FILED: "answered"}


def _def_cell(col: str, cells: list[Any], d: dict[str, Any], lay: Layout) -> Any:
    if col in _DEF_DATES and (lay.sourced_dates or col == FILED):
        v = d.get(_DEF_DATES[col])
        return sourced(v) if lay.sourced_dates else book._date(v)
    return cells[percase.DEF_COLS.index(col)]


def _defendants_html(drows: list[tuple[list[Any], dict[str, Any]]], lay: Layout) -> str:
    """``drows``: each defendant's cells (``percase.DEF_COLS``) and its values."""
    if not drows:
        return f"<h2>Defendants</h2><p>{esc(percase.NO_DEFENDANTS)}</p>"
    cols = list(lay.columns or percase.DEF_COLS)
    if cols == percase.DEF_COLS and not lay.sourced_dates:
        return "<h2>Defendants</h2>" + table(percase.DEF_COLS, [c for c, _d in drows])
    return "<h2>Defendants</h2>" + table(cols, [[_def_cell(c, cells, d, lay) for c in cols] for cells, d in drows])


def disc_due_rows(m: dict[str, Any]) -> list[list[Any]]:
    """Each discovery set's response due date: the case's own list where a read
    gave one, else every 12-section entry that holds a due date."""
    got = m.get(DISC_DUE_KEY)
    if isinstance(got, list):
        return [[e.get("set"), e.get("party"), sourced(e.get("due"))] for e in got if isinstance(e, dict)]
    d12 = m.get("discovery12")
    d: dict[str, Any] = d12 if isinstance(d12, dict) else {}
    entries = [e for es in (d.get("sections") or {}).values() for e in es or [] if (e.get("due") or {}).get("date")]
    return [[e.get("item"), e.get("party"), sourced(e.get("due"))] for e in entries]


def _disc_due_html(m: dict[str, Any]) -> str:
    rows = disc_due_rows(m)
    return "<h2>Disc Responses Due</h2>" + (table(DISC_DUE_HDR, rows) if rows else f"<p>{esc(NOT_IN_FILE)}</p>")


def depo_rows(m: dict[str, Any]) -> list[list[Any]]:
    held = m.get(DEPOSITIONS_KEY)
    got: dict[str, Any] = held if isinstance(held, dict) else {}
    return [[label, *(sourced((got.get(k) or {}).get(f)) for f in DEPO_FIELDS)] for k, label in DEPO_ROWS]


def section_dates(m: dict[str, Any], lay: Layout) -> list[str]:
    """Every date the firm's own sections print for the case (the check reads them back)."""
    cells = [r[2] for r in disc_due_rows(m)] if lay.shows("disc_responses_due") else []
    cells += [c for r in depo_rows(m) for c in r[1:]] if lay.shows("depositions") else []
    return [str(c).split(" (", 1)[0] for c in cells if c != NOT_IN_FILE]


def _discovery_html(m: dict[str, Any], disc: list[list[Any]], discovery_note: str) -> str:
    if isinstance(m.get("discovery12"), dict):
        return discovery12_html(m["discovery12"])
    parts = ["<h2>Discovery</h2>"]
    if discovery_note:
        parts.append(f"<p>{esc(discovery_note)}</p>")
    parts.append(table(DISC_HDR, disc) if disc else "<p>None listed.</p>")
    return "".join(parts)


def _notes_html(m: dict[str, Any]) -> str:
    notes = book.case_notes_text(m)
    return f"<h2>Case notes</h2><p>{esc(notes)}</p>" if notes else ""


def _facts(m: dict[str, Any]) -> list[tuple[str, Any]]:
    filed, why = percase.complaint(m)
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


def case_html(
    m: dict[str, Any],
    drows: list[tuple[list[Any], dict[str, Any]]],
    disc: list[list[Any]],
    discovery_note: str,
    lay: Layout = DEFAULT,
) -> str:
    parts = [f"<h1>{esc(m.get('number'))} {esc(case_name(m))}</h1>"]
    parts.append("".join(f"<p><b>{esc(k)}:</b> {esc(v)}</p>" for k, v in _facts(m)))
    if lay.no_suit and book._status(m) == vocab.NOT_FILED:
        parts.append(f"<p class='flag'>{esc(lay.no_suit)}</p>")
    build = {
        "dates": lambda: _dates_html(m, lay),
        "defendants": lambda: _defendants_html(drows, lay),
        "discovery": lambda: _discovery_html(m, disc, discovery_note),
        "case_notes": lambda: _notes_html(m),
        "disc_responses_due": lambda: _disc_due_html(m),
        "depositions": lambda: "<h2>Depositions</h2>" + table(DEPO_HDR, depo_rows(m)),
    }
    parts += [build[s]() for s in lay.sections]
    return "<body>" + "".join(parts) + "</body>"


# ---- the 12-section discovery ----------------------------------------------------------------------
def _dated(v: Any, extra: str = "") -> str:
    """A date with the paper it was read from: '2026-03-05 (paper.pdf, 2026-03-05)'."""
    v = v if isinstance(v, dict) else {}
    src = book._src(v)
    if v.get("unconfirmed"):  # the gates could not find it in its paper (discovery12/sections.py)
        from .discovery12.sections import UNCONFIRMED

        return " ".join(x for x in (UNCONFIRMED, f"({src})" if src else "", extra) if x)
    d = str(v.get("date") or "")
    if not d:
        return extra
    return " ".join(x for x in (d, f"({src})" if src else "", extra) if x)


def d12_rows(entries: list[dict[str, Any]]) -> list[list[Any]]:
    rows = []
    for e in entries:
        resp = e.get("response") or {}
        ext = e.get("extension") or {}
        rows.append(
            [
                e.get("item"),
                e.get("direction"),
                e.get("party"),
                _dated(e.get("served")),
                _dated(e.get("due")),
                " ".join(x for x in (str(resp.get("value") or ""), _dated(resp)) if x),
                _dated(ext, str(ext.get("detail") or "")),
                e.get("notes"),
            ]
        )
    return rows


def discovery12_html(d: dict[str, Any]) -> str:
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
            parts.append(table(D12_HDR, d12_rows(got)) if got else f"<p>{esc(none_text(d, key))}</p>")
    if d.get("status_rows"):  # complete.py: sets the status list holds that no section took
        parts.append(f"<h3>{esc(STATUS_LABEL)}</h3>" + table(D12_HDR, d12_rows(d["status_rows"])))
    if d.get("declined") or not d.get("read"):
        return "".join(parts)
    for f in d.get("flags") or []:
        parts.append(f"<p class='flag'>{esc(f)}</p>")
    return "".join(parts)


def d12_dates(m: dict[str, Any]) -> list[str]:
    """Every date the case's discovery prints, sections and the status-list
    block alike (the check reads them back)."""
    from .discovery12 import sections as d12

    d = m.get("discovery12")
    if not isinstance(d, dict):
        return []
    loose = [
        str(v.get("date")) for e in d.get("status_rows") or [] for f in d12.DATED if (v := e.get(f) or {}).get("date")
    ]
    if not d.get("read") or d.get("declined"):
        return loose
    return [str(v.get("date")) for _p, v in d12.dated_values(d)] + loose
