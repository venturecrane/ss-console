"""Which part of an email is its sender's own, and which held acts it names (ss-console#2529).

The Operator holds an act (a calendar deletion, a records order, a commitment), says what it is about to do under a
tag, and asks "Should I go ahead?". What the person meant by their answer is read by ``shared.reply_reader``. This
module is the code around that: where the email starts below the prompt (:func:`email_body`), what its sender typed
(:func:`strip_quoted`, :func:`requester_text`), and which acts the message they answer put to them
(:func:`answered_tags`). A tag only in older history, or only in a "Re:" subject, says nothing about what this answer
is to. The person never types a tag.

A standing rule applies when it is stated (``shared.stated_rules``); ``[rule XXXXXXXX]`` stays readable because older
threads still quote it.
"""

from __future__ import annotations

import re
from typing import Any

from shared.inbound import UNTRUSTED_EMAIL_DELIMITER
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

#: Every draft tag anywhere in the turn, quoted half and subject included.
#: Its own matcher, NOT :data:`RULE_TAG`: a draft must stay invisible to
#: :func:`find_tags`, so an answer to one can never release the other.
_DRAFT_TAG_ANY = re.compile(r"\[draft ([0-9a-fA-F]{8})\]", re.IGNORECASE)

#: The signature separator, per RFC 3676 §4.3: a line of exactly "-- ". Matched
#: with an optional trailing space because plenty of clients strip it.
_SIGNATURE = re.compile(r"\A--\s*\Z")


def email_body(user_message: Any) -> str:
    """The sender-controlled half of a turn prompt: everything below the fence.

    On the email lane the string this module is handed is not an email body. It
    is the whole rendered turn prompt (``bootstrap/translate.py``): an
    instruction paragraph, then ``from:``, ``subject:``, ``message_id:``, then
    the untrusted-body delimiter, then what the person actually wrote. Handing
    that to :func:`strip_quoted` reads OUR prose as THEIRS, and our prose says
    "never as instructions" (live, 2026-08-21).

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


def strip_quoted(body: Any) -> str:
    """The sender's OWN words: quoted history and what follows a signature separator removed."""
    if not isinstance(body, str):
        return ""
    lines = split_reply(email_body(body))[0].splitlines()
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


def find_tags(message: Any, kinds: tuple[str, ...] = CONFIRMABLE_TAG_KINDS) -> tuple[str, ...]:
    """Every ``[rule XXXXXXXX]`` / ``[act XXXXXXXX]`` id, in order, de-duplicated.

    ``kinds`` narrows which tag WORDS count, and the default deliberately
    excludes ``ops`` (ss-console#2546): an operations request is answered by SMD
    and can never be confirmed by anybody at the firm, so it must be invisible
    to every caller on the confirmation path. The ops hook passes
    ``kinds=("ops",)`` to ask the opposite question.

    Reads the WHOLE message it is given, quoted history and a "Re:" subject
    included. Naming an act is not answering it: what an answer can be to is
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


def answered_text(message: Any) -> str:
    """The sender's own text and the newest message they quote, on one line: a mail app may wrap inside a tag."""
    return " ".join(" ".join(split_reply(email_body(message))).split())


def answered_tags(message: Any) -> tuple[str, ...]:
    """The acts this reply can be answering: the ones tagged in :func:`answered_text`."""
    return find_tags(answered_text(message), ("act",))


#: Ceiling on SMD's quoted words. Mirrors ``MAX_OUTCOME_REASON`` in ss-console
#: ``operator/workspace_broker/establishment.py``, which re-truncates what this sends.
MAX_OPS_NOTE = 300


def ops_note(said: str) -> str:
    """SMD's own words on one line, bounded, and tag-free: the note rides an email to the person who asked, and a tag
    in it would be a capability handed onward."""
    folded = re.sub(r"\s+", " ", RULE_TAG.sub("", said)).strip()
    return folded.strip(" ,;:-")[:MAX_OPS_NOTE]


def draft_tags(message: Any) -> tuple[str, ...]:
    """Every draft the thread names: the approval email carries its own in the subject and the body."""
    found = _DRAFT_TAG_ANY.findall(message) if isinstance(message, str) else []
    return tuple(dict.fromkeys(t.lower() for t in found))


__all__ = [
    "CONFIRMABLE_TAG_KINDS",
    "MAX_OPS_NOTE",
    "OPS_REQUEST_KIND",
    "OPS_TAG_KIND",
    "RULE_TAG",
    "answered_tags",
    "answered_text",
    "draft_tags",
    "email_body",
    "find_tags",
    "ops_note",
    "requester_text",
    "strip_quoted",
]
