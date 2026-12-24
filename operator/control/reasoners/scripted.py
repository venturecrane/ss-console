"""The Reasoner that calls nothing: saved ``Answered`` records, served by ``ask_id``, for the Proof Bench at $0.

STRICT. An ask with no saved record raises :class:`NoSavedAnswer` and is kept in ``missing``, so a control that
swallows the error still leaves the case unproven; an empty answer is never made up. Several records under one id
are served in order and the last one again after that: the id is a hash of the whole ask, so the same ask has the
same answer.

TIME. A record's ``takes_s`` is how long the answer took. ``result`` says None until the clock has moved that far,
which is how mail arrives while a job runs. One that takes longer than its ask's ``wall_s`` comes back
``over_limit`` at the limit, as a live one does.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from control.ports import STATUSES, Answered, Ask, Clock


class NoSavedAnswer(RuntimeError):
    """The case holds no answer to this ask."""


@dataclass(frozen=True)
class Saved:
    answered: Answered
    takes_s: float = 0.0


def saved(record: Mapping[str, Any]) -> Saved:
    """One saved record, or ValueError when it is not one."""
    ask_id, status, answers = record.get("ask_id"), record.get("status"), record.get("answers")
    if not isinstance(ask_id, str) or not ask_id or status not in STATUSES:
        raise ValueError("a saved answer needs an ask_id and a known status")
    if not isinstance(answers, list) or not all(isinstance(a, dict) for a in answers):
        raise ValueError("a saved answer's answers are a list of objects")
    if answers and status != STATUSES[0]:
        raise ValueError("only an answered record holds answers")
    spent, takes = float(record.get("spent_usd") or 0), float(record.get("takes_s") or 0)
    if spent < 0 or takes < 0:
        raise ValueError("a saved answer's cost and time are not negative")
    return Saved(Answered(ask_id, str(status), answers, spent), takes)


class Scripted:
    def __init__(self, records: Iterable[Saved], clock: Clock) -> None:
        self._by_id: dict[str, list[Saved]] = {}
        for record in records:
            self._by_id.setdefault(record.answered.ask_id, []).append(record)
        self._clock = clock
        self._asked: dict[str, int] = {}
        self._running: dict[str, tuple[float, Answered]] = {}
        self.missing: list[str] = []

    def start(self, ask: Ask) -> str:
        held = self._by_id.get(ask.ask_id)
        if not held:
            name = f"{ask.step}:{ask.ask_id}"
            self.missing.append(name)
            raise NoSavedAnswer(name)
        n = self._asked.get(ask.ask_id, 0)
        self._asked[ask.ask_id] = n + 1
        record = held[min(n, len(held) - 1)]
        answer, takes = record.answered, record.takes_s
        if takes > ask.limit.wall_s:
            answer, takes = Answered(ask.ask_id, "over_limit", [], answer.spent_usd), ask.limit.wall_s
        handle = f"{ask.ask_id}#{n + 1}"
        self._running[handle] = (self._clock.now() + takes, answer)
        return handle

    def result(self, handle: str) -> Answered | None:
        if handle not in self._running:
            raise ValueError("no such handle")
        ready_at, answer = self._running[handle]
        return answer if self._clock.now() >= ready_at else None


__all__ = ["NoSavedAnswer", "Saved", "Scripted", "saved"]
