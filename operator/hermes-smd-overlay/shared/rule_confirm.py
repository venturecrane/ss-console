"""Does this reply let a held act go ahead? (ss-console#2529)

THE PROBLEM THIS SOLVES, AND WHY IT IS NOT "ASK THE MODEL". The Operator holds an
act (a calendar deletion, a records order, a commitment), says what it is about
to do under a tag, and asks "Should I go ahead?". The answer arrives as an
ordinary email: one word of the person's own on top of a full quoted thread, a
signature, and whatever the mail client bolted on. Deciding "did they say yes,
and to WHICH act" from that, by judgment, on a turn that also has to do the
person's actual work, is exactly the kind of decision that looks right in
ninety-nine transcripts and acts on a stray "ok" in the hundredth. So it is a
function, with a table, and the table is tested.

THREE THINGS MUST LINE UP, each in its own place:

1. **The act's tag in what they are answering.** ``[act 7f3a2c1d]``, in their
   own text or in the NEWEST message they quote, which is where the question is
   when they reply to it. The person never types it. A tag only in older
   history, or only in a "Re:" subject, says nothing about what this yes
   answers: "Approved" to a later, unrelated email quotes both.
2. **A plain yes, and nothing else, in their OWN text** (``shared.plain_yes``),
   read below the prompt preamble (:func:`email_body`) and above the quote
   (``shared.reply_text.split_reply``). The whole of it, less greeting,
   courtesy and sign-off, has to be agreement; anything left over asks again.
3. **The sender is an Operator administrator.**

Anything less than all three, and the Operator ASKS rather than guessing, in a
plain question. Asking costs one reply.

The looser readings here (an agreeing phrase anywhere, a negation anywhere) only
choose WHICH question an unclear answer gets. They release nothing.

RULES ARE NOT ANSWERED HERE. A standing rule applies when it is stated
(``shared.stated_rules``). ``[rule XXXXXXXX]`` stays readable because older
threads still quote it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from email.utils import parseaddr
from typing import Any

from shared import act_broker
from shared.inbound import UNTRUSTED_EMAIL_DELIMITER
from shared.plain_yes import DEFEATERS, contains_phrase, normalize, plain_yes, without_notice
from shared.reply_text import header_field, quote_header, split_reply

#: The tag the Operator puts in the readback: eight lowercase hex, in brackets.
#: Pinned to the broker's proposal-id shape (ss-console
#: operator/workspace_broker/establishment.py) and the applier's
#: ``_ADJUSTMENT_ID``; all three must agree or a confirmed rule cannot be found.
#:
#: ``[act XXXXXXXX]`` is a call an administrator lets go ahead; ``[rule XXXXXXXX]``
#: is only quoted by threads from before a rule applied at once. The id is
#: broker-minted and unique across the words, so binding is by id.
RULE_TAG = re.compile(r"\[(rule|act|ops) ([0-9a-f]{8})\]")

#: The kinds :func:`find_tags` returns unless a caller names others: the tags in
#: mail with a person at the FIRM. OPS is deliberately absent (ss-console#2546):
#: an ``[ops XXXXXXXX]`` tag names a change only SMD makes, so a message quoting
#: one is not an answer to anything the firm can release.
CONFIRMABLE_TAG_KINDS: tuple[str, ...] = ("rule", "act")

#: The tag word an operations request carries. Its own constant because three
#: places key on it and a typo in any of them is a silent miss.
OPS_TAG_KIND = "ops"

#: The proposal kind the broker stores an operations request under. Mirrors
#: ``OPS_REQUEST_KIND`` in ss-console ``operator/workspace_broker/establishment.py``.
OPS_REQUEST_KIND = "ops_request"

#: The three answers a send-as approver can give.
SEND_AS_SEND = "send"
SEND_AS_CHANGE = "change"
SEND_AS_CANCEL = "cancel"
#: Returned when the person's own text carries more than one distinct command:
#: the seat asks which, and decides nothing.
SEND_AS_AMBIGUOUS = "ambiguous"

#: ``[draft XXXXXXXX] send`` / ``[draft XXXXXXXX] cancel`` / ``[draft XXXXXXXX]
#: change: <what to change>``. The verb must follow the tag, so "please send
#: [draft X]" and a sentence that merely mentions the word are not commands. The
#: hex is matched case-insensitively (some clients upper-case a pasted tag) and
#: lowercased on the way out.
_SEND_AS_COMMAND = re.compile(
    r"\[draft ([0-9a-fA-F]{8})\][ \t]*[:,\-]?[ \t]*(send|change|cancel)\b",
    re.IGNORECASE,
)

#: What a staff member actually types when they mean yes to the draft in front
#: of them. Matched as the WHOLE of their own text, never as a substring: "ok"
#: is a send, "ok but move the date" is not, and the second must fall through to
#: the model rather than send a letter nobody edited. The tag then comes from
#: the thread they replied on (see :func:`read_send_as_command`), so nothing here
#: decides WHICH draft.
_SEND_AS_BARE_SEND: tuple[str, ...] = (
    "send",
    "send it",
    "send it as is",
    "send as is",
    "send this",
    "send that",
    "sent it",
    "approved",
    "approve",
    "approve it",
    "yes",
    "yes send it",
    "yes please send",
    "ok",
    "okay",
    "ok send it",
    "go ahead",
    "go ahead and send it",
    "looks good",
    "looks good send it",
    "fine send it",
    "that works send it",
)

#: The same, for stopping it. A cancel has to be as easy to say as a send, or
#: the person who wants to stop a letter starts hunting for the code.
_SEND_AS_BARE_CANCEL: tuple[str, ...] = (
    "cancel",
    "cancel it",
    "do not send",
    "don't send",
    "dont send",
    "do not send it",
    "don't send it",
    "scrap it",
    "kill it",
    "hold off",
    "hold it",
)

#: Every draft tag anywhere in the turn, quoted half and subject included.
#: Its own matcher, NOT :data:`RULE_TAG`: a draft must stay invisible to
#: :func:`find_tags` and :func:`resolve`, so a bare "yes" can never confirm a
#: rule off a draft tag, nor the reverse.
_DRAFT_TAG_ANY = re.compile(r"\[draft ([0-9a-fA-F]{8})\]", re.IGNORECASE)

#: A change with no tag: the words after the colon are the instruction.
_SEND_AS_BARE_CHANGE = re.compile(
    r"\A(?:change|changes|edit|revise)\b[ \t]*[:,-][ \t]*(.+)\Z", re.IGNORECASE | re.DOTALL
)

#: The signature separator, per RFC 3676 §4.3: a line of exactly "-- ". Matched
#: with an optional trailing space because plenty of clients strip it.
_SIGNATURE = re.compile(r"\A--\s*\Z")

#: Agreement found as a word or phrase anywhere in what they wrote. Enough to ask them about a held act, never to
#: release one (``shared.plain_yes``).
BARE_AFFIRMATIVES: tuple[str, ...] = (
    "yes please",
    "yes",
    "yep",
    "yeah",
    "correct",
    "that's right",
    "thats right",
    "confirmed",
    "confirm",
    "go ahead",
    "do it",
    "okay",
    "ok",
    "sounds good",
    "that works",
    "apply that",
    "apply it",
)

#: An explicit refusal, in the sender's OWN words. A strict subset of
#: :data:`DEFEATERS`: "Wait, which letters?" and "hold off until Monday" both
#: contain defeaters and neither is a refusal, so the person is asked rather than
#: told that their request was refused.
DECLINE_TOKENS: tuple[str, ...] = (
    "no",
    "nope",
    "decline",
    "declined",
    "reject",
    "rejected",
    "do not apply",
    "don't apply",
    "dont apply",
    "not applying",
)

#: A refusal is READ FROM ITS SHAPE, not found as a word (review OSB-1,
#: 2026-10-17). A whole-word search for :data:`DECLINE_TOKENS` read "Does this
#: cover the no-fault matters too?" and a "No waiver of privilege" signature
#: line as refusals, which closed somebody else's request and emailed them that
#: it was declined. So the refusal must OPEN the sender's answer line (tags and
#: a bare greeting skipped), a "no"/"nope" must be the answer itself (followed
#: by punctuation, the end of the line, or its own defeater), and a line that
#: asks a question is never a refusal: it falls to ASK.
_DECLINE_NO = re.compile(
    r"\A(?:no|nope)\b(?!-)\s*(?:[,.;:!]|\Z|(?=(?:not|don't|dont|do not|never|leave|thanks|thank)\b))",
)
_DECLINE_OPENER = re.compile(
    r"\A(?:please\s+|i\s+|we\s+)?(?:"
    + "|".join(re.escape(t) for t in DECLINE_TOKENS if t not in ("no", "nope"))
    + r")\b",
)


def _is_refusal(own: str) -> bool:
    """Whether the sender's OWN text (fence and quote already cut) is a refusal."""
    for raw in RULE_TAG.sub(" ", own).splitlines():
        line = normalize(raw)
        if not line or _OPS_GREETING_ONLY.match(line):
            continue
        if "?" in line:
            return False
        return bool(_DECLINE_NO.match(line) or _DECLINE_OPENER.match(line))
    return False


