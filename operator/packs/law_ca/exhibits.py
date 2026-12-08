"""Exhibits cut by code from the pages named: weighed before the cut, halved past the ceiling. One for the pack.

The pack may not import a PDF library, so the seat's driver cuts: the Doorway's ``cut_pages`` read gives
the path of a PDF of just the pages asked, copied as they are (``{matter, file, pages}``, or ``{matter,
pieces: [{file, pages}, ...]}`` for pages of several files one after another), and ``pdf_facts`` gives a
file's bytes and pages. Code keeps the PDF by path, so its bytes never cross the pipe.

Two guards against an exhibit a step may not keep (a delivered exhibit once came out at 362 MB where the
firm's was 54 MB, 2026-12-07):

- BEFORE any cut, the size is estimated from ``pdf_facts`` (a file's bytes per page times the pages asked),
  and pages whose estimate passes the ceiling are halved, and again, until each half's estimate fits;
- AFTER a cut, a PDF that still weighs more than the ceiling is cut again in halves, until each part fits.
  A single page past the ceiling comes back alone, for the caller to name or hold.

The chronology's exhibits (chronology/exhibits.py), a revision's (documents/revise/exhibits.py) and a first
draft's of discovery responses (discovery/exhibits.py) all cut here. Each passes the ceiling it keeps under.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, TypeVar

T = TypeVar("T")
#: The "file" of an exhibit's cover in a list of (file, page) pairs; its "page" is the exhibit's letter. As a
#: ``cut_pages`` piece it is ``{"cover": <letter>}``: the Doorway makes the cover (``exhibit_cover``).
COVER = "\x00cover"
_NUMBERED = re.compile(r"^Exhibit (\d+)\b")


def first_number(delivered_names: list[str]) -> int:
    """The number the first new exhibit takes: one past the highest already delivered."""
    found = [int(m.group(1)) for n in delivered_names if (m := _NUMBERED.match(n))]
    return max(found, default=0) + 1


def estimate(source_bytes: int, source_pages: int, asked: int, existing_bytes: int = 0) -> int:
    """What a cut will weigh, before it is made: the source's bytes per page times the pages asked, plus a
    delivered exhibit the pages go after."""
    return (source_bytes * asked) // max(source_pages, 1) + existing_bytes


def halves(pages: Sequence[T], weight: float | Callable[[T], float], ceiling: int) -> list[list[T]]:
    """``pages`` in halves, again and again, until each half's estimate fits ``ceiling``; one page stays one.

    ``weight``: a page's estimated bytes, the same for every page (a number), or per page (a callable).
    """
    each: Callable[[T], float] = weight if callable(weight) else (lambda _page: float(weight))
    if len(pages) <= 1 or sum(each(p) for p in pages) <= ceiling:
        return [list(pages)]
    half = len(pages) // 2
    return halves(pages[:half], weight, ceiling) + halves(pages[half:], weight, ceiling)


def cut(ctx: Any, matter: str, file: str, pages: list[int], ceiling: int) -> list[tuple[list[int], Path]]:
    """The PDF parts of one file's ``pages``, each within ``ceiling``; a single page over it comes back alone."""
    got = Path(str(ctx.read("cut_pages", {"matter": matter, "file": file, "pages": pages})["path"]))
    if got.stat().st_size <= ceiling or len(pages) == 1:
        return [(pages, got)]
    half = len(pages) // 2
    return cut(ctx, matter, file, pages[:half], ceiling) + cut(ctx, matter, file, pages[half:], ceiling)


def pieces_of(pages: Sequence[tuple[str, Any]]) -> list[dict[str, Any]]:
    """(file, page) pairs in order as ``cut_pages`` pieces: each run of one file's pages one piece."""
    out: list[dict[str, Any]] = []
    for file, page in pages:
        if file == COVER:
            out.append({"cover": page})
        elif out and out[-1].get("file") == file:
            out[-1]["pages"].append(page)
        else:
            out.append({"file": file, "pages": [page]})
    return out


def cut_across(
    ctx: Any, matter: str, pages: list[tuple[str, Any]], ceiling: int
) -> list[tuple[list[tuple[str, Any]], Path]]:
    """The PDF parts of pages from several files, in their order, each within ``ceiling`` (as ``cut``)."""
    pieces = pieces_of(pages)
    one = len(pieces) == 1 and "file" in pieces[0]
    query = {"matter": matter, **pieces[0]} if one else {"matter": matter, "pieces": pieces}
    got = Path(str(ctx.read("cut_pages", query)["path"]))
    if got.stat().st_size <= ceiling or len(pages) == 1:
        return [(pages, got)]
    half = len(pages) // 2
    return cut_across(ctx, matter, pages[:half], ceiling) + cut_across(ctx, matter, pages[half:], ceiling)
