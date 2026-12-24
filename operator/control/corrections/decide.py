"""Which of the lead's proposed corrections are kept, whose they are and how far they reach.

The lead reads the thread and proposes, in a fixed form::

    {"quote": text, "applies": "this_document" | "every_of_kind" | "every_document", "about": text,
     "whose": "own" | "firm" | "another"}          whose: "own" when left out
    {"line": number, "quote": text}                a served line the person takes back

Code judges no meaning. It checks that the quote is whole sentences of one message, that the message is a person's own
words, and what that person may state; the reach comes out as proposed or narrower, never wider:

* the person is the message's sender, by the roster; nothing the proposal says about who it was is read;
* ``firm`` holds for the firm only from an administrator; from any other attorney it is kept for that attorney;
* a wish passed on for somebody else is this request's instruction only: said so by the lead (``another``), sent by
  someone on the roster who is not an attorney, or stated as their own on a document another attorney signs;
* a saved email's words reach its own matter only, unless its sender was confirmed from the file itself;
* a finding of SMD's or of the Supervisor's is no person's words, by whichever door or address it comes.

Every proposal ends as an entry, as a one-document fix (``this_document``) or as a :class:`Refusal`. A refusal carries
the proposal's place in the answer, a code and a message id: never a client's words.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from email.utils import parseaddr
from typing import Any

from control.corrections import Entry, Line, Scope, Source

THIS_DOCUMENT, EVERY_OF_KIND, EVERY_DOCUMENT = "this_document", "every_of_kind", "every_document"
APPLIES = (THIS_DOCUMENT, EVERY_OF_KIND, EVERY_DOCUMENT)
OWN, FIRM, ANOTHER = "own", "firm", "another"
WHOSE = (OWN, FIRM, ANOTHER)

EMAIL, SAVED_EMAIL = "email", "saved_email"
#: The doors a person's own words come by. Every other door is refused, so a new one is closed until it is put here.
PERSONS_DOORS = frozenset({EMAIL, SAVED_EMAIL})

NOT_IN_FORM = "not_in_form"
NOT_WHOLE = "not_whole_sentences_of_one_message"
NOT_A_PERSONS = "not_a_persons_words"
NOT_THEIR_OWN = "not_the_senders_own_words"
NOT_ON_ROSTER = "sender_not_on_roster"
AMBIGUOUS = "sender_is_more_than_one_person"
RELAY = "relayed_for_another_person"
FIRM_NOT_SAID = "administrator_did_not_say_firm_wide"
NO_KIND = "request_has_no_kind"
NO_MATTER = "saved_email_has_no_matter"
REPEATED = "repeated_in_this_answer"
NOT_A_LINE = "no_such_served_line"
NOT_THEIRS = "not_their_line_to_withdraw"
STATED_LATER = "line_was_stated_after_this_message"


@dataclass(frozen=True)
class Message:
    message_id: str  # a saved email's file id
    sender: str  # as the mailbox or the saved email gives it, never as the text does
    text: str
    sent_at: datetime
    door: str = EMAIL
    forwarded: bool = False  # sent on whole: its words may be anybody's
    attributed: bool = True  # False: whose words these are could not be told
    matter: str | None = None  # of a saved email
    confirmed: bool = False  # of a saved email: its sender was read from that one file and is on the roster


@dataclass(frozen=True)
class Person:
    id: str
    emails: tuple[str, ...]
    attorney: bool = True


@dataclass(frozen=True)
class People:
    roster: tuple[Person, ...]
    administrators: tuple[str, ...] = ()  # addresses
    ours: tuple[str, ...] = ()  # SMD's own addresses or domains: administrators of a seat, never of the firm


@dataclass(frozen=True)
class Request:
    request_id: str
    kind: str | None  # the record's kind; None when it asks for no document
    signer: str | None = None  # the roster id of who signs the document, when there is one


@dataclass(frozen=True)
class Refusal:
    item: int  # its place in the lead's answer, from 1; 0: the whole answer
    code: str
    message_id: str = ""


@dataclass(frozen=True)
class Decision:
    entries: tuple[Entry, ...] = ()
    refused: tuple[Refusal, ...] = ()
    this_document: tuple[int, ...] = ()  # the places of those that fix this document only


@dataclass(frozen=True)
class Withdrawal:
    entry_id: str
    by: str
    quote: str
    message_id: str


@dataclass(frozen=True)
class Withdrawals:
    accepted: tuple[Withdrawal, ...] = ()
    refused: tuple[Refusal, ...] = ()


# -- the words ---------------------------------------------------------------------------------------------------

#: Where the message below begins, as mail programs mark it: "On ... wrote:" (it may run onto a second line), a dashed
#: "Original message", or the quoted header itself.
_QUOTED = re.compile(r"(?im)^\s*(?:on\b[^\n]{0,300}\n?[^\n]{0,300}\bwrote:|-{2,}\s*original message|from:\s|sent:\s)")
_PARAGRAPH = re.compile(r"\n\s*\n")
_ENDS = re.compile(r"[.!?][\"'\u2019\u201d)\]]*\s+")
_ITEM = re.compile(r"\s*(?:[-*\u2022\u2013]|\(?\w{1,2}[.)])\s")
#: The widths mail programs break plain text at. In a message whose longest line is outside them, a line break was
#: typed by the person and ends a sentence.
_WRAPPED = range(60, 101)


def _own(text: str) -> str:
    text = text.replace("\r\n", "\n")
    cut = _QUOTED.search(text)
    text = text[: cut.start()] if cut else text
    return "\n".join(line for line in text.split("\n") if not line.lstrip().startswith(">"))


def _run(text: str) -> str:
    """The words in order, punctuation and case off."""
    return " ".join(re.findall(r"[^\W_]+", text.casefold()))


def _unwrapped(paragraph: str, width: int) -> list[str]:
    """The paragraph's lines, those a mail program broke put back together: the next word would not have fitted."""
    out: list[str] = []
    last = ""
    for line in paragraph.split("\n"):
        first = (line.split() or [""])[0]
        if last and width in _WRAPPED and not _ITEM.match(line) and len(last) + 1 + len(first) > width:
            out[-1] += " " + line.strip()
        else:
            out.append(line.strip())
        last = line.rstrip()
    return out