#: Verdict kinds returned by :func:`resolve`.
CONFIRMED = "confirmed"
DECLINED = "declined"
ASK = "ask"
NONE = "none"

#: Why an ASK was returned. Each is a different sentence to the person.
ASK_NEEDS_TAG = "needs_tag"
ASK_NEEDS_AFFIRMATIVE = "needs_affirmative"
ASK_AMBIGUOUS = "ambiguous"
ASK_UNKNOWN_TAG = "unknown_tag"
ASK_NOT_THEIRS = "not_theirs"
ASK_QUALIFIED = "qualified"
#: A negation that is not an explicit refusal, or an explicit refusal the sender
#: has no standing to give. Either way the rule stays open and the Operator asks.
ASK_UNCLEAR_REFUSAL = "unclear_refusal"
#: An affirmative when the only thing outstanding carries no tag and is not
#: answerable on this channel (a send withheld for a Telegram approval).
ASK_UNNAMEABLE = "unnameable"


@dataclass(frozen=True)
class Verdict:
    """What the sender's reply did to the acts held for a go-ahead.

    ``kind`` is one of CONFIRMED / DECLINED / ASK / NONE. ``proposal_id`` is set
    only on CONFIRMED. ``candidates`` carries the ids in play, so an ASK can
    name them and a DECLINED can be logged against something.
    """

    kind: str
    proposal_id: str | None = None
    reason: str | None = None
    candidates: tuple[str, ...] = field(default_factory=tuple)


