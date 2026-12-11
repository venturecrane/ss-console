"""What code computes for the short form, exactly, before the composer runs (compose.py). $0, no model.

The delivered short form (2026-12-08, the workspace's structure in words): a title; "Records Reviewed and
Limitations" (bullets: files and pages, unreadable or image-read pages, notes); "1. Treatment Timeline" (gap
lines only); "2. Past Treatment History" (Medical Provider | Treatment Period | Visits | Reference); "3.
Diagnostic Highlights" (ICD Code | Description | First Diagnosed | Reference); "4. Medical Summary" (two
columns, no header row: the date and the provider; the visit's labelled paragraphs, cited "(Exhibit N - p.
M)"); "5. Exhibit List" (Exhibit No. | Description, one row per file).

The visits live in the MEDICAL SUMMARY, one row per visit. Everything here is code's; the composer only lays
it out and writes the prose the sections carry around it, and ``compose_check`` holds it to this:

* ``visits``: each visit in date order (undated last): its left cell (date, provider) and its entry's
  paragraphs with their citations turned into exhibit citations. A page cited is ``Exhibit N - p. M``, N the
  exhibit its file was cut into and M the page's place in that exhibit (an exhibit holds only the cited pages
  of its file, in order, across its parts);
* ``gaps``: the Treatment Timeline's lines, a gap wherever two consecutive dated visits are more than
  ``GAP_DAYS`` apart (or the base's or examples' own stated threshold);
* ``history``: one Past Treatment History row per provider: first to last date, visit count, exhibits;
* ``exhibit_rows``: one Exhibit List row per file;
* ``record_counts``: the counts the Records Reviewed section may state.
"""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path
from typing import Any

from packs.law_ca.chronology import entry_parts as EP, update, values
from packs.law_ca.chronology.facts.numbers import cite_text
from packs.law_ca.chronology.visit_write import NO_DATE

#: The marks the cite step put at the end of a row's summary, read back only for a row it wrote before it kept
#: them as the row's own ``marks``.
_MARKS = re.compile(r"(?:\s*\[[^\[\]]+\])+\s*$")
_MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()


def spoken(iso: str) -> str:
    """2025-03-04 as the gap line writes it: "Mar 4, 2025"."""
    y, m, d = (int(x) for x in iso.split("-"))
    return f"{_MONTHS[m - 1]} {d}, {y}"


def gap_lines(dates: list[str], threshold: int | None, incident: str | None) -> list[str]:
    """Every treatment gap the Treatment Timeline states: consecutive visit dates STRICTLY more than the seat's
    ``threshold`` days apart, the later visit after the ``incident`` date (care before it is ordinary care, not
    a break in the injury's treatment; jobs/medchron/timeline.py ``gaps``). None when the seat sets no threshold
    or the matter has no incident date: no gap is stated that the firm's own rule did not decide."""
    if threshold is None or not incident:
        return []
    known = sorted(set(d for d in dates if d))
    out = []
    for a, b in zip(known, known[1:], strict=False):
        days = (date.fromisoformat(b) - date.fromisoformat(a)).days
        if days > threshold and date.fromisoformat(b) > date.fromisoformat(incident):
            out.append(f"Treatment Gap  {spoken(a)} - {spoken(b)}  ({days} days)")
    return out


def number(exhibit: dict[str, Any]) -> int | None:
    """An exhibit's number as the exhibits step kept it; read from its name only for an exhibit kept before
    2026-12-10, which has none."""
    if type(exhibit.get("number")) is int:
        return int(exhibit["number"])
    m = re.match(r"Exhibit (\d+)", exhibit["name"])
    return int(m[1]) if m else None


def exhibit_pages(exhibits: list[dict[str, Any]]) -> dict[tuple[str, int], tuple[int, int]]:
    """Each cited (file, page) to (exhibit number, its page in that exhibit), parts counted as one exhibit."""
    out: dict[tuple[str, int], tuple[int, int]] = {}
    for x in exhibits:
        n = number(x)
        if n is None:
            continue
        have = sum(1 for (f, _), (k, _) in out.items() if f == x["file"] and k == n)
        for i, p in enumerate(x["pages"], start=have + 1):
            out[(x["file"], int(p))] = (n, i)
    return out


