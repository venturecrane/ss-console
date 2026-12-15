"""Every file a chronology row cites is a file of the records: an invariant held at the cite step's start.

201146 (2026-12-10): a Medical Summary row cited "(FILE: <name> (1).pdf, p. ...)" in all ten of its paragraphs,
a file no step after cite holds (not grouped, not exhibited, not read, not set aside, not a recorded duplicate).
Its citations had no exhibit to land on, so every paragraph lost its citation and the layout check held the whole
chronology. A row may only cite files the records' inventory holds. A name it cites that is not one:

* a recorded duplicate (``pages`` ``duplicates``: the same bytes as a kept file) is cited as its kept twin;
* anything else drops the row, with its reason recorded, so the visit is named in the review notes as not
  written, never filed with a citation that lands nowhere. A name alone proves nothing: "X (1).pdf" may be a
  second, different file a pull renamed to avoid a clash, and mapped to "X.pdf" its citations would land on
  another file's pages. Only bytes the layout recorded as the same make two names one file.

The names are mapped in the rows' citations, the visits' own citations and the visits' texts alike.
"""

from __future__ import annotations

import re
from typing import Any

from packs.law_ca.chronology import entry_parts as EP
from packs.law_ca.chronology.facts.numbers import FILE_CITE, file_name

#: The recorded reason of a row dropped for citing a file the records do not hold.
NOT_IN_RECORDS = "cites_file_not_in_records"
#: The recorded reason of a row whose cited name stands for two listed files alike.
NAME_COLLISION = "cites_name_of_two_files"


def name_key(name: str) -> str:
    """A file name as a citation is compared with the records: its spacing collapsed and its capitals folded.
    A pull's stored name can carry two spaces where a citation written from it carries one (201146: the whole
    visit lost its citations over a double space)."""
    return " ".join(str(name).split()).casefold()


def by_key(names: set[str]) -> dict[str, str | None]:
    """Each name's key to the one stored name it stands for; None for a key two stored names share."""
    out: dict[str, str | None] = {}
    for n in sorted(names):
        k = name_key(n)
        out[k] = None if k in out and out[k] != n else n
    return out


def canonical(text: str, names: set[str]) -> str:
    """``text`` with each FILE citation naming the stored file it stands for (``name_key``); a name standing for
    none, or for two, is left as written."""
    keyed = by_key(names)

    def swap(m: re.Match[str]) -> str:
        stored = keyed.get(name_key(file_name(m.group(1))))
        return m.group(0).replace(m.group(1), stored, 1) if stored and stored != m.group(1) else m.group(0)

    return FILE_CITE.sub(swap, text)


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
    """The listed file ``name`` stands for (by ``name_key``: spacing and capitals aside), or None when the records
    hold no such file, or two files the key cannot tell apart."""
    if name in listed:
        return name
    stored = by_key(listed | set(dupes)).get(name_key(name))
    if stored is None:
        return None
    return stored if stored in listed else dupes.get(stored)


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
            keyed = by_key(listed | set(dupes))
            two = name_key(lost[0]) in keyed and keyed[name_key(lost[0])] is None
            why = NAME_COLLISION if two else NOT_IN_RECORDS
            dropped.append({"row": n, "entries": list(row.get("entries") or []), "file": lost[0], "why": why})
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


def mapped_parts(parts: EP.Parts, alias: dict[str, str]) -> EP.Parts:
    """A visit's parts with each citation's page of a mapped name on its listed file (``mapped_text`` for the
    parts the steps hand each other)."""
    if not alias:
        return parts

    def page(k: tuple[Any, int]) -> tuple[Any, int]:
        name = file_name(str(k[0]))
        return (alias[name], k[1]) if name in alias else k

    def seg(s: EP.Segment) -> EP.Segment:
        return EP.Cite(tuple(page(k) for k in s.pages), s.raw) if isinstance(s, EP.Cite) else s

    sections = [EP.Section(x.heading, [EP.Para([seg(s) for s in p.segments]) for p in x.paras], x.block)
                for x in parts.sections]  # fmt: skip
    return EP.Parts(parts.date, parts.facility, sections, parts.head)


__all__ = [
    "NAME_COLLISION",
    "NOT_IN_RECORDS",
    "by_key",
    "canonical",
    "mapped_parts",
    "name_key",
    "aliases",
    "hold_to_records",
    "mapped_text",
    "resolve",
]