def _sentences(text: str) -> list[list[str]]:
    """Each paragraph of a message's own words, as its sentences."""
    text = _own(text)
    width = max((len(line.rstrip()) for line in text.split("\n") if len(line.split()) > 1), default=0)
    out = []
    for paragraph in _PARAGRAPH.split(text):
        found: list[str] = []
        for line in _unwrapped(paragraph, width):
            start = 0
            for end in _ENDS.finditer(line):
                found.append(line[start : end.end()])
                start = end.end()
            found.append(line[start:])
        out.append([" ".join(s.split()) for s in found if _run(s)])
    return out


def stated(quote: str, text: str) -> str:
    """The quote as the message has it, when it is one or more whole sentences in a row of one paragraph; else ""."""
    want = _run(quote)
    for said in _sentences(text) if want else []:
        for i in range(len(said)):
            for j in range(i + 1, len(said) + 1):
                if _run(" ".join(said[i:j])) == want:
                    return " ".join(said[i:j]).lstrip("-*\u2022\u2013 ")
    return ""


# -- the person --------------------------------------------------------------------------------------------------


def _address(sender: str) -> str:
    return parseaddr(sender)[1].strip().casefold()


@dataclass(frozen=True)
class _Speaker:
    address: str
    person: Person | None
    administrator: bool

    @property
    def name(self) -> str:
        return self.person.id if self.person else self.address


def _speaker(message: Message, people: People) -> _Speaker | str:
    """Who wrote the message, or the code of why nobody can be said to have."""
    address = _address(message.sender)
    ours = {o.strip().casefold().lstrip("@") for o in people.ours}
    if message.door not in PERSONS_DOORS or address in ours or address.rpartition("@")[2] in ours:
        return NOT_A_PERSONS
    if message.forwarded or not message.attributed or not address:
        return NOT_THEIR_OWN
    found = [p for p in people.roster if address in {_address(e) for e in p.emails}]
    if len({p.id for p in found}) > 1:
        return AMBIGUOUS
    administrator = address in {_address(a) for a in people.administrators}
    if not found and not administrator:
        return NOT_ON_ROSTER
    return _Speaker(address, found[0] if found else None, administrator)


def _whose(speaker: _Speaker, whose: str, signer: str | None) -> tuple[str, str | None]:
    """(why it is not kept, else ""; the person it is kept for, None for the firm)."""
    if whose == ANOTHER:
        return RELAY, None
    if whose == FIRM and speaker.administrator:
        return "", None
    person = speaker.person
    if person is None or not person.attorney:
        return (FIRM_NOT_SAID if speaker.administrator else RELAY), None
    if whose == OWN and signer is not None and signer != person.id:
        return RELAY, None
    return "", person.id


# -- the corrections ---------------------------------------------------------------------------------------------


def _in_form(item: Any) -> bool:
    return (
        isinstance(item, dict)
        and isinstance(item.get("quote"), str)
        and bool(_run(item["quote"]))
        and item.get("applies") in APPLIES
        and isinstance(item.get("about", ""), str)
        and item.get("whose", OWN) in WHOSE
    )


