"""The lead's two library verbs for a kind the library holds no example of (row_tools, 2026-12-22).

    row_tools examples-find <row> <kind>
    row_tools examples-keep <row> <kind> <id> --attorney "<roster name>" --signed-as "<the line quoted>"
        --why "<one line>" [--authored-because matter_attorney] [--set-type <set>] [--new-kind --describe "<line>"]

``examples-find`` shows the firm's own Word papers whose names share a word with the kind (library_find.py),
newest first, at most :data:`library_find.FIND_MAX`, each pulled through the seat into
``<row home>/library/<kind>/candidates/`` and printed as its first and last paragraphs. The lead reads them and
judges which are finished papers of the kind and whose. ``examples-keep`` keeps one: the exact checks, the seat's
stock verb, the library read again, and the candidates folder deleted. A seat behind or an install not confirmed
is said in one line; the lead never waits. A row's find of a kind pulls once: a second find shows the same papers
(the ones still not held), so a seat behind never pulls them again. A kind name in the form of one there is
(library_find.form) is that kind; a new kind needs ``--new-kind`` and ``--describe``. Each row's candidates are its
own folder, deleted at the keep and when the row is settled (seat_home.drop_matter_side).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from document_deliverables.support import lead_says
from document_deliverables.support import library_find as F
from document_deliverables.support import stock_keeper_state as S

VERBS = ("examples-find", "examples-keep")


def folder(home: Path, key: str) -> Path:
    """The row's candidates of one kind (``key``: the kind as :func:`library_find.resolve` gave it)."""
    return home / "library" / key / F.CANDIDATES


def keeper_of(home: Path) -> Path:
    """The workspace's library keeper store, beside the row homes (``~/workrunner/library-keeper``)."""
    return S.home(home.parent)


def _stock(seat: Any) -> Any:
    from document_deliverables.support.seat_stock import StockSeat

    return StockSeat(seat)


def find(seat: Any, home: Path, kind: str, stock: Any = None) -> str:
    keeper = keeper_of(home)
    key, why = F.resolve(keeper, kind, new_kind=True)
    if not key:
        return why
    dest = folder(home, key)
    held, _c, _s, why = F._held(stock or _stock(seat), keeper)
    if why:
        return why
    got = {k: v for k, v in F.found(dest).items() if not {k, str(v.get("sha256"))} & held}
    if not got:  # this row's find of the kind is pulled once: a second find shows the same papers again
        F.drop(dest)
        rows, why = F.candidates(keeper, held, F.words_of(key))
        if why or not rows:
            print("NO CANDIDATES: the firm's listed papers hold no name like this kind; draft on from what you have")
            return why or "0"
        got = F.pull(seat, rows, dest)
        if not got:
            F.drop(dest)  # nothing is marked: the next find asks the seat again
            print("NO CANDIDATES PULLED: the seat gave none of the papers this time; draft on from what you have")
            return "none_pulled"
        F.save_found(dest, got)
    for c in got.values():
        print(F.show(c))
    new = "" if key in F.existing(keeper).values() else ' --new-kind --describe "<one line>"'
    print(
        f'KEEP ONE WITH: examples-keep <row> {key} <id> --attorney "<roster name>" --signed-as "<the line it signs with>" --why "<one line>"{new}'
    )
    return str(len(got))


def keep(
    seat: Any, home: Path, row: dict[str, Any], kind: str, fid: str, where: dict[str, Any], stock: Any = None
) -> str:
    from document_deliverables.support import row_library

    keeper = keeper_of(home)
    key, why = F.resolve(keeper, kind, bool(where.get("new_kind")))
    if not key:
        print(f"EXAMPLE refused {why}")
        if why == "unknown_kind":
            print(F.kinds_said(keeper) + "; name one of them, or ask for a new kind with --new-kind --describe")
        return why
    dest = folder(home, key)
    cand = F.found(dest).get(fid)
    if cand is None:
        return "not_from_this_find"
    said = F.keep(stock or _stock(seat), keeper, cand, str(where.get("attorney") or ""), key,
                  str(where.get("why") or ""), "lead", str(where.get("describe") or ""),
                  where.get("set_type") or None, new_kind=bool(where.get("new_kind")),
                  signed_as=str(where.get("signed_as") or ""), because=str(where.get("authored_because") or ""))  # fmt: skip
    print(f"EXAMPLE {said}")
    if said.startswith("refused "):  # the reason's own words; row_tools says what the verb's end means
        print(lead_says.row_line(said.split()[1]))
    if not said.startswith("kept"):
        if said.startswith("seat_behind"):  # the candidates stay: a second find in this row pulls nothing again
            print("THE SEAT HAS NOT TAKEN THE RELEASE THAT KEEPS THIS KIND: it is not kept; never wait on it")
        return said.split()[0]
    F.drop(dest)
    return row_library.library(seat, home, row, [key], str(where.get("signer") or ""))


def run(verb: str, seat: Any, home: Path, row: dict[str, Any], rest: list[str], where: dict[str, Any]) -> str:
    """The kind is every word but the id; the id is ``--id`` or, for a keep, the last word."""
    words, fid = list(rest), str(where.get("id") or "")
    if verb == "examples-find":
        return find(seat, home, " ".join(words)) if words else "usage"
    if not fid and len(words) >= 2:
        fid = words.pop()
    return keep(seat, home, row, " ".join(words), fid, where) if words and fid else "usage"


def drop_all(home: Path) -> None:
    """Every kind's candidates folder of the row deleted (a settled row keeps none of the firm's papers)."""
    for path in (home / "library").glob(f"*/{F.CANDIDATES}") if (home / "library").is_dir() else []:
        F.drop(path)


__all__ = ["VERBS", "drop_all", "find", "folder", "keep", "run"]
