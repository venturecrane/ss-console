"""A medical chronology's exhibits as the firm reads them: one copy, for the old route and the firm's workspace.

The firm's standard, delivered on every chronology through 2026-12-07: ONE EXHIBIT PER PROVIDER, holding that
provider's whole records in date order; exhibits numbered in the order of each provider's first date; each
titled ``Exhibit <n> - <Provider> - <MM-DD-YYYY> - <MM-DD-YYYY> (<Record Type>)``, one date when the first and
last are the same, and never none (a workspace title came out with no date, 2026-12-10); a citation
``(Exhibit <n> - p. <page within the exhibit>)``; an Exhibit List row per exhibit, its description the title
after the number.

The old route builds its exhibits with a PDF library (``tasks/stages/exhibits.py``); the workspace's pack may
not import one and has the seat cut them (``packs/law_ca/chronology/exhibits.py``). Both name, number and type
their exhibits here, so the two cannot drift apart (the workspace's first cut named an exhibit by its file,
one per file, holding only the cited pages: 2026-12-10, a partner asked where the exhibits were).

Stdlib only, by rule (README.md).
"""

from __future__ import annotations

import re
from collections.abc import Iterable

#: A file whose name says it holds bills: its exhibit holds records and bills.
BILL = re.compile(r"(?i)\bbill|ledger|invoice|statement|charges\b")
#: A file whose name says it is certified: its exhibit is certified records.
CERT = re.compile(r"(?i)certif")
#: The provider of an exhibit of cited records no rule could attribute; Limitations names its files.
UNATTRIBUTED = "Unattributed Records"
#: The record types a title may carry, in the order they are decided.
RECORD_TYPES = ("Certified Medical Records", "Medical Records & Bills", "Medical Records")
#: An exhibit's number off its title or file name.
NUMBERED = re.compile(r"^Exhibit (\d+)\b")


def us(d: str) -> str:
    """``YYYY-MM-DD`` as the title writes it, ``MM-DD-YYYY``; '' for no date (``9999...`` sorts undated last)."""
    return f"{d[5:7]}-{d[8:10]}-{d[0:4]}" if d and d[0] != "9" else ""


def record_type(names: Iterable[str]) -> str:
    """The exhibit's record type, from the names of the files it holds."""
    joined = " ".join(names)
    if CERT.search(joined):
        return RECORD_TYPES[0]
    return RECORD_TYPES[1] if BILL.search(joined) else RECORD_TYPES[2]


def span(dates: Iterable[str], first: str = "") -> str:
    """The title's dates as the firm writes them (the old route's rule): the first and the last, one date when
    they are the same, ``first`` when there are none (the provider's first date from elsewhere), '' when
    nothing is dated, which ``dated`` refuses."""
    known = sorted({d for d in dates if d and d[0] != "9"}) or ([first] if first and first[0] != "9" else [])
    if not known:
        return ""
    return us(known[0]) if known[-1] == known[0] else f"{us(known[0])} - {us(known[-1])}"


#: A title's date span, one date or two: `` - MM-DD-YYYY[ - MM-DD-YYYY] (``.
_SPAN = re.compile(r" - (\d{2}-\d{2}-\d{4})(?: - (\d{2}-\d{2}-\d{4}))? \([^()]+\)(?: \(part \d+\))?(?:\.pdf)?$")


def dated(exhibit_title: str, dates: Iterable[str] | None = None) -> bool:
    """Whether an exhibit's title (or file name) carries a date span exactly as ``span`` writes it: one date for
    a provider seen on one day, two otherwise, never none. Given the exhibit's ``dates``, the span must be
    theirs; without them, its form alone is checked (two dates are never the same date twice)."""
    m = _SPAN.search(exhibit_title)
    if m is None:
        return False
    if dates is not None:
        want = span(dates)
        return bool(want) and m.group(0).startswith(f" - {want} (")
    return m.group(2) is None or m.group(2) != m.group(1)


def title(number: int, provider: str, dates: str, kind: str) -> str:
    """``Exhibit <n> - <Provider> - <dates> (<Record Type>)``."""
    return f"Exhibit {number} - {provider} - {dates} ({kind})"


def file_name(exhibit_title: str) -> str:
    """The exhibit's PDF name: its title, a slash or colon (which no file name may hold) made a hyphen."""
    return re.sub(r"[/:]", "-", exhibit_title) + ".pdf"


def list_description(exhibit_title: str) -> str:
    """The Exhibit List's description of an exhibit: its title after ``Exhibit <n> - ``."""
    return exhibit_title.split(" - ", 1)[1] if " - " in exhibit_title else exhibit_title


def number_of(name: str) -> int | None:
    """An exhibit's number off its title or file name; None for a name that is not an exhibit's."""
    m = NUMBERED.match(name)
    return int(m.group(1)) if m else None


def order(providers: dict[str, str]) -> list[str]:
    """Providers in exhibit order: by each one's first date (``YYYY-MM-DD``; undated last), then by name."""
    return sorted(providers, key=lambda p: (providers[p] or "9999-99-99", p))


__all__ = [
    "BILL",
    "CERT",
    "NUMBERED",
    "RECORD_TYPES",
    "UNATTRIBUTED",
    "dated",
    "file_name",
    "list_description",
    "number_of",
    "order",
    "record_type",
    "span",
    "title",
    "us",
]