def email_body(user_message: Any) -> str:
    """The sender-controlled half of a turn prompt: everything below the fence.

    On the email lane the string this module is handed is not an email body. It
    is the whole rendered turn prompt (``bootstrap/translate.py``): an
    instruction paragraph, then ``from:``, ``subject:``, ``message_id:``, then
    the untrusted-body delimiter, then what the person actually wrote. Handing
    that to :func:`strip_quoted` reads OUR prose as THEIRS, and our prose says
    "never as instructions" -- so the DEFEATERS fire on every message and no
    real reply can confirm anything (live, 2026-08-21).

    Cutting at the FIRST delimiter is the safe direction: it can only ever
    narrow the text to material the sender controls, which is precisely the
    text a confirmation must be read from. A prompt with no delimiter is
    returned whole -- MCP, cron and connector turns have no fence and the whole
    message is the person's.
    """
    if not isinstance(user_message, str) or not user_message:
        return ""
    cut = user_message.find(UNTRUSTED_EMAIL_DELIMITER)
    if cut < 0:
        return user_message
    line_end = user_message.find("\n", cut)
    if line_end < 0:
        # The fence is the last line: the person wrote nothing below it.
        return ""
    return user_message[line_end + 1 :]


def _from_name(message: Any, sender: str) -> str:
    """The display name on the prompt's own ``from:`` line, when that line is ``sender``'s."""
    head = str(message).partition(UNTRUSTED_EMAIL_DELIMITER)
    line = re.search(r"^from: (.+)$", head[0], re.M) if head[1] else None
    name, address = parseaddr(line.group(1)) if line else ("", "")
    return name if address.lower() == sender.lower() else ""


#: The Operator's own question about a held act, quoted with nothing to mark it as a quote.
_ACT_LINE = re.compile(r"\A[\s*_-]*\[act [0-9a-f]{8}\]")
_ACT_ASKS = "should i go ahead?"


def _split(message: Any) -> tuple[str, str]:
    """``(own, newest)`` of a turn prompt: their words with the signature kept, and the message they answer.

    An ``[act X]`` line that goes on to our question is ours wherever it stands, so their text ends there and it is
    what they answer; one they typed themselves ("[act X] yes") is theirs."""
    own, newest = split_reply(email_body(message))
    lines = own.splitlines()
    for i, line in enumerate(lines):
        if not _ACT_LINE.match(line):
            continue
        paragraph = "\n".join(lines[i:]).split("\n\n")[0]
        if _ACT_ASKS in normalize(paragraph):
            return "\n".join(lines[:i]).strip(), "\n".join(lines[i:])
    return own, newest


def strip_quoted(body: Any) -> str:
    """The sender's OWN words: quoted history and what follows a signature separator removed."""
    if not isinstance(body, str):
        return ""
    lines = _split(body)[0].splitlines()
    end = next((i for i, line in enumerate(lines) if _SIGNATURE.match(line)), len(lines))
    return "\n".join(lines[:end]).strip()


