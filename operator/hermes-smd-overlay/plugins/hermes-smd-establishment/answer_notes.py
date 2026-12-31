"""What the agent is told once a person's answer to a held act, or to a draft that would go out from their
own address, has been read. The seat decides what an answer does; these say it."""

from __future__ import annotations

from typing import Any

from shared import act_broker, reply_reader
from shared.pending_acts import WHICH_QUESTION
from shared.rule_confirm import RULE_TAG

YES_WITH_CHANGE = "yes_with_change"

DECLINED_NOTE = (
    "The person said no to this, and it is closed: nobody will be asked about it "
    "again. Do not do it. Say plainly that it was not done, and if they described "
    "something different, put that to them instead.\n{acts}"
)

#: The broker's own sentence says how each one stands: it may already be running.
DECLINE_REFUSED_NOTE = (
    "The person said no to this, and it could not be called off, for the reason "
    "under it. Do not call it. Say what the reason says, and nothing more, about "
    "whether it was done.\n{acts}"
)

ACTS_AGREED_NOTE = (
    "An administrator agreed to what is below, so do it now. Make each call once, "
    "exactly as given, changing and adding no value, one after another, each once "
    "the one before it has answered. If one is refused, still make the rest. Then "
    "report on all of it in one reply: for each, the read-back fields its call "
    "returned and what the firm's system of record now holds, or what the refusal "
    "said. Never say one was done unless its own call returned that.\n{calls}"
)

#: Follows each of ASK_NOTES.
PUT_AGAIN = (
    " Put it to them again with its own line, word for word, which asks whether to "
    "go ahead. Ask nothing else, and never tell them which words to answer with.\n{acts}"
)

#: More than one act is open and nothing says which they mean. The model may pick
#: which ONE is put to them again; only a yes to that one releases anything.
ASK_WHICH_NOTE = (
    "More than one thing is still waiting for this person's go-ahead, and this "
    "email settled none of these:\n{acts}\n"
    "If their email says in plain words which one they mean, put that one line from "
    "the list in your reply, word for word; it asks them whether to go ahead. "
    "Otherwise describe each in a sentence and ask which one they mean, in exactly "
    f"these words: {WHICH_QUESTION} Ask nothing else, and never tell them which "
    "words to answer with."
)

#: A yes or a no that came with no sign of which message it answers (ss-console 2026-10-29).
NOT_PUT = "not_put"

#: What the reader found when it was neither a yes to exactly that nor a no. The act stays held.
ASK_NOTES: dict[str, str] = {
    NOT_PUT: (
        "The person's answer seems to be about the action below, and their email does "
        "not show that they were answering the message that asked about it. Do not do "
        "it on this turn."
    ),
    reply_reader.UNCLEAR: (
        "This email is about an action waiting for a go-ahead, and it does not say "
        "clearly whether they want it. Do not do it. Answer what they wrote."
    ),
    YES_WITH_CHANGE: (
        "The person answered with a change or a condition rather than a plain yes. "
        "That is not agreement to the action as stated, and it is not a refusal "
        "either. Do not do it. If they want something different, make the call again "
        "as they now mean it, and the seat gives you the line to ask with in place of "
        "this one."
    ),
    reply_reader.UNREAD: (
        "The person wrote back about an action waiting for a go-ahead, and this seat "
        "could not read their answer. Do not do it. Tell them plainly that their "
        "answer could not be read and nothing was done on it."
    ),
}

#: An act their email answers that is not open any more.
ACT_ENDED_NOTE = (
    "This email answers a message about an action that is not waiting for a "
    "go-ahead any more. Do not do it. Say how it stands, as given here, and "
    "nothing more about whether it was done.\n{acts}"
)
_OFFER_AGAIN = " (Offer to put it to them again.)"


def act_ended(ids: list[str]) -> str:
    """How each act stands in the broker's words. Offered again only when it was never done and is not being done."""
    lines = []
    for proposal_id in ids:
        state, how = act_broker.how_it_stands(proposal_id)
        how = how or f"act {proposal_id}: nothing was done on this email"
        lines.append(how + (_OFFER_AGAIN if state in ("lapsed", "declined") else ""))
    return ACT_ENDED_NOTE.format(acts="\n".join(lines))


#: Only what the message they answered put to them is read, so this says what was not.
OTHERS_WAITING_NOTE = (
    "These are still waiting for a go-ahead, and nothing in this email was acted on "
    "for them:\n{acts}\n"
    "If the email speaks of one of them, say that about it, as a statement. Ask no "
    "question about any of them."
)

