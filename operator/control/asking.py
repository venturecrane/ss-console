"""How every question reaches a reader: through the Reasoner port, inside a time, its answer in form.

:meth:`Asking.read` never waits. It starts what is not started, takes what has come back, and either returns every
answer or raises: :class:`NotYet` (come back next tick; ``failed`` when a reader could not be had) or :class:`Stop`
(no further asking will help). An answer accepted once is kept by its ``ask_id`` and never paid for again, so the
caller may run from the top every tick.

A page that can never be drawn is no lost reader: the reader ends such an ask with the status :data:`NOT_SHOWN`, and
each of its items is then answered :data:`NOT_SHOWN`, kept like any other answer. Nobody was asked about it.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from control.ports import Answered, Ask, Clock, Item, Reasoner
from control.state import State

#: Asks running at once.
AT_ONCE = 4
#: How many times a void answer is asked for again.
ASK_AGAIN = 1
#: Past its own wall an ask with no answer is given up after this long, so a lost one cannot run for good.
GRACE_S = 120.0

#: What a :class:`Stop` says; the checklist's ``reading`` rows judge these.
MALFORMED, UNFINISHED = "malformed", "unfinished"

#: The status of an ask with a page that cannot be drawn, now or later, its ``answers`` one {"label"} for each such
#: piece of material; and what each item of it is then answered, which no reader ever says.
NOT_SHOWN = "not_shown"
#: The form whose items are answered one by one.
ITEMS = "items/1"

#: The label of the material that is the instruction and never the work: a reader is given it as its system prompt.
HOW = "how to answer"

ANSWERS = ("met", "broken", "does_not_apply")
_ANSWER_KEYS = {"property", "item", "answer", "file", "place", "quote", "why"}

Valid = Callable[[Ask, Answered], bool]


class NotYet(Exception):
    def __init__(self, why: str, failed: bool = False) -> None:
        super().__init__(why)
        self.why, self.failed = why, failed


class Stop(Exception):
    def __init__(self, problem: str) -> None:
        super().__init__(problem)
        self.problem = problem


def _plain(text: str) -> str:
    return " ".join(text.split())


def label(file: str, place: str) -> str:
    """How a piece of material is labelled, so that a quote given at ``file`` and ``place`` can be looked up."""
    return f"{file} | {place}" if file else place


def _quoted(ask: Ask, answer: dict[str, Any]) -> bool:
    """Whether the quote is, word for word, in the material handed over at the place it names."""
    quote, at = _plain(answer["quote"]), label(answer["file"], answer["place"])
    if isinstance(ask.material, Path) or not quote:
        return False
    return any(m.label == at and quote in _plain(m.text) for m in ask.material)


def in_form(ask: Ask, got: Answered) -> bool:
    """Form ``items/1``: exactly one answer to every item asked and no other, each a known word. "broken" quotes what
    is wrong; another answer may have nothing to quote, but a quote it does give must be there."""
    if any(set(a) != _ANSWER_KEYS or not all(isinstance(v, str) for v in a.values()) for a in got.answers):
        return False
    asked = sorted((i.property, i.item) for i in ask.items)
    if sorted((a["property"], a["item"]) for a in got.answers) != asked:
        return False
    return all(
        a["answer"] in ANSWERS and (_quoted(ask, a) or (a["answer"] != "broken" and not a["quote"]))
        for a in got.answers
    )


def put_again(ask: Ask, model_key: str, items: Iterable[Item]) -> Ask:
    """Some of an ask's items put to another model, under an id of its own (the port's id names no model)."""
    chosen = list(items)
    said = "\0".join([ask.ask_id, model_key, *(f"{i.property}\0{i.item}" for i in chosen)])
    return replace(ask, ask_id=hashlib.sha256(said.encode()).hexdigest(), items=chosen, model_key=model_key)


def _never_shown(ask: Ask, got: Answered) -> list[dict[str, Any]]:
    named = ", ".join(str(a["label"]) for a in got.answers if a.get("label"))
    why = f"This page cannot be drawn: {named}." if named else "A page this is read against cannot be drawn."
    return [
        {"property": i.property, "item": i.item, "answer": NOT_SHOWN, "file": "", "place": "", "quote": "", "why": why}
        for i in ask.items
    ]


@dataclass(frozen=True)
class Asking:
    reasoner: Reasoner
    clock: Clock
    state: State
    step: str  # whose money and whose wait
    typical: Callable[[Ask], float]  # what one such read usually costs

    def price(self, asks: Iterable[Ask]) -> float:
        """What is still to pay for these."""
        left = {a.ask_id: a for a in asks if self.state.answer(a.ask_id) is None}
        return sum(self.typical(a) for a in left.values())

    def read(self, asks: Iterable[Ask], valid: Valid = in_form) -> dict[str, list[dict[str, Any]]]:
        """Every ask's answers by ``ask_id``."""
        wanted = {a.ask_id: a for a in asks}
        running, failed = 0, []
        for ask in wanted.values():
            if self.state.answer(ask.ask_id) is not None:
                continue
            if running >= AT_ONCE:
                break
            status = self._one(ask, valid)
            running += status is None
            failed += [status] if status else []
        got = {i: self.state.answer(i) for i in wanted}
        done = {i: a for i, a in got.items() if a is not None}
        if len(done) < len(wanted):
            raise NotYet(failed[0] if failed else "reading", failed=bool(failed))
        return done

    def _one(self, ask: Ask, valid: Valid) -> str | None:
        """ "" once answered in form, None while it runs, else why no answer came."""
        run = self.state.running(ask.ask_id)
        if run is None:
            run = (self.reasoner.start(ask), self.clock.now())
            self.state.started(ask.ask_id, self.step, *run)
        try:
            got = self.reasoner.result(run[0])
        except Exception:
            self.state.ended(ask.ask_id)  # a handle nobody knows any more: the next tick starts it afresh
            raise
        if got is None:
            if self.clock.now() - run[1] <= ask.limit.wall_s + GRACE_S:
                return None
            self.state.ended(ask.ask_id, self.typical(ask))  # what it cost is not known
            return "no_answer"
        self.state.ended(ask.ask_id, got.spent_usd)
        shown = not (got.status == NOT_SHOWN and ask.form == ITEMS)
        if not shown or (got.status == "answered" and valid(ask, got)):
            self.state.keep_answer(ask.ask_id, got.answers if shown else _never_shown(ask, got))
            self.state.done(self.step)  # something new was answered: the wait starts afresh
            return ""
        if got.status not in ("answered", "malformed"):
            return got.status
        if self.state.voided(ask.ask_id) > ASK_AGAIN:
            raise Stop(MALFORMED)
        return self._one(ask, valid)


__all__ = [
    "ANSWERS",
    "MALFORMED",
    "HOW",
    "NOT_SHOWN",
    "UNFINISHED",
    "Asking",
    "NotYet",
    "Stop",
    "in_form",
    "label",
    "put_again",
]
