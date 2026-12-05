"""The fact-list writer's extract chunks and its gap request. $0.

A packet is read in EXTRACT CHUNKS of at most ``levers.visit_extract_pages``
pages (``PAGES``), not whole: on a fixed answer key (2026-12-04) the facts the
list missed were almost all in visits read in large packets. A chunk is cut at
FILE and page boundaries, never inside a page; each opens with the packet's
own ``[visit ...]`` line, and a chunk that starts inside a FILE block repeats
that block's FILE header and its marker line (``[context ...]``,
``[addendum: ...]``), so every row still cites the file it was read from. A
lever of 0 reads the packet whole, as before.

THE GAP PASS (``levers.visit_gap_pass``, on unless false): after a chunk's
extract, one more request on the same pages lists the rows found so far
(``gap_request``) and asks only for the facts no listed row states
(``prompts/visit-gap-system.md``). Its rows are appended to the chunk's.
"""

from __future__ import annotations

import json
import math
import re
from typing import Any

from .facts_merge import Row

#: Pages an extract chunk holds at most (``levers.visit_extract_pages``); 0 reads a packet whole.
PAGES = 12
PAGES_LEVER, GAP_LEVER = "visit_extract_pages", "visit_gap_pass"
#: A page's characters, for pricing a packet's chunks before it is cut (``visit_price``).
CHARS_PER_PAGE = 2500
_FILE = re.compile(r"^=== FILE: .+ \(fileId [^)]*\) ===$")
_PAGE = re.compile(r"^\[p\.(\d+)\]")
_LISTED = "[rows already listed from these pages; return only facts none of them states]"


def pages_lever(cfg: Any) -> int:
    got = cfg.get("levers", PAGES_LEVER) if cfg is not None else None
    return int(got) if isinstance(got, int) and not isinstance(got, bool) and got >= 0 else PAGES


def gap_on(cfg: Any) -> bool:
    return (cfg.get("levers", GAP_LEVER) if cfg is not None else None) is not False


def _units(packet: str) -> tuple[str, list[tuple[str, str, str]]]:
    """(the packet's opening, [(FILE block head, page key, page text)]) in order."""
    lines = packet.splitlines()
    k = next((n for n, ln in enumerate(lines) if _FILE.match(ln.strip())), len(lines))
    opening, units = "\n".join(lines[:k]).rstrip() + "\n\n", []
    head: list[str] = []
    page: list[str] = []
    for ln in lines[k:]:
        if _FILE.match(ln.strip()) or _PAGE.match(ln.strip()):
            if page:
                units.append(("\n".join(head), f"{head[0]}|{page[0]}", "\n".join(page).rstrip()))
            head, page = ([ln] if _FILE.match(ln.strip()) else head), ([] if _FILE.match(ln.strip()) else [ln])
        elif page:
            page.append(ln)
        else:
            head.append(ln)
    if page:
        units.append(("\n".join(head), f"{head[0]}|{page[0]}", "\n".join(page).rstrip()))
    return opening, units


def chunks(packet: str, most: int = PAGES) -> list[str]:
    """The packet's extract chunks, each at most `most` pages; the packet itself when `most` is 0 or it fits."""
    opening, units = _units(packet)
    if most <= 0 or len({u[1] for u in units}) <= most:
        return [packet]
    out: list[list[tuple[str, str, str]]] = [[]]
    for u in units:
        if len({x[1] for x in out[-1]} | {u[1]}) > most:
            out.append([])
        out[-1].append(u)
    texts = []
    for group in out:
        body, cur = [], None
        for head, _key, text in group:
            if head != cur:
                body += ["", head] if body else [head]
                cur = head
            body.append(text)
        texts.append(opening + "\n".join(body).strip("\n") + "\n")
    return texts


def count(chars: int, most: int) -> int:
    """The chunks a packet of `chars` characters is projected to be read in."""
    return 1 if most <= 0 else max(1, math.ceil(chars / (most * CHARS_PER_PAGE)))


def gap_request(chunk: str, rows: list[Row]) -> str:
    """The chunk's pages, then the rows found so far on them."""
    listed = [{"id": r.id, "cat": r.cat, "fact": r.fact} for r in rows]
    return f"{chunk.rstrip()}\n\n{_LISTED}\n{json.dumps(listed, indent=1, ensure_ascii=False)}\n"


__all__ = ["CHARS_PER_PAGE", "GAP_LEVER", "PAGES", "PAGES_LEVER", "chunks", "count", "gap_on", "gap_request",
           "pages_lever"]  # fmt: skip
