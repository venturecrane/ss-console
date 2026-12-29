"""One reader's lists.json, as code takes it: its matter's finished list of events and what the reader set aside,
in the shape the seat's record takes (runners/tasks/tasks/negotiation/enter_record.py). Pure: no ctx, no I/O.

Nothing here judges an entry: every value goes on as the reader gave it, a document's number turned into its
file id, and the seat holds each entry to the papers (tasks/negotiation/votes.py). A place that names no document
of the entry's own matter names nothing, which the seat counts against the entry. An answer without its
matter, or that is not the lists the brief asks for, is no answer: one reader's silence must never pass for
"nothing here".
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


def parse(raw: Any, index: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """``{"events", "set_aside"}`` of the one matter ``index`` holds; ``ReadUnusable`` when ``raw`` is not that."""
    given = raw.get("matters") if isinstance(raw, dict) else None
    mid = str(index[0]["matter"])
    if not isinstance(given, list) or [m.get("matter") if isinstance(m, dict) else None for m in given] != [mid]:
        raise ReadUnusable("lists.json is not the lists of the matter the index holds")
    files = {int(d["doc"]): str(d["file_id"]) for d in index}
    out: dict[str, list[dict[str, Any]]] = {}
    for k in LISTS:
        entries = given[0].get(k)
        if not isinstance(entries, list) or not all(isinstance(e, dict) for e in entries):
            raise ReadUnusable(f"lists.json: the matter's {k} is not a list of entries")
        out[k] = [_entry(e, files) for e in entries]
    return out


__all__ = ["LISTS", "MAX_ENTRIES", "ReadUnusable", "parse"]
