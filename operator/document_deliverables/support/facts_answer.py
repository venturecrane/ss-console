"""The facts checker's answer read in its fixed words (facts_question.py): lenient on the prose around it, strict on
each item. The LAST JSON object in the answer holding ``findings`` or ``asks`` is read (one written before it, as an
example of the format, is passed over); a number written as digits in quotes, or a page as ``"page N"``, is read as
the number; a ``what`` outside verify_reader ``PARTS`` is ``other``. An answer with no such object, one cut off after
it began another, or one with any item that is still not a finding or an ask in the fixed words is malformed (asked
once more by check_agent, then its section counts in ``checker_partial``): an item is never dropped silently.
"""

from __future__ import annotations

import json
import re
from typing import Any

from document_deliverables.support import verify_reader
from document_deliverables.support.check_questions import Answer, Unit

VERDICTS = ("wrong", "unsupported", "cannot_read")
_NUMBER = re.compile(r"\s*(?:page\s+)?(\d{1,6})\s*", re.I)
_KEYS = re.compile(r'"(?:findings|asks)"\s*:')


def _int(v: Any) -> int | None:
    if type(v) is int:
        return v
    got = _NUMBER.fullmatch(v) if isinstance(v, str) else None
    return int(got.group(1)) if got else None


def _finding(item: Any, count: int) -> dict[str, Any]:
    """One finding in the fixed words; ValueError for an item that cannot be one."""
    if not isinstance(item, dict):
        raise ValueError("a finding that is not an object")
    n, verdict, what = _int(item.get("n")), item.get("verdict"), item.get("what", "other")
    if n is None or not 1 <= n <= count or verdict not in VERDICTS:
        raise ValueError("a finding with no sentence or verdict")
    f: dict[str, Any] = {"n": n, "verdict": verdict, "what": what if what in verify_reader.PARTS else "other"}
    page = _int(item.get("page"))
    if "page" in item and item["page"] is not None and page is None:
        raise ValueError("a finding with a page that is not a number")
    if isinstance(item.get("file"), str) and page is not None:
        f |= {"file": item["file"], "page": page}
    if verdict == "wrong" and ("file" not in f or not isinstance(item.get("prints"), str)):
        raise ValueError("a wrong with no page or words")
    return f | {k: str(item[k])[:300] for k in ("prints", "has") if isinstance(item.get(k), str)}


def _ask(a: Any) -> dict[str, Any]:
    if not isinstance(a, dict):
        raise ValueError("an ask that is not an object")
    n = _int(a.get("n"))
    o, s = a.get("open"), a.get("search")
    if isinstance(o, dict) and isinstance(o.get("file"), str) and (page := _int(o.get("page"))) is not None:
        return {"n": n, "open": {"file": o["file"], "page": page}}
    if isinstance(s, dict) and isinstance(s.get("value"), str) and s["value"].strip():
        return {"n": n, "search": {"value": s["value"][:200], "kind": str(s.get("kind") or "other"),
                                   "near": str(s.get("near") or "")[:300]}}  # fmt: skip
    raise ValueError("an ask that opens no page and searches for nothing")


def last_object(text: str) -> dict[str, Any] | None:
    """The last JSON object in the answer's words that holds ``findings`` or ``asks``; None when there is none, or
    when the words go on to begin another that does not close (an answer cut off)."""
    decoder = json.JSONDecoder()
    found, end = None, -1
    at = text.find("{")
    while at >= 0:
        try:
            value, stop = decoder.raw_decode(text, at)
        except ValueError:
            value, stop = None, at
        if isinstance(value, dict) and ("findings" in value or "asks" in value) and at > end:
            found, end = value, stop
        at = text.find("{", at + 1)
    if found is not None and any(m.start() >= end for m in _KEYS.finditer(text)):
        return None
    return found


def parse(text: str, unit: Unit) -> Answer:
    """The answer's findings and asks in the fixed words (module doc); ValueError when it is malformed."""
    value = last_object(str(text))
    if value is None:
        raise ValueError("no whole JSON object in the answer")
    found, asks = value.get("findings", []), value.get("asks", [])
    if not isinstance(found, list) or not isinstance(asks, list):
        raise ValueError("findings or asks that are not lists")
    count = len(unit.context.get("lines", []))
    kept = [_finding(item, count) for item in found]
    return Answer(kept, [_ask(x) for x in asks][: _asks_max()], [])


def _asks_max() -> int:
    from document_deliverables.support import facts_question

    return facts_question.ASKS_MAX


__all__ = ["last_object", "parse"]