def requester_text(body: Any, sender: Any) -> str:
    """Everything in this message that the SENDER wrote, and nothing else.

    The sender's own words above the quoted history (:func:`strip_quoted`'s
    cut), PLUS any quoted block whose header names the sender's own address:
    an attorney who writes "the permanent changes in this email and the prior
    one" has quoted his own earlier email below his reply, and those rules are
    his too (A&P, 2026-11-04). A quoted block attributed to anyone else, a
    block whose header names no address, and
    anything nested two quotes deep are dropped: fail closed, because this text
    is what lets a rule be recorded on a turn that also read outside mail.
    """
    if not isinstance(body, str) or not body:
        return ""
    address = str(sender or "").strip().lower()
    kept: list[str] = []
    owner_is_sender = True
    in_header = False
    seen_header = False
    lines = [ln.rstrip() for ln in email_body(body).splitlines()]
    skip = 0
    for i, line in enumerate(lines):
        if skip:
            skip -= 1
            continue
        # Inside a header block first: Outlook's "Sent:" line can open a header
        # of its own, and must not reset this one's owner.
        if in_header and header_field(line):
            continue
        header = quote_header(lines, i)
        if header:
            # A new quoted block opens. Outlook prints a rule, then From:; the
            # From: line (or "On ... wrote:", however it wraps) carries the address.
            in_header = True
            seen_header = True
            owner_is_sender = bool(address) and address in "".join(lines[i : i + header]).lower()
            skip = header - 1
            continue
        in_header = False
        if _SIGNATURE.match(line):
            owner_is_sender = False
            continue
        stripped = line.lstrip()
        if stripped.startswith(">"):
            depth = len(stripped) - len(stripped.lstrip(">"))
            # Above the first header a ">" line is text pasted into the
            # sender's reply from somewhere else, not a block they authored.
            if depth == 1 and owner_is_sender and seen_header:
                kept.append(stripped[1:].lstrip())
            continue
        if owner_is_sender:
            kept.append(line)
    return "\n".join(kept).strip()


def quote_is_in(quote: Any, text: Any) -> bool:
    """Is ``quote`` a verbatim run of ``text``, modulo case, quotes, dashes
    and whitespace? At least three words: a fragment of one or two words
    proves nothing about where a rule came from."""
    if not isinstance(quote, str) or not isinstance(text, str):
        return False
    q = _fold_for_quote(quote)
    if len(q.split()) < 3:
        return False
    return q in _fold_for_quote(text)


def _fold_for_quote(text: str) -> str:
    # List markers differ between an email and a quote of it without changing
    # a single word, so they come off each line before the lines are joined.
    text = re.sub(r"(?m)^\s*(?:[-*\u2022]|\d+[.)])\s+", "", text)
    folded = normalize(text).replace("\u201c", '"').replace("\u201d", '"')
    folded = re.sub(r"[\u2010-\u2015]", "-", folded)
    return re.sub(r"\s+", " ", folded).strip(" .;:,")


def find_tags(message: Any, kinds: tuple[str, ...] = CONFIRMABLE_TAG_KINDS) -> tuple[str, ...]:
    """Every ``[rule XXXXXXXX]`` / ``[act XXXXXXXX]`` id, in order, de-duplicated.

    ``kinds`` narrows which tag WORDS count, and the default deliberately
    excludes ``ops`` (ss-console#2546): an operations request is answered by SMD
    and can never be confirmed by anybody at the firm, so it must be invisible
    to every caller on the confirmation path. The ops hook passes
    ``kinds=("ops",)`` to ask the opposite question.

    Reads the WHOLE message it is given, quoted history and a "Re:" subject
    included. Naming an act is not answering it: what a yes can release is
    :func:`answered_tags`, never this.
    """
    if not isinstance(message, str) or not message:
        return ()
    seen: list[str] = []
    for match in RULE_TAG.finditer(message):
        if match.group(1) not in kinds:
            continue
        tag = match.group(2)
        if tag not in seen:
            seen.append(tag)
    return tuple(seen)


def answered_tags(message: Any) -> tuple[str, ...]:
    """The acts this reply can be answering: tagged in the sender's own text or in the newest message they quote."""
    return find_tags("\n".join(_split(message)), ("act",))


@dataclass(frozen=True)
class Reading:
    """What the sender's own text says, before any act is considered."""

    affirmative: bool
    negated: bool
    #: An EXPLICIT refusal was written, not merely a word that defeats a yes.
    declining: bool = False


def read_own_text(body: Any) -> Reading:
    """Classify the sender's own words.

    Neither our prompt preamble nor quoted history reaches the classifier: the
    fence comes off first (:func:`email_body`), the quote and signature second
    (:func:`strip_quoted`), and a confidentiality notice last. The first two are load-bearing and each was, on its
    own, enough to make every reply unreadable in one direction or the other.
    """
    own = without_notice(strip_quoted(body))
    text = normalize(own)
    if not text:
        return Reading(affirmative=False, negated=False)
    return Reading(
        affirmative=any(contains_phrase(text, token) for token in BARE_AFFIRMATIVES)
        or plain_yes(own),
        negated=any(contains_phrase(text, token) for token in DEFEATERS),
        declining=_is_refusal(own),
    )


