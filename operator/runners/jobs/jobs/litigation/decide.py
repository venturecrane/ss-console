"""Every date the firm reads on the litigation list is admitted here, by code, from what the reads NAME.

The reads (packs/law_ca/litigation) only name each dated event of a matter: what it is, whose it is, its date,
and the file, page and words it rests on. A read never decides a value. This module does, the same way for
every matter, with no model and no I/O: it is handed the namings, the text of each cited page, the matter's
file inventory, the files each read was handed and the last list's values.

One cell, one of three outcomes (``Cell.outcome``):

* ADMITTED: at least two reads name the same event with the same date (or, for a court event, the same
  state), each naming passing the page check, and that value beats every other value any read named for the
  cell. The same event and date in two different files counts: a vote is the value, never the file.
* Named by NEITHER read: the absence. On a full read it stands only when code proves every read was handed
  every file on the matter (``every_file``: the inventory's sha256 against the list each read was given);
  unproven, the cell is UNCLEAR. A standing absence carries the last list's value when that value still
  qualifies (``carry``), and is "Not in file" when none does.
* Named by EITHER read and not admitted: UNCLEAR. It prints "Unclear" and is never carried, because the reads
  disagreeing is itself the finding; parity counts it as explained (``explained``).

The page check (``check``): the cited page is on the matter, the quoted words are on it, and the page carries
the date in a written form (gates.text_carries). A page with no text layer (a scan) cannot be checked by code:
a naming that cites one passes on the reads' agreement alone, and the cell prints "(read from scan)". A date
other than a court date that lies after today is refused, as the gates refuse it.

The next court date is chosen by code (``next_court``): the earliest admitted court event still set (not
vacated, not continued) on or after today. A court event some read names as set and no two admit, that could
be earlier than it, makes the cell Unclear. A defendant with any unclear event is ``status_unclear``
(defstatus), so its status prints "Unclear". A case not read again this run prints the date of its last good
read, unchanged and not worked out again against today (``not_reread``).
"""

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any, Callable

from . import defstatus, gates, identity, vocab

#: The court events a read names; the next court date is the earliest set one (courtdates.COURT).
COURT = ("trial", "pretrial", "msc", "cmc", "hearing")
#: A court event as the reads name it: still set, taken off calendar, or moved to another date.
SET, VACATED, CONTINUED = "set", "vacated", "continued"
STATES = (SET, VACATED, CONTINUED)
TOP = ("complaint_filed",)
DISCOVERY = ("discovery_propounded", "discovery_served_on_client", "responses_served")
WHATS = (*TOP, *COURT, *vocab.DEFENDANT_EVENTS, *DISCOVERY)

ADMITTED, CARRIED, NOT_IN_FILE, UNCLEAR, NOT_REREAD = "admitted", "carried", "not_in_file", "unclear", "not_reread"
#: Why a cell is Unclear: the reads named it and no value was admitted; or a full read's absence is unproven.
DISAGREED, UNPROVEN = "disagreed", "every_file_not_proven"
#: Why a naming fails the page check.
NO_CITATION, NOT_ON_MATTER, NO_PAGE = "no_citation", "not_on_matter", "no_page"
QUOTE_SHORT, QUOTE_NOT_ON_PAGE, DATE_NOT_ON_PAGE, FUTURE = (
    "quote_short", "quote_not_on_page", "date_not_on_page", "future_date",
)  # fmt: skip
#: A passing naming: checked on its page's text, or cited to a page with no text layer.
BY_TEXT, BY_SCAN = "text", "scan"
#: A quote shorter than this (letters and digits, spaces collapsed) proves nothing: "filed" is on every page.
MIN_QUOTE_CHARS = 8
#: Two reads must agree for a value to print.
VOTES = 2
PRINTED_UNCLEAR, PRINTED_NOT_IN_FILE, PRINTED_NOT_READ = "Unclear", "Not in file", "not read"
SCAN_MARK = "(read from scan)"
NEXT_COURT = "next_court_date"

#: file_id -> page number -> the page's text, or None for a page with no text layer.
Pages = Mapping[str, Mapping[int, "str | None"]]


@dataclass(frozen=True)
class Naming:
    """One dated event as one read names it."""

    what: str
    date: str | None
    file_id: str | None
    page: int | None
    quote: str
    party: str = ""
    set_name: str = ""
    state: str = SET


@dataclass(frozen=True)
class Cell:
    outcome: str
    date: str | None = None
    file_id: str | None = None
    page: int | None = None
    scan: bool = False
    why: str = ""
    #: A court cell's kind (``trial``, ``msc`` ...) and the state two reads admitted for it.
    what: str = ""
    state: str = ""


