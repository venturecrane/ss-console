"""Whether an inbound email is a machine's answer to the Operator's own email.

THE RULE. The webhook router drops an inbound email before any turn (no model
turn, no request card, no handed request row, no NO REPLY alarm; recorded under
``REASON``) only when ALL of these hold (:func:`drops`):

1. A machine sent it, by what the sending system declares about itself
   (:func:`is_automatic`, :func:`is_automatic_reply_class`):
   ``Auto-Submitted`` present with any value other than ``no`` (RFC 3834 §5);
   or ``Precedence`` of ``bulk``, ``junk`` or ``auto_reply`` (RFC 3834 §3.1.8);
   or, on Microsoft 365, a message class that is Exchange's automatic-reply
   class (``IPM.Note.Rules.OofTemplate.Microsoft`` and its external twin).
2. It answers an email this seat itself sent: its ``In-Reply-To`` names a
   message in the seat's own record of sent mail (Microsoft 365: the mailbox's
   Sent Items; AgentMail: the seat's sent-reply record). Only when an email
   carries no ``In-Reply-To`` at all and its type is Exchange's automatic reply
   does its conversation count instead (a conversation in Sent Items), because
   an automatic reply can only ever answer something.
3. It carries no attachment (a scanner's scan, a forwarded document: work).
4. Its sender is not one of the seat's authored ``scope.device_senders``.

Anything else, automatic or not, is delivered exactly as before: a copier's
stamped scan, a staff member's rule-forwarded mail, a list mailing to the seat.
Undecidable (no headers, a failed read) is never a drop.

Deliberately NOT a signal: ``X-Auto-Response-Suppress``. It is the sender's
request that RECIPIENTS not auto-reply to it (MS-OXCMAIL 2.2.3.2.14), which
Exchange and Outlook also put on mail a person wrote. No subject words, no
sender addresses, no names.

Header names match case-insensitively; values are trimmed and case-folded.
The header set is a mapping (AgentMail's ``headers``) or a list of
``{"name", "value"}`` pairs (Graph's ``internetMessageHeaders``).
"""

from __future__ import annotations

import re
from collections.abc import Iterator

#: The reason code a dropped automatic email is recorded under.
REASON = "automatic_mail"

_AUTO_SUBMITTED = "auto-submitted"
_PRECEDENCE = "precedence"
_IN_REPLY_TO = "in-reply-to"
_AUTOMATIC_PRECEDENCE = frozenset({"bulk", "junk", "auto_reply"})
#: Exchange's automatic-reply message classes (the OOF rule's templates, which
#: the reply is made from): the type of the message, not a name or a word.
_AUTOMATIC_REPLY_CLASSES = (
    "ipm.note.rules.ooftemplate.microsoft",
    "ipm.note.rules.externalooftemplate.microsoft",
)
_MESSAGE_ID = re.compile(r"<[^<>\s]+>")


def _pairs(headers: object) -> Iterator[tuple[str, str]]:
    """``(lower-cased name, trimmed value)`` for every readable header."""
    if isinstance(headers, dict):
        items: list[tuple[object, object]] = list(headers.items())
    elif isinstance(headers, list):
        items = [(h.get("name"), h.get("value")) for h in headers if isinstance(h, dict)]
    else:
        return
    for name, value in items:
        if not isinstance(name, str):
            continue
        values = value if isinstance(value, list) else [value]
        for v in values:
            if isinstance(v, str):
                yield name.strip().lower(), v.strip()


def is_automatic(headers: object) -> bool:
    """True when the headers say a machine sent this email (rule 1)."""
    for name, value in _pairs(headers):
        folded = value.casefold()
        if name == _AUTO_SUBMITTED and folded and folded != "no":
            return True
        if name == _PRECEDENCE and folded in _AUTOMATIC_PRECEDENCE:
            return True
    return False


def is_automatic_reply_class(message_class: object) -> bool:
    """True when the message class is Exchange's automatic-reply class."""
    if not isinstance(message_class, str):
        return False
    return message_class.strip().casefold().startswith(_AUTOMATIC_REPLY_CLASSES)


def reply_to(headers: object) -> list[str]:
    """The ``<message-id>`` values the ``In-Reply-To`` header names, in order."""
    ids: list[str] = []
    for name, value in _pairs(headers):
        if name == _IN_REPLY_TO:
            ids.extend(m for m in _MESSAGE_ID.findall(value) if m not in ids)
    return ids


def drops(*, automatic: bool, answers_own_mail: bool, has_attachments: bool, device: bool) -> bool:
    """THE RULE (module doc): every condition, or the email is delivered."""
    return automatic and answers_own_mail and not has_attachments and not device


__all__ = ["REASON", "drops", "is_automatic", "is_automatic_reply_class", "reply_to"]
