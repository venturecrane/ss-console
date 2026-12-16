"""Whether a hand-over row may close because its email asked nothing: the facts the seat checks (2026-12-16).

A thank-you the Operator rightly left unanswered reached the firm's workspace as a request nothing answered, whose
lead could only write back or end it as a failure that pages SMD. The lead may now end it ``nothing_asked``. Whether
the words ask for anything is the lead's judgment. The seat never reads them for meaning; it refuses unless, in its
own record and the Operator's mailbox, every one of these is so:

* the row is an email nothing answered (reason ``no_reply``), never one the seat took as a job or promised to look
  into (``a_request``);
* the Operator had already written in that thread (``no_earlier_message``);
* the email carries nothing: no file, no forwarded email, no link to one. A picture in its body counts too, unless
  the same picture came in that sender's earlier email of the thread, as a signature's does (``carries_a_file``);
* its own words, the part that is not quoted, hold no question mark (``asks_a_question``).

What this cannot catch: a request in plain words ("thanks, and please add the invoice") that the lead misjudges
passes all four. It then closes with no reply and no page; only the row's ``closed_why`` says so.

Codes only (Law 15).
"""

from __future__ import annotations

import re
from typing import Any

#: The row's form and the start of its ``closed_why``.
FORM = "nothing_asked"
A_REQUEST = "a_request"
NO_EARLIER = "no_earlier_message"
A_FILE = "carries_a_file"
A_QUESTION = "asks_a_question"
#: A web address up to its ``?``: what follows is the address's, not the writer's.
_ADDRESS_QUERY = re.compile(r"(https?://[^\s?]*)\?(?=\S)")


def asks(words: str) -> bool:
    """Whether ``words`` hold a question mark that is not part of a web address."""
    plain = _ADDRESS_QUERY.sub(r"\1 ", words)
    return any(mark in plain for mark in ("?", "？", "؟"))


def _picture(a: dict[str, Any]) -> tuple[str, int] | None:
    """A picture shown in an email's body, by its type and size; None for any other attachment."""
    from .firm_answer import file_entry

    f = file_entry(a)
    if f is None or not f["inline"] or not f["content_type"].lower().startswith("image/") or not f["size"]:
        return None
    return f["content_type"].lower(), f["size"]


def refusal(row: Any, ops: Any) -> str:
    """Why the open ``row`` may not close as nothing asked ("" when it may). Raises when the mailbox cannot be read,
    or does not say what the email carries or says: could not look is never "nothing there"."""
    from . import handover, handover_mail
    from .firm_answer import _text, own_list
    from .msgraph_lookup import _read

    if str(row["reason"] or "") != handover.NO_REPLY:
        return A_REQUEST
    conversation, graph_id = str(row["conversation_id"] or ""), str(row["request_graph_id"] or "")
    if not conversation or not graph_id:
        raise LookupError("the row's email or its conversation is not recorded")
    messages = handover_mail.thread(ops, conversation, "", with_files=True)
    email = next((m for m in messages if m["graph_message_id"] == graph_id), None)
    if email is None:
        raise LookupError("the request email is not in its thread")
    before = [m for m in messages if m["received_at"] < email["received_at"]]
    if not any(m["ours"] for m in before):
        return NO_EARLIER
    carried = email["graph_attachments"]
    if carried is None:
        carried = own_list(ops, {"id": graph_id, "hasAttachments": email["has_attachments"]})
    if carried is None:
        raise LookupError("the email's attachments could not be listed")
    seen = {_picture(a) for m in before if m["sender"] == email["sender"] for a in m["graph_attachments"] or []}
    if any(_picture(a) is None or _picture(a) not in seen for a in carried):
        return A_FILE
    read = _read(ops, ops._mail_path("messages", graph_id) + "?$select=uniqueBody,body")
    own = read.get("uniqueBody") if isinstance(read.get("uniqueBody"), dict) else read.get("body")
    if not isinstance(own, dict):
        raise LookupError("the email's words could not be read")
    return A_QUESTION if asks(_text(own)) else ""


__all__ = ["A_FILE", "A_QUESTION", "A_REQUEST", "FORM", "NO_EARLIER", "asks", "refusal"]