def _iso(value: Any) -> str | None:
    if not isinstance(value, str) or not gates.DATE.match(value):
        return None
    try:
        dt.date.fromisoformat(value)
    except ValueError:
        return None
    return value


def naming_from(raw: Any) -> Naming | None:
    """A read's event as code takes it, or None when it names no event this list prints. A date, file or page
    that is not well formed is kept as none: the naming still counts as named, and fails its check."""
    if not isinstance(raw, dict) or raw.get("what") not in WHATS:
        return None
    what = str(raw["what"])
    page = raw.get("page")
    state = raw.get("state") if what in COURT else SET
    return Naming(
        what=what,
        date=_iso(raw.get("date")),
        file_id=str(raw["file_id"]) if isinstance(raw.get("file_id"), str) and raw["file_id"] else None,
        page=page if type(page) is int and page >= 1 else None,
        quote=raw["quote"] if isinstance(raw.get("quote"), str) else "",
        party=str(raw.get("party") or "") if isinstance(raw.get("party"), str) else "",
        set_name=str(raw.get("set") or "") if isinstance(raw.get("set"), str) else "",
        state=state if state in STATES else "",
    )


def namings_from(raw: Iterable[Any]) -> list[Naming]:
    return [n for n in (naming_from(r) for r in raw) if n is not None]


def slot(n: Naming) -> str:
    """The cell a naming is about. A court event's cell is its kind and date, so two hearings are two cells."""
    if n.what in COURT:
        return f"court[{n.what}@{n.date or '?'}]"
    if n.what in TOP:
        return n.what
    if n.what in vocab.DEFENDANT_EVENTS:
        return f"defendants[{identity.party_key(n.party)}].{n.what}"
    kind = "discovery_served_on_client" if n.what == "responses_served" else n.what
    tail = ".responses" if n.what == "responses_served" else ".date"
    return f"{kind}[{identity.set_identity(n.set_name)}|{identity.party_key(n.party)}]{tail}"


def _value(n: Naming) -> str | None:
    """What a naming votes for in its cell: a court event's state (its date is in the cell), else its date."""
    return n.state or None if n.what in COURT else n.date


_SPACE = re.compile(r"\s+")
#: Curly quotes and long dashes read as their plain forms, by code point (U+2018/2019, U+201C/201D, U+2013/2014).
_FOLD = str.maketrans(
    {chr(0x2018): "'", chr(0x2019): "'", chr(0x201C): '"', chr(0x201D): '"', chr(0x2013): "-", chr(0x2014): "-"}
)


def _norm(text: str) -> str:
    return _SPACE.sub(" ", text.translate(_FOLD)).strip().lower()


def check(n: Naming, pages: Pages, today: dt.date) -> str:
    """BY_TEXT or BY_SCAN when the naming passes the page check; otherwise the code of the rule it fails."""
    if n.file_id is None or n.page is None or n.date is None:
        return NO_CITATION
    if n.what not in COURT and n.date > today.isoformat():
        return FUTURE
    if n.file_id not in pages:
        return NOT_ON_MATTER
    if n.page not in pages[n.file_id]:
        return NO_PAGE
    text = pages[n.file_id][n.page]
    if text is None:
        return BY_SCAN
    quote = _norm(n.quote)
    if len(re.sub(r"[^a-z0-9]", "", quote)) < MIN_QUOTE_CHARS:
        return QUOTE_SHORT
    if quote not in _norm(text):
        return QUOTE_NOT_ON_PAGE
    if not gates.text_carries(text, n.date):
        return DATE_NOT_ON_PAGE
    return BY_TEXT


@dataclass(frozen=True)
class _Vote:
    value: str
    naming: Naming
    passed: str


def _votes(reads: Sequence[Sequence[Naming]], pages: Pages, today: dt.date) -> dict[str, list[list[_Vote]]]:
    """slot -> per read, that read's namings of it, each with its check. A read naming one value twice is one
    vote for it: its first passing naming."""
    out: dict[str, list[list[_Vote]]] = {}
    for r, named in enumerate(reads):
        for n in named:
            per = out.setdefault(slot(n), [[] for _ in reads])[r]
            value = _value(n) or ""
            vote = _Vote(value, n, check(n, pages, today))
            same = next((i for i, v in enumerate(per) if v.value == value), None)
            if same is None:
                per.append(vote)
            elif per[same].passed not in (BY_TEXT, BY_SCAN) and vote.passed in (BY_TEXT, BY_SCAN):
                per[same] = vote
    return out


