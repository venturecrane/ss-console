"""A correction a person states once is kept as one entry of the User Profile, and proven on every later document
(docs/plans/job-runner/control/corrections-switch-over.md, section 2).

    found.py    gathers the candidates: the lead's answer, the thread, the signer's words in the matter's saved emails
    decide.py   whose words they are and how far they reach: an entry, or a listed refusal
    proof.py    whether every entry reached the next document and was answered there, and what looks wrong

Corrections keeps nothing: the User Profile does (:class:`UserProfile`). Nothing here reads a store, a mailbox, the
network or a model; all of it is given. Every time is a ``datetime`` with its zone.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

ACTIVE, WITHDRAWN, REPLACED = "active", "withdrawn", "replaced"
ADDED, ALREADY, REFUSED = "accepted", "already_recorded", "refused"


@dataclass(frozen=True)
class Scope:
    """What an entry reaches. ``None`` is every one of them."""

    person: str | None  # a roster id; None: the whole firm
    kind: str | None  # a Kinds List key; None: every document
    matter: str | None = None  # None: every matter


@dataclass(frozen=True)
class Source:
    door: str
    message_id: str  # the message's id, or the saved email's file id
    quote: str  # as the person wrote it
    stated_by: str  # the roster id, else the administrator's address
    stated_on: datetime
    request_id: str


@dataclass(frozen=True)
class Entry:
    id: str  # the same words of the same message for the same scope always have the same id
    scope: Scope
    text: str
    about: str
    source: Source
    status: str = ACTIVE
    served_in: tuple[str, ...] = ()  # the request ids it was given to
    answered_in: tuple[str, ...] = ()


@dataclass(frozen=True)
class Line:
    """One entry as it is served to a document."""

    number: int
    entry_id: str
    text: str
    person: str | None  # whose it is; None: the firm's
    stated_on: datetime


@dataclass(frozen=True)
class Added:
    state: str  # ADDED | ALREADY | REFUSED
    entry_id: str = ""
    reason: str = ""


class UserProfile(Protocol):
    """The three calls of the one home of how a person and a firm want their documents."""

    def add(self, entry: Entry) -> Added: ...

    def withdraw(self, entry_id: str, by: str, quote: str) -> Added: ...

    def served(self, person: str, kind: str | None, matter: str | None = None) -> Sequence[Line]: ...


__all__ = [
    "ACTIVE",
    "ADDED",
    "ALREADY",
    "Added",
    "Entry",
    "Line",
    "REFUSED",
    "REPLACED",
    "Scope",
    "Source",
    "UserProfile",
    "WITHDRAWN",
]