def exhibit_cites(para: EP.Para, pages_of: dict[tuple[str, int], tuple[int, int]]) -> str:
    """The paragraph with each file citation turned into its exhibit citation (a page no exhibit holds is dropped),
    spacing evened. Each citation is read from what code holds of it, never from its words."""

    def swap(c: EP.Cite) -> str:
        found = [pages_of[k] for k in sorted(c.pages, key=lambda k: (str(k[0]), k[1])) if k in pages_of]  # type: ignore[index]
        return cite_text(found) if found else ""

    return " ".join("".join(x if isinstance(x, str) else swap(x) for x in para.segments).split())


def paragraphs(entry: EP.Parts) -> list[tuple[str, EP.Para]]:
    """An entry's (heading, paragraph) pairs, its date and facility lines left out (``facts.write.entry``)."""
    return entry.paragraphs()


def _marks_of(cell: Any) -> str:
    """The marks at the end of a summary cell, for a row the cite step wrote before 2026-12-10 (no ``marks``)."""
    found = _MARKS.search(str(cell))
    return " ".join(found.group(0).split()) if found else ""


def visits(rows: list[dict[str, Any]], entries: list[dict[str, Any]], texts: dict[str, EP.Parts],
           pages_of: dict[tuple[str, int], tuple[int, int]], summary_column: int) -> list[dict[str, Any]]:  # fmt: skip
    """Each visit of the Medical Summary, in code's date order: left cell, paragraphs, allowed citations, and the
    marks the cite step set on its row ("[Read from the page image.]", "[Not confirmed against ...]"), which the
    right cell carries after its paragraphs."""
    by_id = {e["id"]: e for e in entries}
    out = []
    for r in update._sorted(rows):
        vid = r["entries"][0]
        e = by_id[vid]
        paras = [(h, exhibit_cites(p, pages_of)) for h, p in paragraphs(texts[vid])]
        allowed = sorted({pages_of[(c["file"], int(c["page"]))] for c in r["cites"] if (c["file"], int(c["page"])) in pages_of})  # fmt: skip
        left = [values.us_date(r["date"]) if r["date"] else NO_DATE, e["provider"] or ""]
        marks = " ".join(" ".join(r["marks"]).split()) if "marks" in r else _marks_of(r["cells"][summary_column])
        out.append({"vid": vid, "date": r["date"], "left": left, "paragraphs": paras, "exhibits": allowed,
                    "marks": marks})  # fmt: skip
    return out


def history(rows: list[dict[str, Any]]) -> list[list[str]]:
    """One Past Treatment History row per provider, in order of first visit: provider, period, visits, exhibits."""
    by: dict[str, list[dict[str, Any]]] = {}
    for v in rows:
        by.setdefault(v["left"][1], []).append(v)
    out = []
    for provider, vs in sorted(by.items(), key=lambda kv: min((v["date"] or "9999") for v in kv[1])):
        dated = sorted(v["date"] for v in vs if v["date"])
        period = f"{values.us_date(dated[0])} - {values.us_date(dated[-1])}" if dated else NO_DATE
        refs = sorted({n for v in vs for n, _ in v["exhibits"]})
        out.append([provider, period, str(len(vs)), ", ".join(f"Exhibit {n}" for n in refs)])
    return out


def exhibit_rows(exhibits: list[dict[str, Any]]) -> list[list[str]]:
    """One Exhibit List row per file: its number and the file it was cut from."""
    seen: dict[int, str] = {}
    for x in exhibits:
        n = number(x)
        if n is not None:
            seen.setdefault(n, Path(x["file"]).stem)
    return [[str(n), stem] for n, stem in sorted(seen.items())]


def record_counts(records: dict[str, Any]) -> list[str]:
    """The counts the Records Reviewed and Limitations section may state, as texts the value reader reads."""
    read = records.get("read") or []
    counts = [len(read), sum(int(f["pages"]) for f in read), *(int(f["pages"]) for f in read)]
    counts += [len(records.get(k) or []) for k in ("not_read", "set_aside", "duplicates", "left_out", "unshown")]
    return [str(c) for c in counts]


__all__ = ["exhibit_cites", "exhibit_pages", "exhibit_rows", "gap_lines", "history",
           "paragraphs", "record_counts", "spoken", "visits"]  # fmt: skip
