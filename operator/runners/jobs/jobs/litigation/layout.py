"""``printout``: OPTIONAL in ``litigation-firm.yaml``, the firm's own recipe for
the court-dates PDF (``printout.py``): what a case's page holds and in what
order. Read by both builders of the PDF (``bookstages.py``, the status list,
and ``discovery12/run.py``) and by the read-back check that follows them::

    printout:
      title: Upcoming Dates            # the heading over a case's court dates
      sections: [dates, defendants, disc_responses_due, depositions]   # which, in this order
      sourced_dates: true              # a date prints with its source, or "Not in file"
      no_suit: No complaint filed (settled before suit)   # a Not filed case's own line
      dates:
        next_row: false                # no "Next court date" row of its own
        label_column: false            # columns Date | Time | What | Source
        order: kind                    # kind (the order of ``kinds``) or date (earliest first)
        kinds: [trial, msc, cmc, mediation, hearing]
      defendants:
        columns: [Defendant, Served, Filed]   # which, in this order

Absent, or any key left out, prints exactly what the PDF printed before the
key existed (``DEFAULT``). Every list is a closed set and an unknown value is
an error, never a default, like the rest of the file (``firm.validate``).

Sections: ``dates``, ``defendants``, ``discovery`` and ``case_notes`` are the
ones the PDF always printed. ``disc_responses_due`` (each discovery set's
response due date) and ``depositions`` (a plaintiff row and a defendants row:
Date Set, Date Taken, Transcript In) are the firm's; each prints "Not in file"
for a value the job data does not hold (``printpage.py`` names the fields).

``next_row: false`` prints one row per calendar event: the next court date is
not repeated as a row of its own. It still prints when no other row carries its
date and time (a date only the court papers give, or a kind ``kinds`` leaves
out), so a firm's recipe can never drop the next date. ``kinds`` filters the
calendar's rows and, with ``order: kind``, orders them; the next court date and
a "Court papers say" row are not calendar kinds and are never filtered.

``sourced_dates: true``: a court date, a defendant's Served, Answered or Filed
date, prints as "<date> (<source>)" where the date names its paper, and "Not in
file" where it names none or there is no date. ``Filed`` is the date the
defendant's answer was filed. ``no_suit``: the line a case whose status is Not
filed prints under its heading.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

KEY = "printout"
SECTIONS = ("dates", "defendants", "discovery", "case_notes", "disc_responses_due", "depositions")
#: The sections the PDF printed before the recipe, in their order: the default.
DEFAULT_SECTIONS = SECTIONS[:4]
ORDERS = ("kind", "date")
DEFAULT_TITLE = "Court dates"
#: A defendant column the recipe adds beside ``percase.DEF_COLS``: the answer's filed date.
FILED = "Filed"
NOT_IN_FILE = "Not in file"
_TOP = ("title", "sections", "sourced_dates", "no_suit", "dates", "defendants")
_DATES = ("next_row", "label_column", "order", "kinds")
_DEFENDANTS = ("columns",)


def kinds() -> tuple[str, ...]:
    """The calendar kinds (``courtdates.KINDS``). Imported here, not at module
    level: ``courtdates`` reaches ``firm`` through ``tools``, and ``firm``
    imports this module."""
    from .courtdates import KINDS

    return tuple(k for k, _label in KINDS)


def def_columns() -> tuple[str, ...]:
    """The per-defendant columns (``percase.DEF_COLS``) and ``Filed``; imported late as ``kinds``."""
    from .percase import DEF_COLS

    return (*DEF_COLS, FILED)


@dataclass(frozen=True)
class Layout:
    title: str = DEFAULT_TITLE
    sections: tuple[str, ...] = DEFAULT_SECTIONS
    sourced_dates: bool = False
    no_suit: str = ""
    next_row: bool = True
    label_column: bool = True
    order: str = "kind"
    kinds: tuple[str, ...] | None = None  # None: every kind, in courtdates.KINDS order
    columns: tuple[str, ...] | None = None  # None: every defendant column

    def shows(self, section: str) -> bool:
        return section in self.sections

    def kind_kept(self, kind: str | None) -> bool:
        return self.kinds is None or kind is None or kind in self.kinds

    def kind_rank(self, kind: str | None) -> int:
        """A kept kind's place in ``kinds``; every kind keeps its place without one."""
        return self.kinds.index(kind) if self.kinds is not None and kind in self.kinds else 0