#: Verdict kinds returned by :func:`read_ops_reply`. ``DONE`` and ``OPS_DECLINED``
#: each END an operations request in the broker; ``OPS_NONE`` leaves it open.
OPS_DONE = "done"
OPS_DECLINED = "declined"
OPS_NONE = "none"

#: Ceiling on the quoted note. Mirrors ``MAX_OUTCOME_REASON`` in ss-console
#: ``operator/workspace_broker/establishment.py``, which re-normalizes and
#: re-truncates whatever this sends; bounding it here too keeps the sentence the
#: seat logs and the sentence the broker stores the same one.
MAX_OPS_NOTE = 300

#: A line that is nothing but a greeting, optionally with a first name. Skipped
#: when looking for the answer line, because "Hi,\n\ndone" is one of the two
#: commonest shapes a real reply takes and reading only the FIRST non-empty line
#: would answer "Hi," instead of "done". Skipping can only ever move the read
#: DOWN to the person's actual sentence: a line that carries any other word does
#: not match, so nothing meaningful can be skipped past.
_OPS_GREETING_ONLY = re.compile(
    r"\A(?:hi|hey|hello|morning|good (?:morning|afternoon|evening)|thanks|thank you|sure|ok|okay)"
    r"(?:\s+[a-z][a-z'\-]{0,30})?[\s,.:;!-]*\Z",
    re.IGNORECASE,
)

#: SMD saying the change is made. ``yes`` is DELIBERATELY absent (critique item
#: 7): a bare "yes" on this channel is as likely to be agreement with the request
#: as a statement that it was carried out, and the difference is a person being
#: told a routine exists when it does not. These four words all assert a
#: completed act.
_OPS_DONE_TOKENS = ("done", "set up", "applied", "installed")

#: A done token that IS a whole clause: it opens a clause (the boundary is what
#: makes "No problem, done." read as done while leaving "the digest is not done
#: yet" alone) AND it ends one, optionally after a completed-time phrase ("Set
#: up this morning"). Opening a clause alone was not enough (review OSB-4,
#: 2026-10-17): "Done by Friday.", "Set up a call with them first?" and
#: "Applied for access; still pending." each closed the request and told the
#: requester the change was made. Whatever follows the clause is a note.
_OPS_DONE = re.compile(
    r"(?:\A|(?<=[,;:.\-])\s*)(?P<word>" + "|".join(_OPS_DONE_TOKENS) + r")\b"
    r"(?:\s+(?:today|yesterday|just now|now|earlier(?: today)?|last night"
    r"|this (?:morning|afternoon|evening)))?"
    r"(?=\s*(?:[,;:.!\-]|\Z))",
    re.IGNORECASE,
)

#: A line that asks, or says the change is still to come, is never a done, even
#: when it opens with a done clause ("Done, pending their sign-off"). Leaving the
#: row open costs SMD one more reply; a false done tells a person a routine
#: exists when it does not.
_OPS_NOT_YET = re.compile(
    r"\?|\b(?:pending|not yet|will|going to|tomorrow|later|next (?:week|month)"
    r"|by (?:mon|tue|wed|thu|fri|sat|sun|end|eod|next|tomorrow)[a-z]*)\b",
    re.IGNORECASE,
)

#: Leading punctuation between a done clause and the note that follows it.
_OPS_NOTE_LEAD = re.compile(r"\A[\s,.;:!\-]*")

#: A bare "no" that IS the answer: at the start of the line and followed by
#: punctuation or the end of it. "No, not in this package" is a refusal; "No
#: problem, done." is not, and that one case is why this is anchored and
#: punctuated rather than a word search.
_OPS_NO_BARE = re.compile(r"\Ano\b\s*(?:[,.;:!\-]+\s*|\Z)", re.IGNORECASE)

#: A "no" carrying its own defeater: "no, cannot do that", "no not this month".
_OPS_NO_DEFEATER = re.compile(
    r"\Ano\b\s+(?=(?:not|can't|cant|cannot|won't|wont|declin(?:e|ed|ing))\b)",
    re.IGNORECASE,
)

#: A refusal that never says "no" at all. The whole line rides the notice as the
#: quoted note in this case, because "Can't do that this month" reads as a
#: refusal only WITH its opening word.
_OPS_REFUSAL_OPENER = re.compile(
    r"\A(?:declin(?:e|ed|ing)|reject(?:ed)?|not going|not possible|can't|cant|cannot|won't|wont)\b",
    re.IGNORECASE,
)

