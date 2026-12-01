"""Hand-keyed answers for a propounded revision's rehearsal (``propounded_rehearse
--answers``): the values a model would have given, typed by a person from the
firm's own hand-revised set, answered through the same ``Ask`` the job's calls
go through, so every value meets the same code checks a model's does (the
plan's quotes against the email, its scope and numbers, a definition opening
with its term, follow-ups keyed to the set's requests, a ranking that leaves
enough). No model is called::

    {"plan": {"ops": [{"op": "define", "quote": "...", "term": "VEHICLE", ...}], "other": []},
     "definitions": {"VEHICLE": "\\"VEHICLE\\" means ..."},
     "additions": [["...", "..."]],            # one list per add ask, in order
     "follow_ups": [[[3, "..."], [5, "..."]]], # (after, text) pairs per follow-up ask
     "cuts": [{"keep": [1, 2, 4]}]}            # or {"ranking": [...]}, per cut ask

A call with no answer gets an empty one, which code refuses as it would a
model's, so a missing value fails the rehearsal and is never filled in.
"""

from __future__ import annotations

import json
import re
from typing import Any

from . import propounded_ask as pa

_RETRY = "YOUR LAST ANSWER WAS REFUSED BY CODE"
_TERM = re.compile(r'THE TERM: "([^"]+)"')
_NUMBER = re.compile(r"(?i)\bNO\.\s*(\d+)")


def _ranking(cut: dict[str, Any], user: str) -> list[int]:
    if "ranking" in cut:
        return [int(x) for x in cut["ranking"]]
    keep = {int(x) for x in cut.get("keep") or []}
    requests = user.split("THE REQUESTS:", 1)[-1]
    nums: list[int] = []
    for line in requests.splitlines():
        m = _NUMBER.search(line)
        if m and int(m.group(1)) not in nums:
            nums.append(int(m.group(1)))
    return [n for n in nums if n not in keep] + [n for n in nums if n in keep]


class AnswersAsk:
    """An ``Ask`` answering each call from ``data``; a retry gets the same answer again."""

    def __init__(self, data: dict[str, Any]) -> None:
        self.data = data
        self.used = {"additions": 0, "follow_ups": 0, "cuts": 0}

    def _next(self, key: str, retry: bool) -> Any:
        seq = self.data.get(key) or []
        at = self.used[key] - 1 if retry else self.used[key]
        if not retry:
            self.used[key] += 1
        return seq[at] if 0 <= at < len(seq) else None

    def __call__(self, stage: str, system: str, user: str, max_tokens: int) -> str:
        retry = _RETRY in user
        if system == pa.PLAN_SYSTEM:
            return json.dumps(self.data.get("plan") or {})
        if system == pa.DEFINE_SYSTEM:
            m = _TERM.search(user)
            defs = {k.upper(): v for k, v in (self.data.get("definitions") or {}).items()}
            return json.dumps({"definition": defs.get(m.group(1).upper(), "") if m else ""})
        if system == pa.ADD_SYSTEM:
            return json.dumps({"items": self._next("additions", retry) or []})
        if system == pa.FOLLOW_SYSTEM:
            pairs = self._next("follow_ups", retry) or []
            return json.dumps({"items": [{"after": a, "text": t} for a, t in pairs]})
        cut = self._next("cuts", retry)
        return json.dumps({"ranking": _ranking(cut, user) if isinstance(cut, dict) else []})


__all__ = ["AnswersAsk"]