DEFAULT = Layout()


def _closed_list(where: str, v: Any, allowed: tuple[str, ...]) -> list[str]:
    if not isinstance(v, list) or not v or not all(isinstance(x, str) for x in v):
        return [f"{where}: expected a non-empty list of {list(allowed)}"]
    out = [f"{where}: unknown value {x!r} (expected one of {list(allowed)})" for x in v if x not in allowed]
    if len(set(v)) != len(v):
        out.append(f"{where}: a value is listed twice")
    return out


def _unknown(where: str, v: dict[str, Any], keys: tuple[str, ...]) -> list[str]:
    return [f"{where}.{k}: unknown key (expected one of {list(keys)})" for k in v if k not in keys]


def _bools(where: str, v: dict[str, Any], keys: tuple[str, ...]) -> list[str]:
    return [f"{where}.{k}: expected true or false" for k in keys if k in v and not isinstance(v[k], bool)]


def _texts(where: str, v: dict[str, Any], keys: tuple[str, ...]) -> list[str]:
    return [f"{where}.{k}: expected a line of text" for k in keys
            if k in v and not (isinstance(v[k], str) and v[k].strip())]  # fmt: skip


def _dates(v: Any) -> list[str]:
    where = f"{KEY}.dates"
    if not isinstance(v, dict):
        return [f"{where}: expected a map of {list(_DATES)}"]
    out = _unknown(where, v, _DATES) + _bools(where, v, ("next_row", "label_column"))
    if "order" in v and v["order"] not in ORDERS:
        out.append(f"{where}.order: expected one of {list(ORDERS)}")
    if "kinds" in v:
        out += _closed_list(f"{where}.kinds", v["kinds"], kinds())
    return out


def _defendants(v: Any) -> list[str]:
    where = f"{KEY}.defendants"
    if not isinstance(v, dict):
        return [f"{where}: expected a map of {list(_DEFENDANTS)}"]
    out = _unknown(where, v, _DEFENDANTS)
    if "columns" in v:
        out += _closed_list(f"{where}.columns", v["columns"], def_columns())
    return out


def validate(body: Any) -> list[str]:
    """Every problem in the ``printout`` map as ``printout.<key>: message``."""
    if not isinstance(body, dict):
        return [f"{KEY}: expected a map of {list(_TOP)}"]
    out = _unknown(KEY, body, _TOP) + _texts(KEY, body, ("title", "no_suit")) + _bools(KEY, body, ("sourced_dates",))
    if "sections" in body:
        out += _closed_list(f"{KEY}.sections", body["sections"], SECTIONS)
    if "dates" in body:
        out += _dates(body["dates"])
    if "defendants" in body:
        out += _defendants(body["defendants"])
    return out


def of(data: dict[str, Any] | None) -> Layout:
    """The layout a firm file's data names; ``DEFAULT`` where it names none.
    Assumes ``validate`` passed (the firm file is validated on load)."""
    body = (data or {}).get(KEY) or {}
    dates = body.get("dates") or {}
    cols = (body.get("defendants") or {}).get("columns")
    return Layout(
        title=str(body.get("title", DEFAULT_TITLE)),
        sections=tuple(body.get("sections", DEFAULT_SECTIONS)),
        sourced_dates=bool(body.get("sourced_dates", False)),
        no_suit=str(body.get("no_suit", "")),
        next_row=bool(dates.get("next_row", True)),
        label_column=bool(dates.get("label_column", True)),
        order=str(dates.get("order", "kind")),
        kinds=tuple(dates["kinds"]) if "kinds" in dates else None,
        columns=tuple(cols) if cols is not None else None,
    )


def for_firm(firm: Any) -> Layout:
    """The layout of a loaded ``LitigationFirm``; ``DEFAULT`` for a run with
    no firm data (a replay or a test double)."""
    data = getattr(firm, "data", None)
    return of(data if isinstance(data, dict) else None)
