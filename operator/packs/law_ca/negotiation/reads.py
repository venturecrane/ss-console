"""One read run's events.json, as code takes it: each event the run names, per document, in the shape the
seat's deciding code reads (runners/jobs/jobs/negotiation/named.py). Pure: no ctx, no I/O.

A read NAMES the message that makes the event and its sentence, with the reader's kind, amount and party,
and, on the instructions a current seat asks for (job.py ``BRIEFS``), what it judges about it from closed
sets with the document's words it went by. Nothing here judges an event; a naming that is not well formed is kept as one that names no message
(``message`` -1), which the deciding code counts as that read's failed check, never as a vote.
"""

from __future__ import annotations

from typing import Any

#: The kinds a read may name (decide.py ``OUR_KINDS``, ``THEIR_KINDS``, ``EITHER`` and ``ACCEPTANCE``).
KINDS = frozenset(
    {"demand", "998_offer_by_us", "offer", "998_offer_to_us", "policy_limits_tender", "counter_offer", "acceptance"}
)
#: A naming that names no message of its document.
NO_MESSAGE = -1
MAX_SENTENCE = 2000
#: The most events one read may name in one document: the seat writer refuses a record past it
#: (runners/jobs/jobs/negotiation/enter_record.py ``MAX_EVENTS``), so a read past it keeps its first ones.
MAX_EVENTS = 40
MAX_BY = 200


class ReadUnusable(ValueError):
    """The run's file is not the events.json the brief asks for: no ``documents`` list."""


def _int(value: Any) -> int | None:
    return value if type(value) is int else None


def _amount(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
        return None
    return float(value)


def _range(doc: dict[str, Any]) -> tuple[int, int]:
    """(one past the last message number an index entry holds, the first): the whole document, or its part's."""
    count = int(doc["messages"])
    first, last = doc.get("first_message"), doc.get("last_message")
    if type(first) is not int or type(last) is not int:
        return count, 0
    return min(last + 1, count), first


#: Each answer a read rests on the document's words: its key in the event, and the key of its value.
SAID = (("from", "who"), ("to", "who"), ("about", "matter"))


def _said(raw: Any, key: str) -> dict[str, Any]:
    """One answer and its words, as given; one left out or malformed is empty, which the seat counts against
    the read, never as a vote."""
    raw = raw if isinstance(raw, dict) else {}
    value, words = raw.get(key), raw.get("words")
    return {
        key: value[:MAX_BY] if isinstance(value, str) else "",
        "words": words[:MAX_SENTENCE] if isinstance(words, str) else "",
    }


def judged(raw: dict[str, Any]) -> dict[str, Any]:
    """What a read judges about an event (named.py's shape): the words that state its amount, when its message is
    dated, who made it and to whom, the matter it is about, whether it is a draft, and, by its kind, the figure stated, what shows a figure was sent, whether an
    acceptance plainly accepts and the date of the demand it answers."""
    out: dict[str, Any] = {k: _said(raw.get(k), key) for k, key in SAID}
    out["dated"] = raw["dated"][:MAX_BY] if isinstance(raw.get("dated"), str) else ""
    out["amount_words"] = raw["amount_words"][:MAX_SENTENCE] if isinstance(raw.get("amount_words"), str) else ""
    out["draft"] = raw.get("draft") if isinstance(raw.get("draft"), bool) else None
    if raw["kind"] == "acceptance":
        out["accepts"] = raw.get("accepts") if isinstance(raw.get("accepts"), bool) else None
        if isinstance(raw.get("answers"), dict):
            out["answers"] = _said(raw["answers"], "date")
        return out
    out["figure"] = str(raw.get("figure") or "")[:MAX_BY]
    if isinstance(raw.get("sent"), dict):
        out["sent"] = {**_said(raw["sent"], "by"), "message": _int(raw["sent"].get("message"))}
    return out


def naming(raw: Any, messages: int, joint: bool = False, first: int = 0, judges: bool = False) -> dict[str, Any] | None:
    """One event as a read names it, or None when it is not an event at all (no kind the brief lists). On a
    matter with more than one plaintiff (``joint``: the index lists its plaintiffs) it carries the read's
    ``plaintiff``, the name it gives or None (joint or not stated): the seat enters the event on the tab two
    of the three reads' names match, or marked joint on the first tab (runners/jobs/jobs/negotiation/joint.py).
    A message number is the document's own, kept only when it is in ``first`` up to (not including)
    ``messages``: a part of a long document holds only some of its messages (batches.py ``entries``). ``judges``: the brief asked for ``judged``."""
    if not isinstance(raw, dict) or raw.get("kind") not in KINDS:
        return None
    n = _int(raw.get("message"))
    sentence = raw.get("sentence")
    out = {
        "message": n if n is not None and max(first, 0) <= n < messages else NO_MESSAGE,
        "sentence": sentence[:MAX_SENTENCE] if isinstance(sentence, str) else "",
        "kind": str(raw["kind"]),
        "amount": _amount(raw.get("amount")),
        "by": str(raw.get("by") or "")[:MAX_BY],
    }
    if judges:
        out |= judged(raw)
    if joint:
        who = raw.get("plaintiff")
        out["plaintiff"] = who.strip()[:MAX_BY] or None if isinstance(who, str) else None
    return out


def parse(raw: Any, index: list[dict[str, Any]], judges: bool = False) -> dict[str, list[dict[str, Any]]]:
    """file_id -> every event the run names in that document (an empty list for a document it names none
    in). A document the run gives no entry for names nothing; an entry for a document not in the index is
    dropped. A document read in parts has an entry per part, each with the same file id and the message numbers
    it holds (``first_message``, ``last_message``): every part's namings go to the one file id."""
    if not isinstance(raw, dict) or not isinstance(raw.get("documents"), list):
        raise ReadUnusable("events.json holds no documents list")
    by_doc = {int(d["doc"]): d for d in index}
    out: dict[str, list[dict[str, Any]]] = {str(d["file_id"]): [] for d in index}
    for entry in raw["documents"]:
        if not isinstance(entry, dict):
            continue
        key = _int(entry.get("doc"))
        doc = by_doc.get(key) if key is not None else None
        if doc is None or not isinstance(entry.get("events"), list):
            continue
        end, first = _range(doc)
        named = (naming(e, end, bool(doc.get("plaintiffs")), first, judges) for e in entry["events"])
        kept = out[str(doc["file_id"])]
        kept.extend(n for n in named if n is not None)
        del kept[MAX_EVENTS:]
    return out


__all__ = ["KINDS", "MAX_EVENTS", "NO_MESSAGE", "ReadUnusable", "judged", "naming", "parse"]
