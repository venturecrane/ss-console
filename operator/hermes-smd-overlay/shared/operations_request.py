"""Somebody asked for a change only SMD makes. Pass it to SMD; the person hears only that the Operator will look into it (ss#2546, 2026-12-12).

THE THIRD CATEGORY. ADR 0085's amendment of 2026-08-22 names three kinds of
change and who decides each. A person decides their own preferences. Any
Operator admin decides the firm's standards. OPERATIONS are the third: routines,
schedules, channels, memory, autonomy, and turning things on or off. Those are
made by SMD on request, and the firm's admins keep pause and off in the portal.

WHY IT NEEDED CODE AT ALL. Before this, "start sending me a digest every Monday"
got a sentence and nothing behind it. The Operator said, more or less, that
somebody would look at it, and nobody ever did, because there was no path from
that sentence to anyone at SMD. A polite acknowledgement that reaches nobody is
the failure mode this venture's doctrine calls built-but-not-wired, and it is
worse here than a plain refusal would have been: the person believes the request
is in hand.

WHAT THIS MODULE HOLDS. The fixed sentence the Operator must use, and the body
of the message that actually reaches SMD. Both are templates, and the message
carries the requester's VERBATIM address and the id of the message they wrote
it in, so the desk can read the original rather than the Operator's summary of
it.

WHAT IT DOES NOT HOLD. The send. That goes through the same gate a model's own
send goes through (:mod:`shared.send_dispatch`), so a tainted turn refuses it
exactly as it refuses any other send, and the Operator then says it could not
pass the request on rather than saying it did.
"""

from __future__ import annotations

from typing import Any

from shared.reply_could_not import LOOK_INTO

#: SMD's operations desk. Ours, not the client's, which is why it is a constant
#: here rather than an authored per-seat value: every seat's operations requests
#: reach the same desk, and a seat that could re-point it could route the firm's
#: request about its own Operator somewhere else. It still has to be authored on
#: each seat's ``scope.outbound_roster`` to be sendable at all, which is where a
#: seat says the address is reachable; this says who it is.
#:
#: A MAILBOX, NEVER A MAILING LIST (ss-console, the [ops dbd3bf32] lapse,
#: 2026-10-13 -> 10-20). It was ``team@smd.services``, which is a Google Group.
#: A Group delivering mail from a sender whose domain publishes DMARC
#: ``p=reject`` (``agentmail.to`` does) rewrites the From to the GROUP --
#: ``From: "'Brokery Agent' via Team" <team@smd.services>`` -- and keeps the
#: seat only in Reply-To. SMD answered within 40 seconds, through the Gmail API,
#: which addresses a reply to the From header: the answer went to
#: team@smd.services, whose members are SMD's mailbox and not the seat, so the
#: seat never received it (no INBOUND_RECEIVED on the seat after the card), and
#: the request lapsed "unanswered" a week later. Every reply path then depended
#: on the replier honouring Reply-To, which is not a property this seat can
#: rely on. ``scott@smd.services`` is an alias of the same mailbox and is not a
#: Group: mail to it keeps the seat's own From, so a reply built from From,
#: from Reply-To, or by hand all land on the seat. :data:`SMD_MAILING_LISTS`
#: names the Groups so the choice is checked rather than remembered.
SMD_OPERATIONS_DESK = "scott@smd.services"

#: SMD addresses that are Google Groups, and so rewrite a DMARC-strict
#: sender's From to themselves on delivery (evidence: ``List-ID:
#: <team.smd.services>`` and ``X-Google-Group-Id`` on the 2026-10-13 card). An
#: operations card must never be addressed to one: the answer to it would be
#: addressed to the Group rather than to the seat.
SMD_MAILING_LISTS: frozenset[str] = frozenset({"team@smd.services"})

if SMD_OPERATIONS_DESK in SMD_MAILING_LISTS:  # pragma: no cover -- an authoring error
    raise RuntimeError("the operations desk must be a mailbox, not a Google Group")

#: The longest summary that rides in one request. A request is a sentence or
#: two; anything longer is the person writing SMD a letter, which they can do
#: directly and which should not travel as a tool argument.
MAX_SUMMARY_CHARS = 2000

#: The subject SMD sees, and the tag is IN IT rather than only in the body
#: (ss-console#2546). Reply chains vary wildly in what they quote, and SMD's
#: answer has to carry the tag or the seat cannot bind it to the request it
#: answers; a "Re:" subject survives clients that strip the quoted body entirely.
SUBJECT = "Operations request from {sender} [ops {proposal_id}]"

BODY = """{sender} asked the {slug} Operator for an operations change.

What they asked for, as the Operator understood it:

{summary}

Their own message is {message_ref} in the Operator's mailbox. Read that rather
than this summary before acting.

Routines, schedules, channels, memory, autonomy and on/off are SMD changes
(ADR 0085). The Operator told them it will look into it and reply in their
thread, and promised nothing about when or whether it happens.

TO ANSWER, reply to this email keeping [ops {proposal_id}] in the subject:

  done                     -- you have made the change
  done, <what you did>     -- the same, with a line they will see
  no, <why not>            -- you are not making it, and your words are quoted

{requester} is told your answer once, automatically, and nothing else is sent.
An answer that is neither of those leaves the request open, and you are asked
once for a plain "done" or "no". It never lapses: it stays open, and on the
hourly triage, until it is answered, and it closes by itself when a note
SMD sends in its thread answers it.
"""

