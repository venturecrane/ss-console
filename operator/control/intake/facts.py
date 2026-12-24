"""What Intake is told about an email, the firm and the open records, and what it answers. The caller gathers all of
it; nothing here looks anything up.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from control.ports import Attachment

#: How many open records an email is compared with, the newest first.
MOST_CANDIDATES = 3

# -- what comes in ---------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class File:
    name: str
    size: int
    signature: bool = False  # a picture of the sender's mail signature, not something sent


@dataclass(frozen=True)
class Said:
    """One message the Operator wrote. ``words`` is None when they could not be read."""

    words: str | None
    subject: str = ""


@dataclass(frozen=True)
class EmailFacts:
    message_id: str
    internet_message_id: str
    conversation_id: str
    order: int  # its own record's place in the order records were opened
    sender: str
    authenticated: bool
    ours: bool  # sent from the Operator's own mailbox
    is_automatic: bool  # from the one shared function; False when it could not tell
    subject: str
    own_words: str | None  # without the quoted or forwarded part; None when they could not be read
    other_words: str = ""  # the quoted or forwarded part
    is_forward: bool = False
    files: tuple[File, ...] = ()  # everything it carries: attached emails, links to files and pictures included
    references: tuple[str, ...] = ()  # internet message ids
    to: tuple[str, ...] = ()
    cc: tuple[str, ...] = ()
    operator_wrote: tuple[Said, ...] = ()  # the Operator's earlier messages in this thread, oldest first
    answers_operator: bool = False  # it answers something the Operator asked and still holds open
    open_record: str = ""  # the open record its conversation was already on when it arrived
    bounce_of: str = ""  # the message of ours this automatic mail says was not delivered


@dataclass(frozen=True)
class Candidate:
    """An open record an email may join, with its first email. The caller hands over only records that still take a
    later email; which of them are near this one is decided here."""

    record_id: str
    order: int  # as ``EmailFacts.order``
    sender: str
    subject: str
    own_words: str
    files: tuple[File, ...] = ()
    message_ids: tuple[str, ...] = ()  # the internet message ids of all its emails


@dataclass(frozen=True)
class Kind:
    slug: str
    says: str  # what it does, in the words the reader is shown


@dataclass(frozen=True)
class Firm:
    """One seat's settings. ``roster`` entries are addresses, or ``@domain`` for everyone there."""

    roster: tuple[str, ...]
    admins: tuple[str, ...]
    smd_domains: tuple[str, ...]  # empty where SMD's own people are the client
    acts: tuple[Kind, ...]  # the acts on the file this seat may do
    kept: tuple[Kind, ...]  # the kinds of work whose job runs on the seat
    read_usd: float  # the most one read may cost
    model_key: str

    def on_roster(self, address: str) -> bool:
        who = addr(address)
        return bool(who) and any(entry in (who, f"@{_domain(who)}") for entry in map(addr, self.roster))

    def is_smd(self, address: str) -> bool:
        """SMD's own person on this seat, never a client's."""
        who = addr(address)
        known = who in map(addr, self.admins) or self.on_roster(who)
        return known and _domain(who) in {addr(d) for d in self.smd_domains}


# -- what goes out ---------------------------------------------------------------------------------------------

#: The routes. NONE starts nothing new: the class says whether the email is done with, joined, or on an older path.
OPERATOR, WORKSPACE, OPERATOR_JOB, NONE = "operator", "workspace", "operator_job", "none"

#: The classes.
ECHO, AUTOMATED, OUTSIDE, SMD, ATTACH = "echo", "automated", "outside", "smd", "attach"
ANSWER_TO_OPERATOR, SEAT_ACT, QUESTION = "answer_to_operator", "seat_act", "question"
WORK, KEPT_JOB, NOTHING_ASKED = "work", "kept_job", "nothing_asked"

#: Route NONE, and the Operator still takes the email the way it does today.
OLDER_PATH = frozenset({OUTSIDE, SMD, ANSWER_TO_OPERATOR})


@dataclass(frozen=True)
class Verdict:
    route: str
    intake_class: str
    why: str  # a code
    act: str = ""  # the act or kept kind, one of the firm's slugs
    joins: str = ""  # the open record this email belongs to
    related: tuple[str, ...] = ()  # open records near it that it was not joined to
    facts: dict[str, Any] = field(default_factory=dict)  # ids and codes only, never a client's words


# -- readings of the facts -------------------------------------------------------------------------------------

#: What mail programs put before a subject. A closed list: "Lee: letter" and "Kim: letter" are two subjects.
_PREFIXES = re.compile(r"^(?:\s*(?:re|fwd?|aw|wg|sv|rv)\s*(?:\[\d+\]|\(\d+\))?\s*:)+", re.IGNORECASE)
#: A web address up to its ``?name=value``: that question mark is the address's.
_ADDRESS_QUERY = re.compile(r"(https?://[^\s?]*)\?(?=[^\s?]*=)")
#: The Greek question mark, often typed as the semicolon it looks like.
_GREEK = re.compile("[\u0370-\u03ff\u1f00-\u1fff]\\s*;")


def addr(address: str) -> str:
    return address.strip().casefold()


def _domain(address: str) -> str:
    return address.rpartition("@")[2]


def plain(text: str) -> str:
    """Text as it is compared: one space between words, no case."""
    return " ".join(text.split()).casefold()


def title(subject: str) -> str:
    return plain(_PREFIXES.sub("", subject))


def holds_question(text: str) -> bool:
    """Whether a question mark of any script stands in it, outside a web address."""
    left = _ADDRESS_QUERY.sub(r"\1 ", text)
    return bool(_GREEK.search(left)) or any("QUESTION MARK" in unicodedata.name(c, "") for c in set(left))


def sent_files(files: Iterable[File]) -> list[tuple[str, int]]:
    """The files that were really sent, comparable: names and sizes, no signature pictures."""
    return sorted((plain(f.name), f.size) for f in files if not f.signature)


def _picture(a: Attachment) -> tuple[str, int] | None:
    kind = a.content_type.strip().casefold()
    return (kind, a.size) if a.inline and a.size and kind.startswith("image/") else None


def as_files(attachments: Iterable[Attachment], earlier: Iterable[Attachment]) -> tuple[File, ...]:
    """An email's attachments. A picture in its body is a signature only when the same one came in an ``earlier``
    email of that sender; any other is something sent."""
    seen = {_picture(a) for a in earlier} - {None}
    return tuple(File(a.name, a.size, _picture(a) in seen) for a in attachments)


def near(email: EmailFacts, candidates: Iterable[Candidate]) -> tuple[Candidate, ...]:
    """The records this email may belong to, newest first: its sender's, or a sender's it is also addressed to. Only
    records opened before its own, so two emails that arrive together can never each join the other."""
    people = {addr(a) for a in (email.sender, *email.to, *email.cc)}
    found = [c for c in candidates if c.order < email.order and addr(c.sender) in people]
    return tuple(sorted(found, key=lambda c: c.order, reverse=True)[:MOST_CANDIDATES])