#: Any proposal tag, stripped out of a quoted note before it travels. The note
#: rides an email the Operator sends under its own name to the person who asked,
#: and a tag inside it would be a capability the seat handed onward: quoting an
#: ``[ops XXXX]`` is how an answer binds to a request, so a note carrying one
#: would let the requester's reply resolve something.
_OPS_TAG_IN_NOTE = re.compile(r"\[(?:rule|act|ops) [0-9a-f]{8}\]")


@dataclass(frozen=True)
class OpsReading:
    """What SMD's reply said about one operations request.

    ``verdict`` is :data:`OPS_DONE`, :data:`OPS_DECLINED` or :data:`OPS_NONE`.
    ``note`` is SMD's own remaining words on that line, quoted and never
    paraphrased — the Operator composing its own account of somebody else's
    business decision would be inventing client-facing content.
    """

    verdict: str
    note: str = ""


def _ops_answer_line(message: Any) -> str:
    """SMD's own answer line: below the fence, above the quote, past the hello.

    The same two cuts a confirmation gets (:func:`email_body` then
    :func:`strip_quoted`) and for the same two reasons — our prompt preamble
    carries "never" and "not", and a quoted copy of the request carries the word
    "done" from the instructions we wrote into it. Reading either would make
    every reply answer itself.
    """
    own = strip_quoted(message)
    if not own:
        return ""
    for raw in own.splitlines():
        line = raw.strip()
        if not line or _OPS_GREETING_ONLY.match(line):
            continue
        return line
    return ""


def _ops_note(text: str) -> str:
    """One line of SMD's own words, bounded, tag-free, ``""`` when there are none."""
    folded = re.sub(r"\s+", " ", _OPS_TAG_IN_NOTE.sub("", text)).strip()
    folded = folded.strip(" ,;:-")
    return folded[:MAX_OPS_NOTE]


def read_ops_reply(message: Any) -> OpsReading:
    """Did SMD say the change is made, or that they will not make it?

    A FUNCTION WITH A TABLE, for the reason :func:`resolve` is one: the answer
    ends a request in the broker and sends the person who asked a letter saying
    what SMD decided, so "is this a yes" cannot be a judgment made on a turn that
    has other work to do.

    THREE VERDICTS AND NO FOURTH. :data:`OPS_DONE` and :data:`OPS_DECLINED` each
    end the row; :data:`OPS_NONE` leaves it open and is the answer to everything
    ambiguous — an SMD reply that says "looking at it" must not resolve anything,
    because the requester would then be told the matter is settled.

    THE REFUSAL IS READ NARROWLY AND FIRST. "No" counts only at the start of the
    answer line and only when it is followed by punctuation or by its own
    defeater, so "No problem, done." is a done rather than a refusal — which is
    not a curiosity, it is how people actually write the message.
    """
    line = _ops_answer_line(message)
    if not line:
        return OpsReading(verdict=OPS_NONE)
    match = _OPS_NO_BARE.match(line) or _OPS_NO_DEFEATER.match(line)
    if match is not None:
        return OpsReading(verdict=OPS_DECLINED, note=_ops_note(line[match.end() :]))
    if _OPS_REFUSAL_OPENER.match(line):
        # The WHOLE line, opener included: "Can't do that this month" reads as a
        # refusal only with the words that make it one, and a note that dropped
        # them would quote SMD as having written "do that this month".
        return OpsReading(verdict=OPS_DECLINED, note=_ops_note(line))
    if _OPS_NOT_YET.search(line):
        return OpsReading(verdict=OPS_NONE)
    done = _OPS_DONE.search(line)
    if done is not None:
        # The note starts right after the done WORD, so a completed-time phrase
        # the clause carried ("Set up this morning") is quoted, not dropped.
        rest = line[done.end("word") :]
        return OpsReading(verdict=OPS_DONE, note=_ops_note(_OPS_NOTE_LEAD.sub("", rest)))
    return OpsReading(verdict=OPS_NONE)


@dataclass(frozen=True)
class SendAsCommand:
    """What a send-as approver's OWN text says.

    ``decision`` is :data:`SEND_AS_SEND`, :data:`SEND_AS_CHANGE`,
    :data:`SEND_AS_CANCEL` or :data:`SEND_AS_AMBIGUOUS`. ``instruction`` is the
    text after ``change:``, the person's own words, unparaphrased; ``""`` for a
    ``change`` that says nothing (the seat then asks what to change rather than
    revising towards nothing).
    """

    draft_id: str
    decision: str
    instruction: str = ""


