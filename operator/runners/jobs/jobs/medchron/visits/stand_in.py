"""Stand-in readers for the labeller, $0: each answers in the labeller's shape and
goes through the same acceptance code (``labels.Labeller``), so ``measure``
shows what the cut does with page labels before a paid request is sent.

* ``Code``: a page on which exactly one date code would accept is printed gets
  that date with role "service"; the facility is the page's letterhead
  (``signals.facility``); ``starts_document`` is the page-title test the cut
  falls back on (``sections.new_document``).
* ``Entries``: each delivered entry's date for the pages it cites, from the
  job's ``entries.md`` and ``merged.md`` (``(FILE: <name>, p. N)`` cites, and
  ``(Exhibit N - p. M)`` cites through ``exhibit_map.json``); a page two
  entries of different dates cite gets both. Facility and document start as
  ``Code``. A page no entry cites is not labelled.

The saved model answers stand-in is ``index.Saved``.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from ...filing import full_name
from .. import windows as WN
from . import labels as L, sections as SEC, signals as S

FILE_CITE = re.compile(r"\(FILE:\s*(?P<name>[^,()]+?)\s*,\s*pp?\.\s*(?P<pages>\d[\d,\s\-–]*)\)")
EXHIBIT_CITE = re.compile(r"\(Exhibit\s+(?P<ex>\d+)\s*-\s*pp?\.\s*(?P<pages>\d[\d,\s\-–]*)\)")


def pages_of(spec: str) -> list[int]:
    out: list[int] = []
    for part in re.split(r"\s*,\s*", spec.strip()):
        a, _, b = part.replace("–", "-").partition("-")
        if a.strip().isdigit():
            lo = int(a)
            hi = int(b) if b.strip().isdigit() else lo
            out += list(range(lo, min(hi, lo + 500) + 1))
    return out


class _Pages(L.Labeller):
    """Facility and document start as the cut itself reads them."""

    def __call__(self, f: dict[str, Any], pages: list[WN.Page], canon: Any = None) -> dict[int, L.Label]:
        self.canon, self.mast, self.title = canon, SEC.masthead(pages), None
        return super().__call__(f, pages, canon)

    def row(self, pg: WN.Page, dates: list[str]) -> dict[str, Any]:
        fac = S.facility(pg.text, self.canon) or None
        top = [t for t in pg.text.split("\n") if t.strip()][: SEC.TOP_LINES]
        named = SEC.page_title(top, self.mast, fac)
        starts = SEC.new_document(named, self.title, False)
        if named and not SEC.CONTINUED.search(named):
            self.title = named
        return {
            "page": pg.number,
            "service_dates": [{"as_printed": d, "role": "service", "line": ""} for d in dates],
            "facility": fac or "",
            "starts_document": starts,
        }


class Code(_Pages):
    def answers(self, f: dict[str, Any], batch: list[WN.Page]) -> dict[int, dict[str, Any]]:
        out = {}
        for pg in batch:
            printed = {d for ln in S.clean(pg.text).splitlines() for d in S.dates_in(ln)}
            ok = sorted(d for d in printed if L.acceptable(d, pg.text, self.dob, None))
            out[pg.number] = self.row(pg, ok if len(ok) == 1 else [])
        return out


def entry_cites(run_dir: Path) -> dict[tuple[str, int], set[str]]:
    """(file name, page) -> the dates of the delivered entries citing it."""
    from ...stages import scope

    try:
        ex = json.loads((run_dir / "exhibit_map.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        ex = {}
    by_ex = {int(n): name for name, n in ex.items()} if isinstance(ex, dict) else {}
    text = "\n\n".join(
        (run_dir / n).read_text(encoding="utf-8") for n in ("entries.md", "merged.md") if (run_dir / n).is_file()
    )
    out: dict[tuple[str, int], set[str]] = {}
    for e in scope.split_entries(text):
        for m in FILE_CITE.finditer(e["text"]):
            for p in pages_of(m["pages"]):
                out.setdefault((m["name"].strip(), p), set()).add(e["iso"])
        for m in EXHIBIT_CITE.finditer(e["text"]):
            name = str(by_ex.get(int(m["ex"])) or "")
            for p in pages_of(m["pages"]) if name else []:
                out.setdefault((name, p), set()).add(e["iso"])
    return out


class Entries(_Pages):
    def __init__(self, run_dir: Path, dob: str | None = None) -> None:
        super().__init__(dob)
        self.cites = entry_cites(Path(run_dir))

    def answers(self, f: dict[str, Any], batch: list[WN.Page]) -> dict[int, dict[str, Any]]:
        name = full_name(f)
        out = {}
        for pg in batch:
            got = self.cites.get((name, pg.number))
            if got:
                out[pg.number] = self.row(pg, sorted(got))
        return out
