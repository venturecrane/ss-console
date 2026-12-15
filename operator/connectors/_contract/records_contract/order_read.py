"""The request planner's v4 read of which sets each party gets: its shape, each value normalised.

Split out of records_contract/order.py (2026-12-13, PR #4611); order.py re-exports every public name here. The
read declares, in place of ``scope.set_types`` and ``form_interrogatories``, one entry per set type the firm's
words mention, a general ask with no set named, and how an answer to the firm's question changes the request.
Code here checks only the shape; the order carries the read as given (``order["read"]``) and the kind that
makes the sets decides the lines from it (packs/law_ca/documents/sets_decided.py).

Standard library only.
"""

from __future__ import annotations

from typing import Any

#: The v4 read's keys: one entry per set type mentioned, a general ask, how an answer changes it.
READ_KEYS = ("sets", "general", "answer_mode")
#: Each v4 set entry's keys.
SET_KEYS = ("set_type", "for", "for_quote", "not_for", "not_for_quote")
#: How an answer to the firm's question changes the request's sets: adds to them, or replaces them.
ANSWER_MODES = ("adds", "replaces")


def is_v4(answer: Any) -> bool:
    """A read of brief v4: it declares ``sets`` in place of ``scope.set_types``."""
    return isinstance(answer, dict) and "sets" in answer


_BAD = object()


def _quote(value: Any) -> Any:
    """A quote: a string kept as given ("" is none), None, or a wrong shape."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    return value if isinstance(value, str) else _BAD


def _who(value: Any) -> Any:
    """A list of parties: "all" in any case or spacing, a list of names trimmed (blank names dropped), None for
    "", [] and null; a wrong shape otherwise."""
    if value is None:
        return None
    if isinstance(value, str):
        if not value.strip():
            return None
        return "all" if value.strip().lower() == "all" else _BAD
    if not isinstance(value, list) or any(not isinstance(v, str) for v in value):
        return _BAD
    names = [" ".join(v.split()) for v in value if v.strip()]
    if any(n.lower() == "all" for n in names):
        return "all" if len(names) == 1 else _BAD
    return names or None


def _entry(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict) or not isinstance(raw.get("set_type"), str):
        return None
    out = {"set_type": raw["set_type"].strip(), "for": _who(raw.get("for")), "for_quote": _quote(raw.get("for_quote")),
           "not_for": _who(raw.get("not_for")), "not_for_quote": _quote(raw.get("not_for_quote"))}  # fmt: skip
    return None if any(v is _BAD for v in out.values()) else out


def read_of(answer: Any) -> dict[str, Any] | None:
    """The v4 read (``READ_KEYS``) with every value normalised, or None when its shape is wrong (the planner's
    run then goes once more, never a question to the firm):

    * ``sets``: a list (possibly empty) of ``{"set_type", "for", "for_quote", "not_for", "not_for_quote"}``;
      "for" and "not_for" are "all" (any case, any spacing), a list of names trimmed, or None for "", [] and
      null; a quote is a string or None ("" is None). Quotes are kept as given: compare them with
      records_contract.order ``quoted`` (``set_names.norm``).
    * ``general``: None, or ``{"for": "all" | [names] | None, "quote": str | None}``: the firm asked for
      discovery without naming sets.
    * ``answer_mode``: None, "adds" or "replaces" (any case)."""
    if not isinstance(answer, dict) or not isinstance(answer.get("sets"), list):
        return None
    sets = [_entry(e) for e in answer["sets"]]
    if any(e is None for e in sets):
        return None
    general_raw, general = answer.get("general"), None
    if isinstance(general_raw, dict):
        general = {"for": _who(general_raw.get("for")), "quote": _quote(general_raw.get("quote"))}
        if any(v is _BAD for v in general.values()):
            return None
    elif general_raw not in (None, "", False):
        return None
    mode = answer.get("answer_mode")
    mode = mode.strip().lower() if isinstance(mode, str) else mode
    if mode in ("", None):
        mode = None
    elif mode not in ANSWER_MODES:
        return None
    return {"sets": sets, "general": general, "answer_mode": mode}


__all__ = ["ANSWER_MODES", "READ_KEYS", "SET_KEYS", "is_v4", "read_of"]
