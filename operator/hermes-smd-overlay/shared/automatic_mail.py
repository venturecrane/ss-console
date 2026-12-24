"""Whether an inbound email was sent by a machine, from its standard headers.

An out-of-office, a vacation responder or a list mailing is not a request: no
person asked for anything, so it opens no turn, no request card and no
hand-over row (the webhook router drops it, ``REASON``). This is the one test,
and it reads only what the sending system declares about itself:

* ``Auto-Submitted`` present with any value other than ``no`` (RFC 3834 §5),
* ``Precedence`` of ``bulk``, ``junk`` or ``auto_reply`` (the de-facto marker
  RFC 3834 §3.1.8 describes responders setting and honouring).

Deliberately NOT a signal: ``X-Auto-Response-Suppress``. It is the sender's
request that RECIPIENTS not auto-reply to it (MS-OXCMAIL 2.2.3.2.14), which
Exchange and Outlook also put on mail a person wrote, so it cannot tell a
person from a machine. No subject words, no sender addresses, no names.

Header names match case-insensitively; values are trimmed and case-folded.
The header set is accepted as a mapping (AgentMail's ``headers``) or a list of
``{"name", "value"}`` pairs (Graph's ``internetMessageHeaders``). Anything
else, or no header set at all, is ``False``: a connector that cannot give the
headers behaves exactly as it did before this test existed.
"""

from __future__ import annotations

from collections.abc import Iterator

#: The reason code a dropped automatic email is recorded under.
REASON = "automatic_mail"

_AUTO_SUBMITTED = "auto-submitted"
_PRECEDENCE = "precedence"
_AUTOMATIC_PRECEDENCE = frozenset({"bulk", "junk", "auto_reply"})


def _pairs(headers: object) -> Iterator[tuple[str, str]]:
    """``(lower-cased name, trimmed case-folded value)`` for every readable header."""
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
                yield name.strip().lower(), v.strip().casefold()


def is_automatic(headers: object) -> bool:
    """True when the headers say a machine sent this email (see module doc)."""
    for name, value in _pairs(headers):
        if name == _AUTO_SUBMITTED and value and value != "no":
            return True
        if name == _PRECEDENCE and value in _AUTOMATIC_PRECEDENCE:
            return True
    return False


__all__ = ["REASON", "is_automatic"]
