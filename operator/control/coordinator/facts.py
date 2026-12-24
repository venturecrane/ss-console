"""What Intake is told of an email and of the open records near it, gathered from the mailbox and the store."""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from control.coordinator.limits import JOINABLE
from control.intake.facts import Candidate, EmailFacts, Firm, Said, addr, as_files
from control.ports import Mail, Message, PortFailed

Headers = Mapping[str, str] | None  # None: they could not be read

_IDS = re.compile(r"<[^<>\s]+>")


@dataclass(frozen=True)
class Work:
    """What is about to be offered to the workspace, as the seat's checks are asked of it."""

    request_id: str  # of a correction: the request it corrects
    origin: str  # "email" or "correction"
    senders: tuple[str, ...]  # everyone whose email is on it; none for a correction, which is SMD's
    matter_id: str  # empty until it is settled
    intake_class: str
    act: str


class Checks(Protocol):
    """The seat's own safeguards, which the control asks and never keeps. Each answers "" when the work may go on, else
    a code of why not, and the request goes back to the older path. ``PortFailed``: the seat cannot say now. It is asked
    again, and until it says yes nothing is read, offered or done."""

    def listing(self, message_id: str, sender: str) -> str:
        """Whether an email may be taken up at all: the hard stop and the day's cap. Asked before anything is paid for,
        and it may be asked again of the same email: one that counts, counts by ``message_id``."""
        ...

    def offering(self, work: Work) -> str:
        """Whether this may be asked, and the allowance: once for each request, before its first offer. Nothing was
        listed for a correction, so its answer covers the hard stop too."""
        ...


@dataclass(frozen=True)
class Reading:
    """How one seat reads its mail: its firm, and what only the seat can say of a message."""

    firm: Firm
    checks: Checks
    is_automatic: Callable[[Message, Headers], bool]
    authenticated: Callable[[Message, Headers], bool]
    #: An email's text as (the sender's own words or None, the quoted or forwarded part).
    split: Callable[[str], tuple[str | None, str]]
    is_forward: Callable[[Message], bool]
    #: Whether the Operator asked this thread something and still holds the answer open on its older path.
    answers_operator: Callable[[Message], bool]
    #: What the work on one request may cost, as authored. Until it is spent, nothing is asked of the firm; None: never.
    request_usd: float | None = None


def _when(m: Message) -> datetime:
    return datetime.fromisoformat(m.received_at.replace("Z", "+00:00"))


def _thread(mail: Mail, conversation: str | None) -> list[Message]:
    return mail.incoming(conversation) if conversation else []


def message(mail: Mail, e: sqlite3.Row) -> Message:
    """The listed email as the mailbox holds it."""
    found = next((m for m in mail.incoming(e["conversation_id"]) if m.message_id == e["graph_id"]), None)
    if found is None:
        raise PortFailed("email_not_there")
    return found


def email_facts(mail: Mail, reading: Reading, own: sqlite3.Row, email: Message) -> EmailFacts:
    """``own``: the listed record the email is on. That its conversation has an open record is not told: the words are
    read all the same, and listing.py joins it to that record unless they are a plain question."""
    headers: Headers
    try:
        headers = mail.headers(email.message_id)
    except PortFailed:
        headers = None
    earlier = [m for m in _thread(mail, email.conversation_id) if _when(m) < _when(email)]
    hers = [a for m in earlier if addr(m.sender) == addr(email.sender) for a in m.attachments]
    words, other = reading.split(email.text)
    ids = " ".join((headers or {}).get(name, "") for name in ("references", "in-reply-to"))
    return EmailFacts(
        message_id=email.message_id,
        internet_message_id=email.internet_message_id,
        conversation_id=email.conversation_id,
        order=own["n"],
        sender=email.sender,
        authenticated=reading.authenticated(email, headers),
        ours=email.ours,
        is_automatic=reading.is_automatic(email, headers),
        subject=email.subject,
        own_words=words,
        other_words=other,
        is_forward=reading.is_forward(email),
        files=as_files(email.attachments, hers),
        references=tuple(dict.fromkeys(_IDS.findall(ids))),
        to=email.recipients,
        operator_wrote=tuple(Said(reading.split(m.text)[0], m.subject) for m in earlier if m.ours),
        answers_operator=reading.answers_operator(email),
    )


def candidates(conn: sqlite3.Connection, mail: Mail, reading: Reading, own: sqlite3.Row) -> list[Candidate]:
    """The records opened before this one that still take mail, with their first emails."""
    open_ones = conn.execute(
        "SELECT * FROM requests WHERE n < ? AND control = ? AND origin = 'email' "
        "AND state IN (SELECT value FROM json_each(?)) ORDER BY n",
        (own["n"], own["control"], json.dumps(JOINABLE)),
    )
    return [_candidate(conn, mail, reading, r) for r in open_ones.fetchall()]


def named(conn: sqlite3.Connection, mail: Mail, reading: Reading, ids: list[Any]) -> list[Candidate]:
    """The same records as they were when Intake asked, those of them that are still there."""
    found = [conn.execute("SELECT * FROM requests WHERE id = ?", (i,)).fetchone() for i in ids]
    return [_candidate(conn, mail, reading, r) for r in found if r]


def _candidate(conn: sqlite3.Connection, mail: Mail, reading: Reading, r: sqlite3.Row) -> Candidate:
    emails = conn.execute("SELECT * FROM request_emails WHERE request_id = ? ORDER BY seq", (r["id"],)).fetchall()
    first = message(mail, emails[0])
    return Candidate(
        record_id=r["id"],
        order=r["n"],
        sender=first.sender,
        subject=first.subject,
        own_words=reading.split(first.text)[0] or "",
        files=as_files(first.attachments, ()),
        message_ids=tuple(e["internet_message_id"] for e in emails if e["internet_message_id"]),
    )
