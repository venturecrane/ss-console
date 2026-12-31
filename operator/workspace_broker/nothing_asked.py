"""Whether a handed request row may close because its email asked nothing: the facts the seat checks (2026-12-16).

A thank-you the Operator rightly left unanswered reached the firm's workspace as a request nothing answered, whose
lead could only write back or end it as a failure that pages SMD. The lead may now end it ``nothing_asked``. Whether
the words ask for anything is the lead's judgment. The seat never reads them for meaning; it refuses unless, in its
own record and the Operator's mailbox, every one of these is so:

* the row is an email nothing answered (``no_reply``), or one the Operator only said it would look into (2026-12-30:
  "Yes that's fine." answered with "Let me look into that"), which says nothing of the email; never one it said it
  could not do, or that has a task on it (``a_request``, :func:`a_request`);
* the Operator had already written in that thread (``no_earlier_message``), and its latest message before the email
  asked nothing in its own words: "Yes." or "The 14th." to a question of ours is an answer to act on
  (``answers_our_question``);
* the email carries nothing: no file, no forwarded email, no link to one. A picture in its body counts too, unless
  the same picture came in that sender's earlier email of the thread, as a signature's does, and so does one it shows
  that the mailbox did not list (``carries_a_file``);
* its own words, the part that is not quoted, could be read (``words_unread``) and hold no question mark, nor does a
  subject of its own (``asks_a_question``).

What this cannot catch is the lead's to judge, and passes every fact when misjudged: a request in plain words
("thanks, and please add the invoice"), an approval of something we proposed without asking ("I'll file it once you
confirm", then "ok"), a rule stated plainly ("we sign these as ..."). Such a row closes with no reply and no page; only
its ``closed_why`` says so. Nor does the seat look for a file shared as a link in the email's words.

Codes only (Law 15).
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

from records_contract import both_names

from .mail_text import html_to_text

#: The row's form and the start of its ``closed_why``.
FORM = "nothing_asked"
A_REQUEST = "a_request"
NO_EARLIER = "no_earlier_message"
A_FILE = "carries_a_file"
A_QUESTION = "asks_a_question"
OUR_QUESTION = "answers_our_question"
#: The email, or our last message before it, has no words that could be read: never taken as one that says nothing.
NO_WORDS = "words_unread"
#: An attached picture shown in an HTML body, by its content id.
_SHOWN = re.compile(r"""\bcid:([^"'\s>)]+)""", re.IGNORECASE)
#: The Greek question mark as most keyboards and mail programs write it.
_GREEK = re.compile("[\u0370-\u03ff\u1f00-\u1fff]\\s*;")
_REPLY_HEAD = re.compile(r"^(?:\s*\w{1,4}\s*:)+")
#: A web address up to its ``?name=value``: what follows is the address's, not the writer's.
_ADDRESS_QUERY = re.compile(r"(https?://[^\s?]*)\?(?=[^\s?]*=)")


def asks(words: str) -> bool:
    """Whether ``words`` hold a question mark, in any script, that is not part of a web address. The Greek one is
    often written as the semicolon it looks like."""
    plain = _ADDRESS_QUERY.sub(r"\1 ", words)
    return bool(_GREEK.search(plain)) or any("QUESTION MARK" in unicodedata.name(c, "") for c in set(plain))


def _said(part: Any) -> str:
    """An email body part (Graph's ``{content, contentType}``) as text, whole."""
    content = str(part.get("content") or "") if isinstance(part, dict) else ""
    html = isinstance(part, dict) and str(part.get("contentType") or "").lower() == "html"
    return (html_to_text(content) if html else content).strip()


def _own_part(ops: Any, graph_id: str) -> dict[str, Any]:
    """An email's own part, the one Graph says is not quoted; the whole body when that one has no words."""
    from .msgraph_lookup import _read

    read = _read(ops, ops._mail_path("messages", graph_id) + "?$select=uniqueBody,body")
    own = read.get("uniqueBody") if _said(read.get("uniqueBody")) else read.get("body")
    return own if isinstance(own, dict) else {}


def _titled(subject: str) -> str:
    """A subject without the "Re:" a mail program puts before it, in whatever language."""
    return _REPLY_HEAD.sub("", subject).strip().casefold()


def _picture(a: dict[str, Any]) -> tuple[str, int] | None:
    """A picture shown in an email's body, by its type and size; None for any other attachment."""
    from .firm_answer import file_entry

    f = file_entry(a)
    if f is None or not f["inline"] or not f["content_type"].lower().startswith("image/") or not f["size"]:
        return None
    return f["content_type"].lower(), f["size"]


def questions(words: str, subject: str, our_subjects: list[str]) -> bool:
    """Whether the email asks in its own ``words``, or in a ``subject`` that is not a reply to one of ours."""
    own_subject = _titled(subject) not in {_titled(s) for s in our_subjects}
    return asks(words) or (own_subject and asks(subject))


def a_request(reason: str, code: str, env: Any) -> bool:
    """Whether the seat's own record of the row (its reason, its refusal code, its envelope) says a thing was asked."""
    from . import answered_since, handover

    look_into = reason == handover.COULD_NOT_REPLY and code == answered_since.PROMISE
    tasked = isinstance(env, dict) and any(env.get(k) for k in (handover.TASKS, "submitted", "lane"))
    return tasked or not (reason == handover.NO_REPLY or look_into)


def refusal(row: Any, ops: Any) -> str:
    """Why the open ``row`` may not close as nothing asked ("" when it may). Raises when the mailbox cannot be read,
    or does not say what the email carries or says: could not look is never "nothing there"."""
    from . import handover_mail
    from .firm_answer import own_list

    if a_request(str(row["reason"] or ""), str(row["refusal_code"] or ""), both_names.read_text(row["envelope_json"])):
        return A_REQUEST
    conversation, graph_id = str(row["conversation_id"] or ""), str(row["request_graph_id"] or "")
    if not conversation or not graph_id:
        raise LookupError("the row's email or its conversation is not recorded")
    messages = handover_mail.thread(ops, conversation, "", with_files=True)
    email = next((m for m in messages if m["graph_message_id"] == graph_id), None)
    if email is None:
        raise LookupError("the request email is not in its thread")
    before = [m for m in messages if m["received_at"] < email["received_at"]]
    ours = [m for m in before if m["ours"]]
    if not ours:
        return NO_EARLIER
    carried = email["graph_attachments"]
    if carried is None:
        carried = own_list(ops, {"id": graph_id, "hasAttachments": email["has_attachments"]})
    if carried is None:
        raise LookupError("the email's attachments could not be listed")
    seen = {_picture(a) for m in before if m["sender"] == email["sender"] for a in m["graph_attachments"] or []}
    if any(_picture(a) is None or _picture(a) not in seen for a in carried):
        return A_FILE
    own = _own_part(ops, graph_id)
    words = _said(own)
    if len(set(_SHOWN.findall(str(own.get("content") or "")))) > len(carried):
        return A_FILE  # it shows an attached picture Graph did not list
    if not words:
        return NO_WORDS
    if questions(words, email["subject"], [m["subject"] for m in ours]):
        return A_QUESTION
    last = _said(_own_part(ops, ours[-1]["graph_message_id"]))
    if not last:
        return NO_WORDS
    return OUR_QUESTION if asks(last) else ""


__all__ = [
    "A_FILE",
    "A_QUESTION",
    "A_REQUEST",
    "FORM",
    "NO_EARLIER",
    "NO_WORDS",
    "OUR_QUESTION",
    "a_request",
    "asks",
    "questions",
    "refusal",
]