#: The one sentence the Operator says to the person about the request, whatever
#: happened behind it (2026-12-12; the owner's sentence, ``reply_could_not
#: .LOOK_INTO``). The Operator never names SMD, never says the request was
#: passed on, and never gives the firm another address: it owns the follow-up,
#: and SMD's answer reaches the person through the Operator's own outcome
#: letter or SMD's note in the thread. ``reply_could_not`` stamps the sentence
#: ``looking_into``, and the broker has already written SMD's owed row for the
#: ask in the same step (``workspace_broker/ops_owed.py``), so the reply is not
#: owed twice.
#:
#: NO STATUS (2026-12-12): the old text told the model not to say "that you have
#: started doing it", and the live reply then told an attorney his chronology
#: "has not been started", five days after it was delivered. This tool reads no
#: job, so its words carry no status and forbid stating one; a status the
#: Operator gives comes only from a job status it read.
_SAY = (
    'Reply to the person with exactly this sentence as its own paragraph: "{sentence}" '
    "Do not name SMD or anyone else as who decides or answers it, do not say it was passed "
    "on, do not give an address to write to, and do not say when or whether it will happen. "
    "Say nothing about whether any document or job has started, is under way, is done or was "
    "delivered: this step read no job's status. Answer the rest of their email as usual."
)

#: The request was recorded and SMD's card went.
FIXED_REPLY = "The request is recorded and with SMD. " + _SAY.format(sentence=LOOK_INTO)

#: The request could NOT be passed on. The person is still told the one sentence:
#: a failure on our side is not theirs to fix (never "send it yourself"). The
#: reply's ``looking_into`` stamp records it as owed to SMD.
REFUSED_REPLY = (
    "This seat COULD NOT pass the request on ({reason}); the reply you send records it for "
    "SMD. Do not say it was passed on. " + _SAY.format(sentence=LOOK_INTO)
)

#: The card was handed over and the answer was lost: SMD may hold it, and the
#: owed row already puts it in front of SMD either way.
UNKNOWN_REPLY = (
    "The request was handed to SMD but the answer was lost, so it is not confirmed that it "
    "arrived; it is recorded for SMD either way. Do not ask them to send it again. "
    + _SAY.format(sentence=LOOK_INTO)
)


def summarize(value: Any) -> str:
    """The request as the Operator understood it, bounded and whitespace-folded.

    Not sanitized beyond bounds and line folding: the desk reads the person's
    own message anyway (its id is in the body), so this is a subject line for a
    human, not a record anything acts on.
    """
    text = value.strip() if isinstance(value, str) else ""
    if not text:
        return ""
    folded = " ".join(text.split())
    return folded[:MAX_SUMMARY_CHARS]


def build(
    *,
    sender: str,
    summary: str,
    proposal_id: str,
    message_id: str = "",
    customer_slug: str = "",
) -> dict:
    """The message to SMD: recipient, subject, body.

    ``proposal_id`` is the broker-minted eight-hex id of the row this request was
    recorded under, and it is REQUIRED rather than optional (ss-console#2546): it
    is the whole of how SMD's answer finds its way back to the person who asked,
    so a message built without one would be the old silence in a new envelope. It
    is rendered into the subject as well as the body.

    ``message_id`` is the id of the email the person wrote the request in. It is
    quoted verbatim, and when it is missing the body says so rather than
    omitting the line: a desk that cannot find the original needs to know that
    is why, not to wonder whether it looked properly.
    """
    sender = sender.strip() if isinstance(sender, str) else ""
    ref = message_id.strip() if isinstance(message_id, str) else ""
    tag = proposal_id.strip().lower() if isinstance(proposal_id, str) else ""
    requester = sender or "The person who asked"
    return {
        "to": [SMD_OPERATIONS_DESK],
        "subject": SUBJECT.format(sender=sender or "an unattributed sender", proposal_id=tag),
        "text": BODY.format(
            sender=sender or "An unattributed sender",
            slug=(customer_slug or "").strip() or "client",
            summary=summary or "(the Operator recorded no summary)",
            message_ref=f"message {ref}" if ref else "not identified by the seat",
            proposal_id=tag,
            requester=requester,
        ),
    }


__all__ = [
    "BODY",
    "FIXED_REPLY",
    "LOOK_INTO",
    "MAX_SUMMARY_CHARS",
    "REFUSED_REPLY",
    "SMD_MAILING_LISTS",
    "SMD_OPERATIONS_DESK",
    "SUBJECT",
    "UNKNOWN_REPLY",
    "build",
    "summarize",
]
