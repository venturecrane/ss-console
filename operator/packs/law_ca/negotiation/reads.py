"""One reader's lists.json, as code takes it: each matter's finished list of events and what the reader set aside,
in the shape the seat's record takes (runners/jobs/jobs/negotiation/enter_record.py). Pure: no ctx, no I/O.

Nothing here judges an entry: every value goes on as the reader gave it, a document's number turned into its
file id, and the seat holds each entry to the papers (jobs/negotiation/votes.py). A place that names no document
of the entry's own matter names nothing, which the seat counts against the entry. An answer that leaves out a
matter, or is not the lists the brief asks for, is no answer: the silence of one reader about a matter must
never pass for "nothing here".
"""

from __future__ import annotations

from typing import Any

#: The most entries of either kind one reader lists for one matter: the seat refuses a record past it
#: (enter_record.py ``MAX_ENTRIES``).
MAX_ENTRIES = 60
LISTS = ("events", "set_aside")


class ReadUnusable(ValueError):
    """The run's file is not the lists.json the brief asks for."""


def _place(raw: Any, files: dict[int, str]) -> dict[str, Any] | None:
    """``{"doc", "message"}`` as ``{"file", "message"}``, or None when it names no document of the matter."""
    if not isinstance(raw, dict) or type(raw.get("doc")) is not int or type(raw.get("message")) is not int:
        return None
    file = files.get(raw["doc"])
    return {"file": file, "message": raw["message"]} if file else None


def _entry(raw: dict[str, Any], files: dict[int, str]) -> dict[str, Any]:
    given = raw.get("sources")
    places = [_place(s, files) for s in (given if isinstance(given, list) else [])]
    out = {**raw, "sources": [p for p in places if p is not None]}
    if isinstance(raw.get("sent"), dict):
        sent = {k: v for k, v in raw["sent"].items() if k not in ("doc", "message")}
        out["sent"] = {**sent, **(_place(raw["sent"], files) or {})}
    return out


def parse(raw: Any, index: list[dict[str, Any]]) -> dict[str, dict[str, list[dict[str, Any]]]]:
    """matter id -> ``{"events": [...], "set_aside": [...]}`` for every matter of the batch's index."""
    if not isinstance(raw, dict) or not isinstance(raw.get("matters"), list):
        raise ReadUnusable("lists.json holds no matters list")
    files: dict[str, dict[int, str]] = {}
    for d in index:
        files.setdefault(str(d["matter"]), {})[int(d["doc"])] = str(d["file_id"])
    out: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for one in raw["matters"]:
        mid = str(one.get("matter") or "") if isinstance(one, dict) else ""
        if mid not in files:
            raise ReadUnusable("lists.json names a matter the index does not")
        held = out.setdefault(mid, {k: [] for k in LISTS})
        for k in LISTS:
            entries = one.get(k)
            if not isinstance(entries, list) or not all(isinstance(e, dict) for e in entries):
                raise ReadUnusable(f"lists.json: a matter's {k} is not a list of entries")
            held[k] += [_entry(e, files[mid]) for e in entries]
    if set(out) != set(files) or any(len(x) > MAX_ENTRIES for held in out.values() for x in held.values()):
        raise ReadUnusable(f"lists.json leaves out a matter, or lists more than {MAX_ENTRIES} entries for one")
    return out


__all__ = ["LISTS", "MAX_ENTRIES", "ReadUnusable", "parse"]
