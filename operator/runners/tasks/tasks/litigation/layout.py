"""``printout``: OPTIONAL in ``litigation-firm.yaml``, the firm's own recipe for
the court-dates PDF (``printout.py``): what a case's page holds and in what
order. Read by both builders of the PDF (``bookstages.py``, the status list,
and ``discovery12/run.py``) and by the read-back check that follows them::

    printout:
      title: Upcoming Dates            # the heading over a case's court dates
      sections: [dates, defendants, disc_responses_due, depositions]   # which, in this order
      sourced_dates: true              # a date prints with its source
      no_suit: No complaint filed (settled before suit)   # a case settled before suit
      dates:
        next_row: false                # no "Next court date" row of its own
        label_column: false            # columns Date | Time | What | Source
        order: kind                    # kind (the order of ``kinds``) or date (earliest first)
        kinds: [trial, msc, cmc, mediation, hearing]
      defendants:
        columns: [Defendant, FILED, Sent out for service, Served, Answered]   # which, in this order

Absent, empty, or any key left out, prints exactly what the PDF printed before
the key existed (``DEFAULT``). Every list is a closed set. A recipe with a
problem never stops a task: the PDF prints with ``DEFAULT``, and the task records
the problems and raises SMD's ``stage_refused`` alert (``refused``; the firm
file is still valid, ``firm.validate``), because a typo in the print-out's look
must not cost the firm its status list.

Sections: ``dates``, ``defendants``, ``discovery`` and ``case_notes`` are the
ones the PDF always printed. ``disc_responses_due`` (the Discovery table: every
written set both ways, Direction | Set | Party | Date served | Due | Served) and
``depositions`` (one row per deponent by name: Date Set, Date Taken, Transcript
in) are the firm's second markup (2026-12-03, ``upcomingpage.py``). Every
section carrying a date (``DATED``) prints under every recipe, and the firm's
two print for a case holding their values (``HELD_BY``): a recipe chooses and
orders, it never drops a date (``Layout.sections_for``).

``next_row: false`` prints one row per calendar event: the next court date is
not repeated as a row of its own when another row is the same event (date,
time and subject). It still prints otherwise (a date only the court papers
give, or a kind ``kinds`` leaves out), so a recipe can never drop the next
date. ``kinds`` filters the calendar's rows and, with ``order: kind``, orders
them; the next court date and a "Court papers say" row are never filtered. A
kind the code splits out of a listed one (``pretrial`` out of ``hearing``)
prints under its parent when the recipe does not name it (``PARENT``), so a
newer kind never vanishes from an older recipe.

A date whose table has no Source column for it carries its paper inline,
"<date> (<source>)". ``sourced_dates: true``: one naming no paper says "(source
not recorded)" (in a Source column, "source not recorded"); a date the task does
not hold is "Not in file". A date the task holds always prints; none is hidden
for lack of a source. ``FILED`` is the complaint's filing date. ``no_suit``: the
line a Not filed case prints when it records a settlement; any other Not filed
case with no complaint prints "No complaint filed".
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

KEY = "printout"
SECTIONS = ("dates", "defendants", "discovery", "case_notes", "disc_responses_due", "depositions")
#: The sections the PDF printed before the recipe, in their order: the default.
DEFAULT_SECTIONS = SECTIONS[:4]
#: The sections that carry a case's dates: printed under every recipe
#: (``Layout.sections_for``), after the recipe's own where it leaves one out.
DATED = ("dates", "defendants", "discovery")
#: The firm's sections that print a case's dates where it holds them: forced on
#: (``Layout.sections_for``) under a firm's recipe for a case whose value has
#: rows (``upcoming.py``); never on ``DEFAULT``, the page before any recipe.
HELD_BY = {"disc_responses_due": "discovery", "depositions": "depositions"}
ORDERS = ("kind", "date")
DEFAULT_TITLE = "Court dates"
#: A defendant column the recipe adds beside ``percase.DEF_COLS``: the complaint's
#: filing date, as the firm's second markup heads it (2026-12-03).
FILED = "FILED"
#: The column's name in a recipe written for #4357; read as ``FILED``.
FILED_ALIAS = "Filed"
NOT_IN_FILE = "Not in file"
#: A kind the code splits out of an older one, and that older one: an
#: unlisted child prints wherever its parent is kept (PR #4350 adds pretrial).
PARENT = {"pretrial": "hearing"}
_TOP = ("title", "sections", "sourced_dates", "no_suit", "dates", "defendants")
_DATES = ("next_row", "label_column", "order", "kinds")
_DEFENDANTS = ("columns",)


def kinds() -> tuple[str, ...]:
    """The calendar kinds (``courtdates.KINDS``). Imported here, not at module
    level: ``courtdates`` reaches ``firm`` through ``tools``, and ``firm``
    imports this module."""
    from .courtdates import KINDS

    have = tuple(k for k, _label in KINDS)
    return have + tuple(k for k in PARENT if k not in have)


def def_columns() -> tuple[str, ...]:
    """The per-defendant columns (``percase.DEF_COLS``) and ``Filed``; imported late as ``kinds``."""
    from .percase import DEF_COLS

    return (*DEF_COLS, FILED, FILED_ALIAS)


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
        """The section prints: the recipe lists it, or it carries dates (``DATED``)."""
        return section in self.sections or section in DATED

    def sections_for(self, m: dict[str, Any]) -> tuple[str, ...]:
        """The case's sections: the recipe's, in its order, then every section
        that carries a date (``DATED``) the recipe left out, in the default
        order. A recipe chooses and orders; it never drops a date."""
        held = [] if self == DEFAULT else [s for s, key in HELD_BY.items() if (m.get(key) or {}).get("rows")]
        return (*self.sections, *(s for s in (*DATED, *held) if s not in self.sections))

    def _as(self, kind: str | None) -> str | None:
        """The kind as the recipe names it: itself, or its parent when only that is listed."""
        if self.kinds is None or kind is None or kind in self.kinds:
            return kind
        return PARENT.get(kind, kind)

    def kind_kept(self, kind: str | None) -> bool:
        return self.kinds is None or kind is None or self._as(kind) in self.kinds

    def kind_rank(self, kind: str | None) -> int:
        """A kept kind's place in ``kinds``; every kind keeps its place without one."""
        named = self._as(kind)
        return self.kinds.index(named) if self.kinds is not None and named in self.kinds else 0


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
    """Every problem in the ``printout`` map as ``printout.<key>: message``;
    an empty key (YAML null) is no recipe."""
    if body is None:
        return []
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


def refused(data: dict[str, Any] | None) -> list[str]:
    """The problems of the recipe in a firm file's data; empty when it has
    none or it is sound. A refused recipe prints ``DEFAULT`` (``of``)."""
    return validate((data or {}).get(KEY))


def of(data: dict[str, Any] | None) -> Layout:
    """The layout a firm file's data names; ``DEFAULT`` where it names none
    or its recipe is refused (``refused``)."""
    body = (data or {}).get(KEY) or {}
    if refused(data):
        return DEFAULT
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
        columns=tuple(FILED if c == FILED_ALIAS else c for c in cols) if cols is not None else None,
    )


def for_firm(firm: Any) -> Layout:
    """The layout of a loaded ``LitigationFirm``; ``DEFAULT`` for a run with
    no firm data (a replay or a test double)."""
    return of(_data(firm))


def refused_for(firm: Any) -> list[str]:
    """``refused`` for a loaded ``LitigationFirm``."""
    return refused(_data(firm))


def _data(firm: Any) -> dict[str, Any] | None:
    data = getattr(firm, "data", None)
    return data if isinstance(data, dict) else None
