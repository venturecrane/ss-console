"""Every file a chronology row cites is a file of the records: an invariant held at the cite step's start.

201146 (2026-12-10): a Medical Summary row cited "(FILE: <name> (1).pdf, p. ...)" in all ten of its paragraphs,
a file no step after cite holds (not grouped, not exhibited, not read, not set aside, not a recorded duplicate).
Its citations had no exhibit to land on, so every paragraph lost its citation and the layout check held the whole
chronology. A row may only cite files the records' inventory holds. A name it cites that is not one:

* a recorded duplicate (``pages`` ``duplicates``: the same bytes as a kept file) is cited as its kept twin;
* the same name with a copy suffix (" (1)", " (2)") before its extension, when the name without it is listed, is
  cited as that file (a copy of one file, as a download names it twice);
* anything else drops the row, with its reason recorded, so the visit is named in the review notes as not
  written, never filed with a citation that lands nowhere.

The names are mapped in the rows' citations, the visits' own citations and the visits' texts alike.
"""

from __future__ import annotations

import re
from typing import Any

from packs.law_ca.chronology.facts.numbers import FILE_CITE, file_name

#: A copy's suffix before a file's extension: "Notes (1).pdf".
COPY = re.compile(r"\s*\(\d+\)(?=\.[A-Za-z0-9]{1,5}$)")
#: The recorded reason of a row dropped for citing a file the records do not hold.
NOT_IN_RECORDS = "cites_file_not_in_records"


def aliases(planned: dict[str, Any]) -> dict[str, str]:
    """Each name a row may cite in place of a listed file: a recorded duplicate's name, its kept file's."""
    by_id = {f.get("file_id"): f["file"] for f in planned["inventory"] if f.get("file_id")}
    out = {}
    for d in planned.get("duplicates") or []:
        kept = by_id.get(d.get("duplicate_of"))
        if kept and d.get("file"):
            out[str(d["file"])] = kept
    return out


def resolve(name: str, listed: set[str], dupes: dict[str, str]) -> str | None:
    """The listed file ``name`` stands for, or None when the records hold no such file."""
    if name in listed:
        return name
    if name in dupes:
        return dupes[name]
    plain = COPY.sub("", name)
    return plain if plain != name and plain in listed else None


def _named(entry: dict[str, Any], text: str) -> set[str]:
    return {str(c["file"]) for c in entry.get("cites") or []} | {file_name(n) for n, _ in FILE_CITE.findall(text)}


def hold_to_records(
    rows: list[dict[str, Any]], entries: list[dict[str, Any]], texts: dict[str, str], planned: dict[str, Any]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, str], list[dict[str, Any]]]:
    """The rows whose every cited file the records hold (names mapped), the entries with their citations mapped,
    each mapped name to its listed file, and each row dropped with its reason."""
    listed = {f["file"] for f in planned["inventory"]}
    dupes = aliases(planned)
    by_id = {e["id"]: e for e in entries}
    alias: dict[str, str] = {}
    kept, dropped = [], []
    for n, row in enumerate(rows, start=1):
        named = {str(c["file"]) for c in row.get("cites") or []}
        for i in row.get("entries") or []:
            named |= _named(by_id.get(i) or {}, texts.get(i, ""))
        lost = sorted(f for f in named if resolve(f, listed, dupes) is None)
        if lost:
            dropped.append(
                {"row": n, "entries": list(row.get("entries") or []), "file": lost[0], "why": NOT_IN_RECORDS}
            )
            continue
        alias |= {f: str(resolve(f, listed, dupes)) for f in named if f not in listed}
        kept.append(row)
    fixed = [{**e, "cites": [{**c, "file": alias.get(str(c["file"]), c["file"])} for c in e.get("cites") or []]}
             for e in entries]  # fmt: skip
    return kept, fixed, alias, dropped


def mapped_text(text: str, alias: dict[str, str]) -> str:
    """A visit's text with each FILE citation of a mapped name naming its listed file."""

    def swap(m: re.Match[str]) -> str:
        name = file_name(m.group(1))
        return m.group(0).replace(m.group(1), alias[name], 1) if name in alias else m.group(0)

    return FILE_CITE.sub(swap, text)


__all__ = ["COPY", "NOT_IN_RECORDS", "aliases", "hold_to_records", "mapped_text", "resolve"]
