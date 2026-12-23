"""The lead's two library verbs for a kind the library holds no example of (row_tools, 2026-12-22).

    row_tools examples-find <row> <kind>
    row_tools examples-keep <row> <kind> <id> --attorney "<roster name>" --why "<one line>" [--describe "<line>"]

``examples-find`` shows the firm's own Word papers whose names share a word with the kind (library_find.py),
newest first, at most :data:`library_find.FIND_MAX`, each pulled through the seat into
``<row home>/library/<kind>/candidates/`` and printed as its first and last paragraphs. The lead reads them and
judges which are finished papers of the kind and whose. ``examples-keep`` keeps one: the exact checks, the seat's
stock verb, the library read again, and the candidates folder deleted. A seat behind or an install not confirmed
is said in one line; the lead drafts on and never waits. The candidates folder is also deleted when the row is
settled (seat_home.drop_matter_side).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from workrunner_adapters import library_find as F
from workrunner_adapters import stock_keeper_state as S

VERBS = ("examples-find", "examples-keep")


def folder(home: Path, kind: str) -> Path:
    return home / "library" / (F.kind_key(kind) or "_") / F.CANDIDATES


def keeper_of(home: Path) -> Path:
    """The workspace's library keeper store, beside the row homes (``~/workrunner/library-keeper``)."""
    return S.home(home.parent)


def _stock(seat: Any) -> Any:
    from workrunner_adapters.seat_stock import StockSeat

    return StockSeat(seat)


def find(seat: Any, home: Path, kind: str, stock: Any = None) -> str:
    keeper, dest = keeper_of(home), folder(home, kind)
    key = F.kind_key(kind)
    if not key:
        return "no_kind"
    F.drop(dest)
    held, _c, _s, why = F._held(stock or _stock(seat), keeper)
    if why:
        return why
    rows, why = F.candidates(keeper, held, F.words_of(key))
    if why or not rows:
        print("NO CANDIDATES: the firm's listed papers hold no name like this kind; draft on from what you have")
        return why or "0"
    got = F.pull(seat, rows, dest)
    F.save_found(dest, got)
    for c in got.values():
        print(F.show(c))
    print(f'KEEP ONE WITH: examples-keep <row> {key} <id> --attorney "<roster name>" --why "<one line>"')
    return str(len(got))


def keep(
    seat: Any, home: Path, row: dict[str, Any], kind: str, fid: str, where: dict[str, Any], stock: Any = None
) -> str:
    from workrunner_adapters import row_library

    dest = folder(home, kind)
    cand = F.found(dest).get(fid)
    if cand is None:
        return "not_from_this_find"
    said = F.keep(stock or _stock(seat), keeper_of(home), cand, str(where.get("attorney") or ""), kind,
                  str(where.get("why") or ""), "lead", str(where.get("describe") or ""),
                  where.get("set_type") or None)  # fmt: skip
    print(f"EXAMPLE {said}")
    if not said.startswith("kept"):
        if said.startswith("seat_behind"):
            print("THE SEAT HAS NOT TAKEN THE RELEASE THAT KEEPS THIS KIND: draft from the candidate you read")
        return said.split()[0]
    F.drop(dest)
    return row_library.library(seat, home, row, [str(F.kind_key(kind))], str(where.get("signer") or ""))


def run(verb: str, seat: Any, home: Path, row: dict[str, Any], rest: list[str], where: dict[str, Any]) -> str:
    if verb == "examples-find":
        return find(seat, home, " ".join(rest)) if rest else "usage"
    return keep(seat, home, row, rest[0], rest[1], where) if len(rest) == 2 else "usage"


def drop_all(home: Path) -> None:
    """Every kind's candidates folder of the row deleted (a settled row keeps none of the firm's papers)."""
    for path in (home / "library").glob(f"*/{F.CANDIDATES}") if (home / "library").is_dir() else []:
        F.drop(path)


__all__ = ["VERBS", "drop_all", "find", "folder", "keep", "run"]
