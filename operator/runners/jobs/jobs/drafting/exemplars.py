"""Which of the firm's own finished documents a draft takes its format and voice from.

``classes.<cls>.exemplars`` in ``drafting-firm.yaml`` lists the firm's finished
documents of a class. One discovery class covers several kinds of set (a
response class: special interrogatories, requests for production, requests for
admission, form interrogatories; the propounded class: the first three), and a
response to requests for admission is not written like a response to requests
for production. So an entry is either

* a path (``"exemplars/a.docx"``): untagged, as before 2026-12-03, or
* ``{path, set_type}``: the firm's document of that one kind of set. Only the
  two discovery classes take a tag, and only a set type the class drafts
  (``set_items.WORDS`` for the propounded class, ``set_types.SET_TYPES`` for
  the response class). Mixed lists are allowed; a path is listed once.

``pick`` chooses for one unit drafting set type T: the entries tagged T, then
the untagged ones, in the order authored (``compose.EXEMPLARS_USED`` of them
are read). A list where every entry is tagged and none is tagged T gives NO
exemplar: another kind's paper would teach the wrong form. The attorney notes
say so in one code-written line (``note``). An untagged list is picked whole,
whatever the set type: the exact list, and so the exact prompt, of before.
A unit with no set type (a brief, a memo, an outline) reads the untagged list.
"""

from __future__ import annotations

from typing import Any

from . import set_items
from .set_types import SET_TYPES

#: The classes whose exemplars may carry a set type, and the set types each drafts.
SET_CLASSES: dict[str, tuple[str, ...]] = {
    "discovery_set": tuple(set_items.WORDS),
    "discovery_response": tuple(SET_TYPES),
}
ENTRY_KEYS = frozenset({"path", "set_type"})


def path_of(entry: Any) -> str:
    """The entry's path, relative to the inputs directory."""
    return str(entry["path"]) if isinstance(entry, dict) else str(entry)


def _type_of(entry: Any) -> str | None:
    return str(entry["set_type"]) if isinstance(entry, dict) else None


def _entry_error(cls: str, at: str, entry: Any) -> tuple[str | None, str | None]:
    """(the problem, or None; the entry's path when it has a usable one)."""
    if isinstance(entry, dict):
        allowed = SET_CLASSES.get(cls)
        if set(entry) != ENTRY_KEYS:
            return f"{at}: expected a path or exactly {{path, set_type}}", None
        if allowed is None:
            return f"{at}.set_type: only {list(SET_CLASSES)} exemplars carry a set type", None
        if not isinstance(entry["set_type"], str) or entry["set_type"] not in allowed:
            return f"{at}.set_type: expected one of {list(allowed)}", None
        entry = entry["path"]
    if not isinstance(entry, str) or not entry.strip():
        return f"{at}: expected a path", None
    return None, entry


def validate(cls: str, entries: Any) -> list[str]:
    """Every problem with ``classes.<cls>.exemplars``; empty means valid."""
    where = f"classes.{cls}.exemplars"
    if not isinstance(entries, list):
        return [f"{where}: expected a list of paths"]
    out: list[str] = []
    seen: set[str] = set()
    for i, entry in enumerate(entries):
        problem, path = _entry_error(cls, f"{where}[{i}]", entry)
        if problem:
            out.append(problem)
        elif path in seen:
            out.append(f"{where}[{i}]: {path} is listed twice")
        else:
            seen.add(str(path))
    return out


def pick(entries: list[Any], cls: str, set_type: str | None) -> list[str]:
    """The paths a unit of ``cls`` drafting ``set_type`` learns from, best first."""
    kind = set_type if cls in SET_CLASSES else None
    tagged = [path_of(e) for e in entries if kind is not None and _type_of(e) == kind]
    return tagged + [path_of(e) for e in entries if _type_of(e) is None]


def note(entries: list[Any], cls: str, set_type: str | None) -> list[str]:
    """The attorney's line when the firm has exemplars of this class but none of
    this unit's kind; ``[]`` otherwise (an empty list says nothing, as before)."""
    if not entries or pick(entries, cls, set_type):
        return []
    label = SET_TYPES[set_type][0].lower() if set_type in SET_TYPES else ""
    kind = f"responses to {label}" if label and cls == "discovery_response" else label or "document of this kind"
    return [f"The firm's own files had no finished {kind} to model this draft on, so it follows the house style alone."]
