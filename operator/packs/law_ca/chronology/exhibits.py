"""The exhibits: one PDF per records file, of exactly the pages the chronology cites from it.

Code chooses the pages (the cited pages of the client's, in page order); the seat's driver cuts them, since
the pack may not import a PDF library: the Doorway's ``cut_pages`` read gives the path of a PDF of just
those pages. Code keeps it by path (the bytes never cross the pipe). A cut larger than a step may keep is
cut again in two halves, and again, until each part fits; a single page larger than that is not made and
is named in the review notes.

Exhibits are numbered in the order their files are first cited. An update numbers on from the highest
exhibit number already in the delivered folder.
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path
from typing import Any

from workrunner.api import MAX_KEPT_BYTES

_NUMBERED = re.compile(r"^Exhibit (\d+)\b")


def cited_pages(rows: list[dict[str, Any]]) -> dict[str, list[int]]:
    """Each cited file with its cited pages, files in first-cited order."""
    out: dict[str, set[int]] = {}
    for row in rows:
        for c in row["cites"]:
            out.setdefault(c["file"], set()).add(int(c["page"]))
    return {f: sorted(p) for f, p in out.items()}


def first_number(delivered_names: list[str]) -> int:
    """The number the first new exhibit takes: one past the highest already delivered."""
    found = [int(m.group(1)) for n in delivered_names if (m := _NUMBERED.match(n))]
    return max(found, default=0) + 1


def _cut(ctx: Any, matter: str, file: str, pages: list[int]) -> list[tuple[list[int], Path]]:
    """The PDF parts of ``pages``, each within the keep ceiling; a single page over it comes back alone."""
    got = Path(str(ctx.read("cut_pages", {"matter": matter, "file": file, "pages": pages})["path"]))
    if got.stat().st_size <= MAX_KEPT_BYTES or len(pages) == 1:
        return [(pages, got)]
    half = len(pages) // 2
    return _cut(ctx, matter, file, pages[:half]) + _cut(ctx, matter, file, pages[half:])


def make(ctx: Any, matter: str, rows: list[dict[str, Any]], names: dict[str, str], start: int) -> dict[str, Any]:
    """Every exhibit, kept: ``{"exhibits": [{name, sha256, size, file, pages}], "too_large": [...]}``."""
    made: list[dict[str, Any]] = []
    too_large: list[dict[str, Any]] = []
    scratch = Path(str(ctx.scratch()))
    for n, (file, pages) in enumerate(cited_pages(rows).items(), start=start):
        parts = _cut(ctx, matter, file, pages)
        for k, (part_pages, path) in enumerate(parts, start=1):
            if path.stat().st_size > MAX_KEPT_BYTES:
                too_large.append({"file": file, "page": part_pages[0]})
                continue
            stem = Path(file).stem
            label = names["exhibit"] if len(parts) == 1 else names["exhibit_part"]
            name = label.format(number=n, file=stem, part=k)
            local = f"exhibit-{n}-{k}.pdf"  # a plain name in scratch; the exhibit's own may hold any character
            shutil.copyfile(path, scratch / local)
            ref = dict(ctx.keep_file(name, local))
            made.append({**ref, "file": file, "pages": part_pages})
    return {"exhibits": made, "too_large": too_large}
