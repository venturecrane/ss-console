"""The first look: what the readers of the firm's workspace are asked about an email whose name says nothing of an
offer, and what their answers make of it. Pure.

WHY (2026-12-29). A file's name decided whether a paper was about money, which only reading it can decide: an email
saved under a claim number held an offer, one saved under a client's name and a date held a refusal, and neither was
opened. So the text of every newly saved email goes to one cheap question, whether it moves a money position between
the two sides (packs/law_ca/negotiation/briefs/sift_v1.txt), and a yes makes it a paper the next run reads in full
beside the offer-named ones (``state.MOVES``).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from itertools import chain, zip_longest
from typing import Any

import document_deliverables.coordinator.limit as limit

from . import messages

#: What one email's look is given of its own text, newest message first, its history included (measured
#: 2026-12-29: new text ran to 4,800 characters, an offer began as late as 4,500); and of each attachment.
TEXT_CHARS, ATTACHMENT_CHARS = 8_000, 1_500
#: The most emails one run looks at: more than arrive between two runs, so none waits long (about 500 a working day
#: over three runs, estimated 2026-12-29 from the files passed over since December 18).
MOST = 300
#: An email that could not be fetched now (``view``): asked for again, as a named paper is. Any other code is final.
FOR_NOW = "fetch_failed"
#: The earlier emails nobody ever looked at (``scan.Matter.back``): the most one matter and one run ask about, inside
#: ``MOST`` and after the new ones; and the most short papers saved beside them that go with one matter's.
BACK_EACH, BACK_MOST, BACK_NEAR = 40, 100, 6
#: What one day's looks may cost, in micros.
DAY_MICROS = limit.micros(limit.NEGOTIATION_DAY_LIMIT_USD)
#: The runs in a row a new email is left unasked before SMD is told: two days of three.
WAITS = 6


def item(text: str) -> str:
    """One email as the look is given it (``text``: as ``text.text_of`` writes it): its own text, then the name and the
    opening of each attachment."""
    (_none, own), *attached = messages.sections(text)
    out = [own.strip()[:TEXT_CHARS]]
    for name, said in attached:
        said, words = said.strip(), messages.clean_body(said.splitlines())
        opening = messages.NO_TEXT if not words or said.startswith(messages.UNOPENED) else said[:ATTACHMENT_CHARS]
        out.append(f"[ATTACHMENT] {name}\n{opening}")
    return "\n\n".join(out)


def in_turn(matters: Iterable[list[Any]]) -> list[Any]:
    """The matters' emails one from each in turn, so many on one matter never hold another's back."""
    return [x for x in chain.from_iterable(zip_longest(*matters)) if x is not None]


@dataclass(frozen=True)
class Looked:
    """What came of one matter's emails this run. ``answers``: ``{file id: moves}``."""

    answers: dict[str, bool] = field(default_factory=dict)
    #: Asked about and not answered, with tries left.
    unanswered: frozenset[str] = frozenset()
    #: Not fetched for now, to be asked for again; and past their tries, or never to be opened: let go.
    again: frozenset[str] = frozenset()
    gone: frozenset[str] = frozenset()
    #: The earlier emails asked about (the plan's ``back``), by their answer: never in ``answers``, for none is new.
    back_yes: frozenset[str] = frozenset()
    back_no: frozenset[str] = frozenset()
    #: And of those no answer came for. Asked for again; silent for the third time, so the matter's next readers are
    #: given it (these ones were not); and never asked about again: past its tries to fetch, or never to be opened.
    back_again: frozenset[str] = frozenset()
    back_silent: frozenset[str] = frozenset()
    back_gone: frozenset[str] = frozenset()

    @property
    def yes(self) -> set[str]:
        return {fid for fid, moves in self.answers.items() if moves}

    @property
    def back_moved(self) -> set[str]:
        """The earlier emails the matter's readers are given from now on."""
        return {*self.back_yes, *self.back_silent}

    @property
    def back_done(self) -> set[str]:
        """The earlier emails never to be asked about again."""
        return {*self.back_moved, *self.back_no, *self.back_gone}


#: A matter with no email looked at.
NONE = Looked()

__all__ = [
    "ATTACHMENT_CHARS",
    "BACK_EACH",
    "BACK_MOST",
    "BACK_NEAR",
    "DAY_MICROS",
    "FOR_NOW",
    "MOST",
    "NONE",
    "TEXT_CHARS",
    "WAITS",
    "Looked",
    "in_turn",
    "item",
]
