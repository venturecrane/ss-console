"""One read run's events.json, as code takes it: each dated event the run names, per matter of its batch, in the
shape the seat's deciding code reads (runners/jobs/jobs/litigation/decide.py ``naming_from``). Pure: no ctx,
no I/O.

A read only NAMES: what happened, whose it is, its date, and the file, page and words it rests on. Nothing
here judges an event. A naming whose document is not one of its matter's keeps no file, so the deciding code
counts it as named and failing its check, never as a vote. ``disagreed`` is only whether a third read runs:
the deciding code compares parties by its own identity rule, so a spelling difference here costs one more
read, never a wrong date.
"""

from __future__ import annotations

import re
from typing import Any

#: What a read may name (decide.py ``WHATS``): the complaint, each court event, each defendant's events
#: (vocab.DEFENDANT_EVENTS) and each discovery set's dates.
COURT = ("trial", "pretrial", "msc", "cmc", "hearing")
DEFENDANT = (
    "served", "answered", "sent_for_service", "appeared", "service_rejected", "dismissed", "settled", "dropped",
    "default_entered", "default_set_aside",
)  # fmt: skip
DISCOVERY = ("discovery_propounded", "discovery_served_on_client", "responses_served")
WHATS = frozenset(("complaint_filed", *COURT, *DEFENDANT, *DISCOVERY))
STATES = ("set", "vacated", "continued")
#: The most events one read may name for one matter; a read past it keeps its first ones.
MAX_EVENTS = 120
MAX_QUOTE = 600
MAX_NAME = 200


class ReadUnusable(ValueError):
    """The run's file is not the events.json the brief asks for: no ``matters`` list."""


def _text(value: Any, most: int) -> str:
    return value.strip()[:most] if isinstance(value, str) else ""


def naming(raw: Any, docs: dict[int, dict[str, Any]]) -> dict[str, Any] | None:
    """One event as a read names it, or None when it names nothing this list prints. ``docs``: the matter's
    documents by their number in the batch's index."""
    if not isinstance(raw, dict) or raw.get("what") not in WHATS:
        return None
    n = raw.get("doc")
    doc = docs.get(n) if type(n) is int else None
    page = raw.get("page")
    out: dict[str, Any] = {
        "what": str(raw["what"]),
        "date": raw["date"] if isinstance(raw.get("date"), str) else None,
        "file_id": str(doc["file_id"]) if doc else None,
        "page": page if type(page) is int and page >= 1 else None,
        "quote": _text(raw.get("quote"), MAX_QUOTE),
        "party": _text(raw.get("party"), MAX_NAME),
        "set": _text(raw.get("set"), MAX_NAME),
    }
    if out["what"] in COURT:
        out["state"] = raw.get("state") if raw.get("state") in STATES else ""
    return out


def parse(raw: Any, index: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """matter -> every event the run names for it, for each matter of the index the run gives an entry for.
    A matter the run gives no entry for is left out (the caller counts it as not read by this run)."""
    if not isinstance(raw, dict) or not isinstance(raw.get("matters"), list):
        raise ReadUnusable("events.json holds no matters list")
    by_matter = {str(m["matter"]): {int(d["doc"]): d for d in m["docs"]} for m in index}
    out: dict[str, list[dict[str, Any]]] = {}
    for entry in raw["matters"]:
        if not isinstance(entry, dict) or not isinstance(entry.get("events"), list):
            continue
        key = str(entry.get("matter") or "")
        if key not in by_matter or key in out:
            continue
        named = (naming(e, by_matter[key]) for e in entry["events"])
        out[key] = [n for n in named if n is not None][:MAX_EVENTS]
    return out


def _norm(value: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(value or "").lower())


def keys(named: list[dict[str, Any]]) -> set[tuple[str, ...]]:
    """What a read says about one matter, citation aside: each event, whose, which set, its date and state."""
    return {(n["what"], _norm(n["party"]), _norm(n["set"]), str(n["date"]), str(n.get("state") or "")) for n in named}


def disagreed(a: list[dict[str, Any]], b: list[dict[str, Any]]) -> bool:
    """Whether two reads of one matter differ on any event, so a third read is asked for."""
    return keys(a) != keys(b)


__all__ = ["MAX_EVENTS", "ReadUnusable", "WHATS", "disagreed", "keys", "naming", "parse"]
