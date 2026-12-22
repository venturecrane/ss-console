"""The facts checker's answer read in its fixed words (facts_question.py): lenient on the shape around it, strict on
each item. The first JSON object in the answer holding ``findings`` or ``asks`` is read; an item that is not a finding or an ask in the fixed words is
dropped and the rest kept; a ``what`` outside verify_reader ``PARTS`` is ``other``. Only an answer with no such
object in it is malformed (asked once more by check_agent).
"""

from __future__ import annotations

import json
from typing import Any

from workrunner_adapters import verify_reader
from workrunner_adapters.check_questions import Answer, Unit

VERDICTS = ("wrong", "unsupported", "cannot_read")


def _int(v: Any) -> int | None:
    return v if type(v) is int else None


def _finding(item: Any, count: int) -> dict[str, Any] | None:
    """One finding in the fixed words, or None for an item that cannot be one (dropped, the rest kept)."""
    if not isinstance(item, dict):
        return None
    n, verdict, what = _int(item.get("n")), item.get("verdict"), item.get("what", "other")
    if n is None or not 1 <= n <= count or verdict not in VERDICTS:
        return None
    f: dict[str, Any] = {"n": n, "verdict": verdict, "what": what if what in verify_reader.PARTS else "other"}
    if isinstance(item.get("file"), str) and _int(item.get("page")) is not None:
        f |= {"file": item["file"], "page": item["page"]}
    if verdict == "wrong" and ("file" not in f or not isinstance(item.get("prints"), str)):
        return None
    return f | {k: str(item[k])[:300] for k in ("prints", "has") if isinstance(item.get(k), str)}


def _ask(a: Any) -> dict[str, Any] | None:
    if not isinstance(a, dict):
        return None
    n = _int(a.get("n"))
    o, s = a.get("open"), a.get("search")
    if isinstance(o, dict) and isinstance(o.get("file"), str) and _int(o.get("page")) is not None:
        return {"n": n, "open": {"file": o["file"], "page": o["page"]}}
    if isinstance(s, dict) and isinstance(s.get("value"), str) and s["value"].strip():
        return {"n": n, "search": {"value": s["value"][:200], "kind": str(s.get("kind") or "other"),
                                   "near": str(s.get("near") or "")[:300]}}  # fmt: skip
    return None


def first_object(text: str) -> dict[str, Any] | None:
    """The first JSON object in the answer's words that holds ``findings`` or ``asks`` (prose, a fence, or an object
    quoted from a page before it are passed over)."""
    decoder = json.JSONDecoder()
    at = text.find("{")
    while at >= 0:
        try:
            value, _end = decoder.raw_decode(text, at)
        except ValueError:
            value = None
        if isinstance(value, dict) and ("findings" in value or "asks" in value):
            return value
        at = text.find("{", at + 1)
    return None


def parse(text: str, unit: Unit) -> Answer:
    """The answer's findings and asks in the fixed words; an item that is not is dropped. ValueError only for an
    answer with no JSON object holding findings or asks."""
    value = first_object(str(text))
    if value is None:
        raise ValueError("no JSON object in the answer")
    found, asks = value.get("findings", []), value.get("asks", [])
    count = len(unit.context.get("lines", []))
    items = found if isinstance(found, list) else []
    kept = [f for item in items if (f := _finding(item, count)) is not None]
    dropped = [n for item in items if isinstance(item, dict) and _finding(item, count) is None
               and type(n := item.get("n")) is int]  # fmt: skip
    asks_in = asks if isinstance(asks, list) else []
    return Answer(kept, [a for x in asks_in[: _asks_max()] if (a := _ask(x)) is not None], dropped)


def _asks_max() -> int:
    from workrunner_adapters import facts_question

    return facts_question.ASKS_MAX


__all__ = ["first_object", "parse"]