def admit(per_read: Sequence[Sequence[_Vote]]) -> Cell:
    """One named cell: the value two passing reads agree on and no other value equals; else Unclear."""
    tally: dict[str, list[_Vote]] = {}
    for votes in per_read:
        for v in votes:
            if v.value and v.passed in (BY_TEXT, BY_SCAN):
                tally.setdefault(v.value, []).append(v)
    ranked = sorted(tally.items(), key=lambda kv: -len(kv[1]))
    if not ranked or len(ranked[0][1]) < VOTES or (len(ranked) > 1 and len(ranked[1][1]) == len(ranked[0][1])):
        return Cell(UNCLEAR, why=DISAGREED)
    value, won = ranked[0]
    first = next((v for v in won if v.passed == BY_TEXT), won[0])
    n = first.naming
    scan = any(v.passed == BY_SCAN for v in won) and not sum(v.passed == BY_TEXT for v in won) >= VOTES
    if n.what in COURT:
        return Cell(ADMITTED, date=n.date, file_id=n.file_id, page=n.page, scan=scan, what=n.what, state=value)
    return Cell(ADMITTED, date=value, file_id=n.file_id, page=n.page, scan=scan)


def every_file(inventory: Mapping[str, str], handed: Sequence[Collection[str]]) -> bool:
    """Every read was handed every file on the matter: each file's sha256 is in each read's handed list."""
    want = set(inventory.values())
    return bool(handed) and all(want <= set(h) for h in handed)


@dataclass(frozen=True)
class Matter:
    """What one matter's decision is made from."""

    reads: Sequence[Sequence[Naming]]
    pages: Pages
    inventory: Mapping[str, str]
    handed: Sequence[Collection[str]]
    full: bool
    today: dt.date
    #: The last list's cells (slot -> {date, file_id, page?, what?}); None for a matter never listed.
    prior: Mapping[str, Mapping[str, Any]] | None = None
    #: Files new or changed on the matter since the last list.
    moved: Collection[str] = ()


def carry(prior: Mapping[str, Any] | None, m: Matter, court: bool = False) -> Cell:
    """The last list's value when it still qualifies (carry.py's rules): its file is still on the matter and
    unchanged since, its date is well formed, not after today, and a court date not before today."""
    if not prior:
        return Cell(NOT_IN_FILE)
    date, fid = _iso(prior.get("date")), prior.get("file_id")
    if date is None or not isinstance(fid, str) or fid not in m.inventory or fid in m.moved:
        return Cell(NOT_IN_FILE)
    if (date < m.today.isoformat()) if court else (date > m.today.isoformat()):
        return Cell(NOT_IN_FILE)
    page = prior.get("page")
    return Cell(CARRIED, date=date, file_id=fid, page=page if type(page) is int else None,
                scan=bool(prior.get("scan")), what=str(prior.get("what") or ""))  # fmt: skip


def absent(slot_key: str, m: Matter, proven: bool) -> Cell:
    """A cell no read named: Unclear on a full read whose every-file proof fails, else the last value or
    "Not in file"."""
    if m.full and not proven:
        return Cell(UNCLEAR, why=UNPROVEN)
    return carry((m.prior or {}).get(slot_key), m, court=slot_key == NEXT_COURT)


def _defendant_slots(named: Iterable[str], prior: Mapping[str, Any] | None) -> set[str]:
    """Every event cell of every defendant a read named or the last list carried."""
    parties = {s.split("]", 1)[0] + "]" for s in (*named, *(prior or {})) if s.startswith("defendants[")}
    return {f"{p}.{e}" for p in parties for e in vocab.DEFENDANT_EVENTS}


def _court_date(key: str) -> str | None:
    date = key.rsplit("@", 1)[1].rstrip("]")
    return None if date == "?" else date


def next_court(court: Mapping[str, Cell], unresolved: Mapping[str, set[str]], m: Matter, proven: bool) -> Cell:
    """The earliest admitted court event still set on or after today. An unresolved court event some read names
    as set (or in no state the list knows), undated or no later than that date, makes it Unclear. With none
    ahead, the absence rule decides, but the last list's date is never carried past a read that named that
    date: Unclear when no two reads agreed on it, and not carried when they agreed it was vacated, continued or
    held."""
    today = m.today.isoformat()
    live = sorted((c for c in court.values() if c.state == SET and (c.date or "") >= today), key=lambda c: c.date or "")
    first = live[0] if live else None
    for key, states in unresolved.items():
        date = _court_date(key)
        if states - {VACATED, CONTINUED} and (
            date is None or (date >= today and (first is None or date <= (first.date or "")))
        ):
            return Cell(UNCLEAR, why=DISAGREED)
    if first is not None:
        return first
    was = ((m.prior or {}).get(NEXT_COURT) or {}).get("date")
    if was is not None and was in {_court_date(k) for k in unresolved}:
        return Cell(UNCLEAR, why=DISAGREED)
    if was is not None and was in {c.date for c in court.values()}:
        return absent(NEXT_COURT, replace(m, prior={}), proven)
    return absent(NEXT_COURT, m, proven)