def read_send_as_command(message: Any) -> SendAsCommand | None:
    """The send-as command in the sender's OWN text, or ``None``.

    THE TAG MUST BE IN THEIR OWN WORDS, unlike :func:`find_tags`. The approval
    email the broker sent carries the tag and the three reply forms, so a quoted
    copy of it under any reply contains "[draft X] send" verbatim. Reading the
    quoted half would let the Operator's own email approve itself. So the text
    is cut exactly as :func:`read_own_text` cuts it: below the prompt fence,
    above the quoted history, before the signature.

    ``None`` when there is no command (the message is not an answer to a send-as
    draft and the ordinary matcher runs). Two DIFFERENT commands in one reply
    (two tags, or "send" and "cancel") return :data:`SEND_AS_AMBIGUOUS` rather
    than picking one; a command repeated identically is one command.
    """
    own = strip_quoted(message)
    if not own:
        return None
    matches = list(_SEND_AS_COMMAND.finditer(own))
    if not matches:
        return _bare_send_as_command(own, message)
    distinct = {(m.group(1).lower(), m.group(2).lower()) for m in matches}
    if len(distinct) > 1:
        return SendAsCommand(draft_id="", decision=SEND_AS_AMBIGUOUS)
    first = matches[0]
    draft_id, decision = first.group(1).lower(), first.group(2).lower()
    instruction = ""
    if decision == SEND_AS_CHANGE:
        rest = own[first.end() :]
        rest = re.sub(r"\A[ \t]*[:,\-]?", "", rest, count=1)
        instruction = rest.strip()
    return SendAsCommand(draft_id=draft_id, decision=decision, instruction=instruction)


def _bare_send_as_command(own: str, message: Any) -> SendAsCommand | None:
    """A send-as answer in plain words, with the draft taken from the thread.

    Typing an eight-character code to send a letter is a tax on the one person
    the lane exists to serve, and the code is already in front of them: the
    approval email carries it in its subject, so a reply carries it back in
    ``Re:`` and in the quoted copy. So the WORDS are read from the person's own
    text (as strictly as the tagged form: whole-text equality, so "ok but change
    the date" is not a send), and WHICH draft comes from the tags anywhere in the
    turn, exactly as a bare "yes" to a rule readback resolves today.

    Two tags in the thread, or none, decide nothing and ask instead: with no tag
    the answer could belong to any open draft, and guessing would send a letter
    the person was not looking at.
    """
    said = [ln for ln in own.splitlines() if not _DRAFT_TAG_ANY.fullmatch(ln.strip())]
    text = " ".join(" ".join(said).split()).strip().strip(".!").lower()
    change = _SEND_AS_BARE_CHANGE.match(own.strip())
    if change:
        decision, instruction = SEND_AS_CHANGE, change.group(1).strip()
    elif text in _SEND_AS_BARE_SEND:
        decision, instruction = SEND_AS_SEND, ""
    elif text in _SEND_AS_BARE_CANCEL:
        decision, instruction = SEND_AS_CANCEL, ""
    else:
        return None
    tags = (
        {m.group(1).lower() for m in _DRAFT_TAG_ANY.finditer(message)}
        if isinstance(message, str)
        else set()
    )
    if not tags:
        # No draft anywhere in the turn: this is not a send-as answer at all, and
        # claiming it as an ambiguous one would swallow every bare "yes" the rule
        # and act lanes live on.
        return None
    if len(tags) > 1:
        return SendAsCommand(draft_id="", decision=SEND_AS_AMBIGUOUS)
    return SendAsCommand(draft_id=next(iter(tags)), decision=decision, instruction=instruction)


def _refused_or_ask(ids: tuple[str, ...], reading: Reading) -> Verdict:
    """A negation that named an act: a real refusal, or a question?

    DECLINED only on an EXPLICIT refusal (:data:`DECLINE_TOKENS`, not merely any
    defeater) over EXACTLY ONE act. "Wait, which letters?" carries a defeater and
    is a question; "no" over two quoted tags refuses something the seat cannot
    identify, so it asks which. A refusal spends nothing: the act stays held and
    nothing is done.
    """
    if not reading.declining or len(ids) != 1:
        return Verdict(kind=ASK, reason=ASK_UNCLEAR_REFUSAL, candidates=ids)
    return Verdict(kind=DECLINED, proposal_id=ids[0], candidates=ids)


