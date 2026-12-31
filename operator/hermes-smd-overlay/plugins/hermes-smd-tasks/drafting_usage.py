"""Agent-facing tools for a firm's drafting cost limit (2026-12-30; ss-console drafting_usage_verbs.py).

The model reads the email: is it asking what drafting has cost, or answering whether more may be spent, and does it ask
for anything besides. Code decides the rest. The email's id is filled HERE from the turn's verified inbound origin; the
broker reads the sender and their words from the mailbox, works out every figure, and writes and sends the one reply
about cost. No figure is in what these tools answer, so the turn has none to repeat.

That reply answers the cost question alone. ``asks_more`` says the email asks for something else as well: then the
email still gets its other answer, as if the cost question had not been in it. With nothing else asked, the email is
marked answered (``shared.answered_messages``), and nothing at the turn's end answers it again.

Offered only on a seat whose customer.yaml holds the ``drafting_cost_limit`` block, read when the gateway starts.
"""

from __future__ import annotations

import json
from typing import Any

from shared import answered_messages
from shared.reply_could_not import LOOK_INTO
from shared.tasks_client import TasksBrokerClient, TasksBrokerError

from .demand import _origin, _schema

BLOCK = "drafting_cost_limit"

ANSWERED = (
    "The person has been sent the reply about cost, and the email asks for nothing else. Send them nothing more and "
    "end the turn."
)
ANSWERED_IN_PART = (
    "The person has been sent the reply about cost, in an email of its own. Now do everything else this email asks, "
    "exactly as if the part about cost were not in it, and say nothing about cost."
)
NOT_SENT = (
    "The person has been sent nothing about cost. Give no figure, do not guess, and do not say whether more is "
    f'approved. In your reply write exactly this in place of an answer about cost: "{LOOK_INTO}" Do the rest of the '
    "email as usual."
)
SAY = (
    "The person has been sent nothing about cost. Give no figure, and do not say whether more is approved. In your "
    'reply write exactly this in place of an answer about cost: "{say}" Do the rest of the email as usual.'
)
COPY_AGAIN = (
    "Nothing was approved or sent: words is not in what this person wrote themselves. Call this again with their own "
    "words copied exactly. If you already did, or the yes is only in something they quoted or forwarded, call it with "
    "said unclear."
)


def _ask(action: str, args: dict[str, Any], session_id: str, **values: Any) -> str:
    origin = _origin(session_id)
    ref = str(getattr(origin, "internet_message_id", "") or "").strip()
    if origin is None or not ref:
        return _said(False, "no_email", NOT_SENT)
    more = args.get("asks_more") is True
    try:
        resp = TasksBrokerClient().drafting_usage(
            action, {"message_ref": ref, "asks_more": more, **values}
        )
    except TasksBrokerError:  # a reply that did go is the broker's to know: it refuses a second one
        return _said(False, "not_confirmed", NOT_SENT)
    outcome = str(resp.get("outcome") or "")
    if resp.get("sent") is True:
        if not more:
            answered_messages.note(origin.message_id)
        return _said(True, outcome, ANSWERED_IN_PART if more else ANSWERED)
    if outcome == "not_their_words":
        return _said(False, outcome, COPY_AGAIN)
    say = str(resp.get("say") or "")  # the broker's own sentence, for one who may not be told
    return _said(False, outcome, SAY.format(say=say) if say else NOT_SENT)


def _said(sent: bool, outcome: str, instruction: str) -> str:
    return json.dumps({"reply_sent": sent, "outcome": outcome, "instruction": instruction})


def drafting_usage(args: dict[str, Any], session_id: str = "", **_: Any) -> str:
    return _ask("drafting_usage_read", args, session_id)


def drafting_cost_approve(args: dict[str, Any], session_id: str = "", **_: Any) -> str:
    values = {k: args.get(k) for k in ("said", "amount", "words")}
    return _ask("drafting_usage_approve", args, session_id, **values)


_ASKS_MORE = {
    "type": "boolean",
    "description": (
        "True when the email also asks for anything besides this: a document, a filing, a case's status, any other "
        "question. False when this is all it asks."
    ),
}

TOOLS: dict[str, tuple[str, dict[str, Any], Any]] = {
    "drafting_usage": (
        "Answer an email that asks what the firm's drafting has cost in this billing cycle, or how much of its agreed "
        'amount is used or left, however they put it ("where are we on drafting spend?", "how close are we to the '
        'cap?"). Drafting here means the documents the Operator makes, medical chronologies and demands included. It '
        "sends the reply itself, with the figures from the seat's own record: never write a cost figure yourself, and "
        "call it whoever asks, since it decides what that person may be told. Not for how many chronology pages are "
        "used or left, an invoice, a price or the terms of the agreement, or money in a case. An email that says yes "
        "or no to spending more is drafting_cost_approve, which gives the figures too.",
        _schema({"asks_more": _ASKS_MORE}, ["asks_more"]),
        drafting_usage,
    ),
    "drafting_cost_approve": (
        "Record what a person answers when the question is whether more may be spent on the firm's drafting in this "
        "billing cycle, usually in reply to the Operator's email about the agreed amount; they may also raise it "
        'unasked. Read what they mean from the whole thread. It is only about spending on drafting: "yes, go ahead" '
        "about a case, a draft, a filing or anything else is not an answer to this, and neither is asking for a new "
        "document. It checks who wrote, decides what the answer approves, and sends the reply itself: never tell "
        "anyone yourself that more is or is not approved.",
        _schema(
            {
                "said": {
                    "type": "string",
                    "enum": ["yes", "no", "unclear"],
                    "description": (
                        'yes: they plainly allow more ("that\'s fine", "take it to 1,300"). no: they plainly do not, '
                        'or want drafting to wait. unclear: anything else, such as a condition ("only if the Example '
                        'brief needs it"), a wish to talk first ("let me ask my partner"), a question, or a yes that '
                        "could be about something else."
                    ),
                },
                "amount": {
                    "type": ["number", "null"],
                    "description": (
                        'The new total for the cycle in dollars when they name one: 1300 for "take it to 1.3k". Null '
                        'when they name none. When they name an amount to add and not a total ("another 500"), or you '
                        "cannot tell which it is, said is unclear."
                    ),
                },
                "words": {
                    "type": "string",
                    "description": (
                        "Their exact words for the answer, the amount included, copied from what they wrote in this "
                        "email, never from text they quoted or forwarded."
                    ),
                },
                "asks_more": _ASKS_MORE,
            },
            ["said", "amount", "words", "asks_more"],
        ),
        drafting_cost_approve,
    ),
}


def for_seat(tools: dict[str, Any], doc: dict[str, Any] | None) -> dict[str, Any]:
    """``tools`` without these two, on a seat whose firm has no drafting cost limit."""
    if BLOCK in (doc or {}):
        return tools
    return {name: tool for name, tool in tools.items() if name not in TOOLS}


__all__ = ["TOOLS", "drafting_cost_approve", "drafting_usage", "for_seat"]