def _entry(item: dict[str, Any], quote: str, message: Message, people: People, request: Request) -> Entry | str:
    speaker = _speaker(message, people)
    if isinstance(speaker, str):
        return speaker
    why, person = _whose(speaker, item.get("whose", OWN), request.signer)
    if why:
        return why
    kind = request.kind if item["applies"] == EVERY_OF_KIND else None
    if item["applies"] == EVERY_OF_KIND and not kind:
        return NO_KIND
    matter = message.matter if message.door == SAVED_EMAIL and not message.confirmed else None
    if message.door == SAVED_EMAIL and not message.confirmed and not matter:
        return NO_MATTER
    scope = Scope(person, kind, matter)
    key = json.dumps([message.message_id, _run(quote), person, kind, matter])
    source = Source(message.door, message.message_id, quote, speaker.name, message.sent_at, request.request_id)
    return Entry(
        id=hashlib.sha256(key.encode()).hexdigest()[:20],
        scope=scope,
        text=quote,
        about=" ".join(item.get("about", "").split()),
        source=source,
    )


def _items(answer: Any) -> list[Any] | None:
    if answer is None:
        return []
    return answer if isinstance(answer, list) else None


def _first(quote: str, messages: Sequence[Message], judge: Any) -> tuple[Any, str]:
    """What ``judge`` keeps from the first message that holds the quote and may be kept from; else the first reason."""
    refused: tuple[str, str] | None = None
    for message in messages:
        words = stated(quote, message.text)
        if not words:
            continue
        got = judge(words, message)
        if not isinstance(got, str):
            return got, message.message_id
        refused = refused or (got, message.message_id)
    return refused or (NOT_WHOLE, "")


def decide(proposal: Any, messages: Iterable[Message], people: People, request: Request) -> Decision:
    """Each proposed correction as an entry, a fix of this document only, or a refusal."""
    items = _items(proposal)
    if items is None:
        return Decision(refused=(Refusal(0, NOT_IN_FORM),))
    given = list(messages)
    entries: dict[str, Entry] = {}
    refused: list[Refusal] = []
    here: list[int] = []
    for n, item in enumerate(items, 1):
        if not _in_form(item):
            refused.append(Refusal(n, NOT_IN_FORM))
            continue
        if item["applies"] == THIS_DOCUMENT:
            here.append(n)
            continue
        got, where = _first(item["quote"], given, lambda q, m, item=item: _entry(item, q, m, people, request))
        if isinstance(got, str):
            refused.append(Refusal(n, got, where))
        elif got.id in entries:
            refused.append(Refusal(n, REPEATED, where))
        else:
            entries[got.id] = got
    return Decision(tuple(entries.values()), tuple(refused), tuple(here))


# -- taking one back ---------------------------------------------------------------------------------------------


def _withdrawal(line: Line, quote: str, message: Message, people: People) -> Withdrawal | str:
    speaker = _speaker(message, people)
    if isinstance(speaker, str):
        return speaker
    own = speaker.person is not None and speaker.person.id == line.person
    if not own and not speaker.administrator:
        return NOT_THEIRS
    if message.sent_at <= line.stated_on:  # the words that made the line, or older ones, do not take it back
        return STATED_LATER
    return Withdrawal(line.entry_id, speaker.name, quote, message.message_id)


def withdraw(proposal: Any, messages: Iterable[Message], people: People, served: Iterable[Line]) -> Withdrawals:
    """Each served line taken back by the person it is for, or by an administrator, in their own later words."""
    items = _items(proposal)
    if items is None:
        return Withdrawals(refused=(Refusal(0, NOT_IN_FORM),))
    given, lines = list(messages), {line.number: line for line in served}
    accepted: dict[str, Withdrawal] = {}
    refused: list[Refusal] = []
    for n, item in enumerate(items, 1):
        if not isinstance(item, dict) or type(item.get("line")) is not int or not isinstance(item.get("quote"), str):
            refused.append(Refusal(n, NOT_IN_FORM))
            continue
        line = lines.get(item["line"])
        if line is None:
            refused.append(Refusal(n, NOT_A_LINE))
            continue
        got, where = _first(item["quote"], given, lambda q, m, line=line: _withdrawal(line, q, m, people))
        if isinstance(got, str):
            refused.append(Refusal(n, got, where))
        elif got.entry_id in accepted:
            refused.append(Refusal(n, REPEATED, where))
        else:
            accepted[got.entry_id] = got
    return Withdrawals(tuple(accepted.values()), tuple(refused))


__all__ = [
    "Decision",
    "Message",
    "People",
    "Person",
    "Refusal",
    "Request",
    "Withdrawal",
    "Withdrawals",
    "decide",
    "stated",
    "withdraw",
]