def resolve(
    message: Any,
    pending: list[dict[str, Any]],
    is_admin: bool,
    extra_open: int = 0,
    sender: str = "",
    name: str = "",
) -> Verdict:
    """Decide what this reply did, over the acts held for a go-ahead.

    ``pending`` is the broker's open rows for this sender. ONLY AN ACT
    (``kind == "tool_call"``) CAN BE ANSWERED HERE: a rule waits for nobody
    (``shared.stated_rules``), and an operations request is SMD's to answer, so a
    caller that passes either has it dropped before the matcher sees it.

    ANY ADMINISTRATOR MAY ANSWER, AND NOBODY ELSE. An act is the firm's employee
    doing something to the firm's system of record, so the only yes that counts
    is from a person the firm authored as an Operator administrator, whoever
    asked for it. Every branch that is not a clean match returns ASK: asking
    costs one reply, and guessing costs a call nobody asked for.

    ``extra_open`` counts outstanding things that carry NO tag and so can never
    be named: today that is a withheld send waiting on a Telegram yes. They
    cannot be confirmed here, but a yes with nothing else open is answered about
    them rather than met with silence. ``sender`` is the address it came from
    (``shared.plain_yes`` tells their name from an instruction by it), and
    ``name`` the firm's own name for them, else the one on the email's From line.
    """
    held = {
        str(r["proposal_id"]): RULE_TAG.sub("", str(r.get("text") or r.get("readback") or ""))
        for r in pending
        if isinstance(r, dict)
        and r.get("proposal_id")
        and r.get("kind") == act_broker.KIND_TOOL_CALL
    }
    reading = read_own_text(message)
    if not held:
        if extra_open > 0 and reading.affirmative:
            # Something IS waiting, it just is not something a tag can name, and
            # it is not approved on this channel. Do not silently do nothing: the
            # person believes they just answered a question.
            return Verdict(kind=ASK, reason=ASK_UNNAMEABLE)
        return Verdict(kind=NONE)
    tags = answered_tags(message)
    named = tuple(t for t in tags if t in held)
    own = _split(message)[0]
    name = name or _from_name(message, sender)
    plain = any(plain_yes(own, sender, held[i], name) for i in named or held)
    if not tags:
        if plain or (reading.affirmative and not reading.negated):
            # They agreed with something, and there is something to agree with,
            # but nothing says which. Asking is cheap; picking is not.
            return Verdict(kind=ASK, reason=ASK_NEEDS_TAG, candidates=_open_ids(pending, held))
        return Verdict(kind=NONE)
    if not named:
        return Verdict(kind=ASK, reason=ASK_UNKNOWN_TAG, candidates=tags)
    if not is_admin and (plain or (reading.affirmative and not reading.negated)):
        return Verdict(kind=ASK, reason=ASK_NOT_THEIRS, candidates=named)
    if not plain:
        # A QUALIFIED answer is not a refusal, and must not be reported as one:
        # "yes but make it Friday" is agreement to something else.
        if reading.affirmative:
            return Verdict(kind=ASK, reason=ASK_QUALIFIED, candidates=named)
        if reading.negated:
            return _refused_or_ask(named, reading)
        return Verdict(kind=ASK, reason=ASK_NEEDS_AFFIRMATIVE, candidates=named)
    if len(named) > 1:
        return Verdict(kind=ASK, reason=ASK_AMBIGUOUS, candidates=named)
    return Verdict(kind=CONFIRMED, proposal_id=named[0], candidates=named)


def _open_ids(pending: list[dict[str, Any]], held: dict[str, str]) -> tuple[str, ...]:
    """The held acts' ids in the broker's order."""
    ids = (str(r.get("proposal_id")) for r in pending if isinstance(r, dict))
    return tuple(i for i in ids if i in held)


__all__ = [
    "ASK_UNCLEAR_REFUSAL",
    "ASK",
    "ASK_AMBIGUOUS",
    "ASK_NEEDS_AFFIRMATIVE",
    "ASK_NEEDS_TAG",
    "ASK_NOT_THEIRS",
    "ASK_QUALIFIED",
    "ASK_UNKNOWN_TAG",
    "ASK_UNNAMEABLE",
    "BARE_AFFIRMATIVES",
    "CONFIRMABLE_TAG_KINDS",
    "CONFIRMED",
    "DECLINED",
    "DECLINE_TOKENS",
    "DEFEATERS",
    "MAX_OPS_NOTE",
    "NONE",
    "OPS_DECLINED",
    "OPS_DONE",
    "OPS_NONE",
    "OPS_REQUEST_KIND",
    "OPS_TAG_KIND",
    "OpsReading",
    "RULE_TAG",
    "Reading",
    "SEND_AS_AMBIGUOUS",
    "SEND_AS_CANCEL",
    "SEND_AS_CHANGE",
    "SEND_AS_SEND",
    "SendAsCommand",
    "Verdict",
    "answered_tags",
    "email_body",
    "find_tags",
    "read_ops_reply",
    "read_own_text",
    "read_send_as_command",
    "resolve",
    "strip_quoted",
]