def decide(m: Matter) -> dict[str, Cell]:
    """Every cell of one matter: each named cell admitted or Unclear, each absent one by the absence rule, and
    the next court date chosen by code."""
    votes = _votes(m.reads, m.pages, m.today)
    proven = every_file(m.inventory, m.handed)
    cells: dict[str, Cell] = {}
    court: dict[str, Cell] = {}
    unresolved: dict[str, set[str]] = {}
    for key, per in votes.items():
        cell = admit(per)
        if not key.startswith("court["):
            cells[key] = cell
        elif cell.outcome == ADMITTED:
            court[key] = cell
        else:
            unresolved[key] = {v.value for vs in per for v in vs}
    unnamed = {*TOP, *_defendant_slots(votes, m.prior), *(m.prior or {})} - set(cells) - {NEXT_COURT}
    for key in sorted(unnamed):
        cells[key] = absent(key, m, proven)
    cells[NEXT_COURT] = next_court(court, unresolved, m, proven)
    return cells


def defendants(
    cells: Mapping[str, Cell], today: dt.date, names: Mapping[str, str] | None = None
) -> list[dict[str, Any]]:
    """Each defendant as defstatus derives it from its admitted or carried events: an Unclear event marks it
    ``status_unclear``, so its status prints "Unclear". ``names``: party key -> the name to show."""
    out: dict[str, dict[str, Any]] = {}
    for key, cell in cells.items():
        if not key.startswith("defendants["):
            continue
        party, event = key[len("defendants[") :].split("].", 1)
        d = out.setdefault(party, {"name": (names or {}).get(party, party), "status_from": vocab.FROM_DERIVED})
        if cell.outcome == UNCLEAR:
            d["status_unclear"] = cell.why
        elif cell.outcome in (ADMITTED, CARRIED):
            d[event] = {"date": cell.date, "source": {"file_id": cell.file_id}}
    for d in out.values():
        decision = defstatus.decide(d, today)
        d["status"], d["rule"] = decision.status, decision.rule
    return [out[p] for p in sorted(out)]


def explained(cell: Cell) -> bool:
    """Parity's question for a value that changed since the last list: an Unclear the reads' disagreement
    made is explained by that disagreement (a person decides which date is right; nothing is held)."""
    return cell.outcome == UNCLEAR and cell.why == DISAGREED


def not_reread(prior: Mapping[str, Mapping[str, Any]] | None, read_on: str | None) -> dict[str, Cell]:
    """A case not read again this run (its reads failed): the last good read's cells exactly as they were, not
    worked out again against today, each dated with that read; a case never read has none."""
    if not prior or _iso(read_on) is None:
        return {}
    out = {}
    for key, v in prior.items():
        page = v.get("page")
        out[key] = Cell(NOT_REREAD, date=_iso(v.get("date")), file_id=v.get("file_id"),
                        page=page if type(page) is int else None, scan=bool(v.get("scan")), why=str(read_on),
                        what=str(v.get("what") or ""))  # fmt: skip
    return out


def stale_line(read_on: str | None, fmt: Callable[[str], str] = str) -> str:
    """What a case not read again this run prints beside its values: the date of its last good read, or "not
    read" for one never read."""
    iso = _iso(read_on)
    return f"as of {fmt(iso)}" if iso else PRINTED_NOT_READ


def printed(cell: Cell, fmt: Callable[[str], str] = str) -> str:
    """The cell as the firm reads it (``fmt`` writes a date the book's way)."""
    if cell.outcome == UNCLEAR:
        return PRINTED_UNCLEAR
    if cell.outcome == NOT_IN_FILE or cell.date is None:
        return PRINTED_NOT_IN_FILE
    text = fmt(cell.date)
    return f"{text} {SCAN_MARK}" if cell.scan else text


__all__ = [
    "ADMITTED",
    "CARRIED",
    "COURT",
    "Cell",
    "Matter",
    "NOT_IN_FILE",
    "NOT_REREAD",
    "Naming",
    "UNCLEAR",
    "absent",
    "admit",
    "carry",
    "check",
    "decide",
    "defendants",
    "every_file",
    "explained",
    "naming_from",
    "namings_from",
    "next_court",
    "not_reread",
    "printed",
    "slot",
    "stale_line",
]