ACT_NOT_ADMIN_NOTE = (
    "The person agreed to an action ({ids}), but only an Operator "
    "administrator can tell this seat to act on the firm's system of record, and "
    "they are not one. Nothing was recorded and nothing will be done. Say so "
    "plainly, name who can ({admins}), and do not call the tool."
)


SEND_AS_NOTES: dict[str, str] = {
    "DISPATCHED": (
        "{sender} approved the draft held as [draft {draft_id}], and it has been sent "
        "from their address. Do not send it again, by any tool. Confirm to them in "
        "one line that it went out."
    ),
    "REVISED": (
        "{sender} asked for changes to the draft held as [draft {draft_id}] instead of "
        'sending it. Nothing was sent. Their words: "{instruction}". Redraft the '
        "message with exactly those changes (the draft they were shown is quoted "
        "in their reply), then call smd_send_message again with from set to "
        "{sender}. That proposes a new act and emails them the revised draft; do "
        "not tell them anything was sent. Their original draft stays open until "
        "the replacement is proposed, so if you cannot produce the redraft, say "
        "what stopped you and tell them the draft they have is still answerable."
    ),
    "CANCELLED": (
        "The draft held as [draft {draft_id}] was cancelled. Nothing was sent. "
        "Acknowledge it to {sender} in one line."
    ),
    "EXPIRED": (
        "The draft held as [draft {draft_id}] had expired before this reply, so "
        "nothing was sent. Tell {sender} that plainly and offer to prepare it again."
    ),
    "SUPERSEDED": (
        "The draft held as [draft {draft_id}] was replaced by a newer draft{replaced}, "
        "so nothing was sent from it. Tell {sender} plainly to answer the newer one."
    ),
    # The reason says whether anything was sent: a cancel can lose to a send.
    "REFUSED": (
        "The answer about [draft {draft_id}] was not carried out: {reason}. Tell "
        "{sender} that plainly, claim nothing beyond it, and do not send the message "
        "any other way."
    ),
    # A FAILED send can be a transport fault after Graph accepted the message,
    # so this never says nothing went out: it says the send did not complete.
    "FAILED": (
        "{sender} approved [draft {draft_id}], but the send did not complete: "
        "{reason}. It is not confirmed whether it went out, and SMD is checking. "
        "Tell them that plainly. Do not retry it and do not send it any other way."
    ),
}

# Any exception here, including a timeout after the reply was handed over, at
# which point the broker may already have transmitted. So the outcome is
# stated as unknown rather than as "nothing was sent".
SEND_AS_UNREACHABLE_NOTE = (
    "This seat did not get the broker's answer to the reply about [draft "
    "{draft_id}], so it is unknown whether it was recorded or sent; SMD is "
    "checking. Tell {sender} that plainly, do not say it was sent or that it "
    "was not, and do not send the message any other way."
)

SEND_AS_CHANGE_EMPTY_NOTE = (
    "{sender} asked for a change to [draft {draft_id}] without saying what to change. "
    "Say that nothing was sent, that the draft is still waiting for their answer, and "
    "that their email did not say what to change. Ask no question."
)

SEND_AS_UNCLEAR_NOTE = (
    "{sender} answered about [draft {draft_id}], and {why}. Say plainly that nothing was "
    "sent and that the draft is still waiting for their go-ahead. Ask no question."
)
SEND_AS_WHY = {
    reply_reader.UNCLEAR: "their email does not say clearly whether to send it",
    reply_reader.UNREAD: "this seat could not read their answer",
}

SEND_AS_AMBIGUOUS_NOTE = (
    "This reply does not say which draft it answers. Say that nothing was sent, that "
    "each draft is still waiting for their answer, and name them. Ask no question."
)

SEND_AS_NO_ORIGIN_NOTE = (
    "This message names [draft {draft_id}] and did not arrive as a verified email, so "
    "no answer in it was acted on and nothing was sent. An approval to send as a staff "
    "member is accepted only by email from that person. If they are answering, say so."
)


def act_block(row: dict[str, Any]) -> str:
    """The act in the broker's own words under its tag, or ``""`` when it has none."""
    tag = f"[act {row.get('proposal_id')}]"
    readback = str(row.get("readback") or "").strip()
    if readback.startswith(tag):
        return readback
    text = str(row.get("text") or "").strip()
    return f"{tag} {text}" if text else ""


def act_lines(acts: list[dict[str, Any]]) -> str:
    return "\n".join(block for block in map(act_block, acts) if block)


def others_waiting(acts: list[dict[str, Any]]) -> str:
    """The acts nothing was done on, without their tags: they are told about here, not asked."""
    return OTHERS_WAITING_NOTE.format(acts=RULE_TAG.sub("", act_lines(acts)))
