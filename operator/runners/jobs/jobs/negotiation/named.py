"""What one read answers for one event, and the version of the instructions it answered. Pure.

A read NAMES the message that makes the event and quotes its sentence, and it judges, from closed sets and
with the document's own words it went by: when the message is dated, who sent that message and to whom, whether it is a draft, whether
the event is about THIS matter, whether a figure is stated, what shows that a figure of the firm's own was
sent, and whether an acceptance plainly accepts. What
the document means is the readers' to say; ``decide`` holds each answer to its set and its quote, needs two
of the three reads to agree on every one of them, and bounds what follows.

THE EVENT, as the record carries it (packs/law_ca/negotiation/reads.py writes the same shape):

    {"message": 0, "sentence": "...", "kind": "offer", "figure": "stated", "amount": 15000.0, "by": "...",
     "dated": "October 5, 2026",
     "from": {"who": "paying_side", "words": "..."}, "to": {"who": "our_firm", "words": "..."},
     "about": {"matter": "this_matter", "words": "..."}, "draft": false,
     "sent": {"by": "email", "message": 0, "words": "..."},                   the firm's own figure only
     "accepts": true, "answers": {"date": "2026-09-01", "words": "..."},      an acceptance only
     "plaintiff": "..."}                                                      a joint matter only
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

#: The instructions this seat decides on. The plan names it (``view.to_json`` ``asks``), the workspace reads
#: with those instructions and its record says so; a record made any other way is read again, never decided
#: (``enter_outcomes``). Bump it with any change to what a read must answer.
ASKS = "v3"

PAYING, FIRM, CLIENT, ELSE = "paying_side", "our_firm", "our_client", "someone_else"
WHO = frozenset({PAYING, FIRM, CLIENT, ELSE})
THIS, ANOTHER, UNSURE = "this_matter", "another_matter", "cannot_tell"
ABOUT = frozenset({THIS, ANOTHER, UNSURE})
#: Whether the event's amount is stated; ``limits``: it is for the policy limits and no amount is.
STATED, LIMITS, NO_FIGURE = "stated", "policy_limits", "none"
FIGURE = frozenset({STATED, LIMITS, NO_FIGURE})
#: What shows the firm's own demand, counter or 998 was sent: the email that carries it; a page of service,
#: fax or delivery; nothing.
EMAILED, DELIVERED, NOTHING = "email", "delivery", "nothing"
SENT = frozenset({EMAILED, DELIVERED, NOTHING})


@dataclass(frozen=True)
class Said:
    """One answer from a closed set, and the document's words it rests on."""

    value: str = ""
    words: str = ""


@dataclass(frozen=True)
class Named:
    """One read's answer for one event. ``message``: the making message's number (``messages.render``)."""

    message: int
    sentence: str
    kind: str
    amount: float | None = None
    #: The paying side's name: whoever makes the offer or, for the firm's own figure, whoever it is made to.
    by: str = ""
    #: The words that state the amount, in the making message or a letter it encloses.
    amount_words: str = ""
    #: The words that print the making message's own date.
    dated: str = ""
    figure: str = ""
    sender: Said = Said()
    to: Said = Said()
    about: Said = Said()
    draft: bool | None = None
    sent: Said = Said()
    #: The number of the message that is the sending email (``sent`` ``email``).
    sent_in: int | None = None
    accepts: bool | None = None
    answers: Said = Said()


def _said(raw: Any, key: str) -> Said:
    if not isinstance(raw, dict):
        return Said()
    value, words = raw.get(key), raw.get("words")
    return Said(value if isinstance(value, str) else "", words if isinstance(words, str) else "")


def _event(e: Any) -> Named | None:
    if not isinstance(e, dict):
        return None
    mi, sentence, kind, amount = e.get("message"), e.get("sentence"), e.get("kind"), e.get("amount")
    if isinstance(mi, bool) or not isinstance(mi, int) or not isinstance(sentence, str) or not isinstance(kind, str):
        return None
    number = isinstance(amount, (int, float)) and not isinstance(amount, bool)
    draft, accepts, figure = e.get("draft"), e.get("accepts"), e.get("figure")
    sent_in = (e.get("sent") or {}).get("message") if isinstance(e.get("sent"), dict) else None
    return Named(
        message=mi,
        sentence=sentence,
        kind=kind,
        amount=float(amount) if number and amount is not None else None,
        amount_words=str(e.get("amount_words") or ""),
        by=str(e.get("by") or ""),
        dated=str(e.get("dated") or ""),
        figure=figure if isinstance(figure, str) else "",
        sender=_said(e.get("from"), "who"),
        to=_said(e.get("to"), "who"),
        about=_said(e.get("about"), "matter"),
        draft=draft if isinstance(draft, bool) else None,
        sent=_said(e.get("sent"), "by"),
        sent_in=sent_in if isinstance(sent_in, int) and not isinstance(sent_in, bool) else None,
        accepts=accepts if isinstance(accepts, bool) else None,
        answers=_said(e.get("answers"), "date"),
    )


def named_from_json(raw: Any) -> list[list[Named]]:
    """One file's reads as a workspace record carries them: a list (one per read) of lists of events. An item
    that is not an event is dropped (it names nothing), an answer left out stays empty and fails its check in
    ``decide``, never guessed; a read that is not a list is an empty read."""
    reads = raw if isinstance(raw, list) else []
    return [[n for n in map(_event, read) if n is not None] if isinstance(read, list) else [] for read in reads]


__all__ = [
    "ABOUT", "ANOTHER", "ASKS", "CLIENT", "DELIVERED", "ELSE", "EMAILED", "FIGURE", "FIRM", "LIMITS", "NOTHING", "NO_FIGURE", "PAYING", "SENT",
    "STATED", "THIS", "UNSURE", "WHO", "Named", "Said", "named_from_json",
]  # fmt: skip
