"""Mailbox reads the verified reply binding needs (reply_binding.py).

Kept beside ``MsGraphOps`` rather than in it (that module is at the size
ceiling). Every read here is on the READ credential, and every one RAISES on a
failure to look: "could not look" must never read as "not there" or "not
answered", because either reading would let a reply through that should not go.

WHAT COUNTS AS AN EMAIL A REPLY MAY BIND TO (security review, 2026-10-06):

* it is in the INBOX (``parentFolderId`` equals the Inbox's id). ``/messages``
  spans every folder, so without this a draft, a sent item, an outbox item,
  junk, or a deleted message could be "answered";
* it is not a draft;
* its ``replyTo`` is empty or names exactly its sender. Graph's ``/reply`` sends
  to ``replyTo`` when it is set, not to ``from``, so a message whose replyTo
  names someone else would carry the reply to an address nobody verified;
* its sender is not this mailbox itself.
"""

from __future__ import annotations

import urllib.parse

from .msgraph_ops import SENT_ITEMS_FOLDER, MsGraphOps, MsGraphRefused, MsGraphTransportError
from .recipient_policy import normalize_address

_SELECT = "id,from,sender,replyTo,conversationId,receivedDateTime,isDraft,internetMessageId,parentFolderId"
#: The participant fence's own projection (participant_fence.py). Kept apart
#: from ``_SELECT`` on purpose: widening the binding's projection would hand
#: every caller of it two address lists it never asked for.
_PARTICIPANT_SELECT = "id,from,sender,toRecipients,ccRecipients,conversationId,isDraft,internetMessageId,subject"
_MAX_SENT_PAGES = 5


def _read(ops: MsGraphOps, path: str) -> dict:
    read = ops._read_credential_path
    if read is None:
        raise MsGraphTransportError("no msgraph read credential; cannot look up a message to reply to")
    return ops._request(path, "GET", None, credential_path=read, role="read")


def read_messages(ops: MsGraphOps, path: str, expand: str, max_pages: int) -> tuple[list[dict], bool]:
    """The messages of a paged list read with ``expand`` (a query suffix), and whether every page was read (no
    more pages than ``max_pages``, none off this Graph host). A read Graph refuses or fails with ``expand`` is
    made once more without it: what could not be expanded never hides the messages themselves."""
    try:
        return _message_pages(ops, path + expand, max_pages)
    except MsGraphTransportError:
        if not expand:
            raise
        return _message_pages(ops, path, max_pages)


def _message_pages(ops: MsGraphOps, path: str, max_pages: int) -> tuple[list[dict], bool]:
    found: list[dict] = []
    for _page in range(max_pages):
        page = _read(ops, path)
        found += [m for m in page.get("value") or [] if isinstance(m, dict)]
        nxt = page.get("@odata.nextLink")
        if not (isinstance(nxt, str) and nxt):
            return found, True
        if not nxt.startswith(ops._graph_base + "/"):
            return found, False
        path = nxt[len(ops._graph_base) :]
    return found, False


def _bracketed(imid: str) -> str:
    return f"<{imid.strip().strip('<>')}>"


def _quoted(value: str) -> str:
    return value.replace("'", "''")


def inbox_id(ops: MsGraphOps) -> str:
    """The Inbox folder's id in this mailbox. Raises when it cannot be read.

    Kept on ``ops`` once read: a folder id does not change for a mailbox, and
    the turn's thread read (``thread_recent``) runs under a short client
    timeout, so it must not spend a Graph read on it every turn."""
    cached = getattr(ops, "_inbox_id_cache", "")
    if isinstance(cached, str) and cached:
        return cached
    found = _read(ops, ops._mail_path("mailFolders", "inbox") + "?$select=id")
    value = str(found.get("id") or "") if isinstance(found, dict) else ""
    if not value:
        raise MsGraphTransportError("could not read this mailbox's Inbox id")
    try:
        # setattr: an attribute MsGraphOps does not declare (pyright reads a
        # plain assignment as an unknown attribute).
        setattr(ops, "_inbox_id_cache", value)
    except AttributeError:  # an ops object that takes no attribute just reads again
        pass
    return value


def _vetted(ops: MsGraphOps, m: dict, inbox: str) -> dict[str, str] | None:
    """The message as a reply target, None when it is not one, or a refusal."""
    if m.get("isDraft") is True or str(m.get("parentFolderId") or "") != inbox:
        return None
    sender = normalize_address(m.get("from") or m.get("sender"))
    imid = str(m.get("internetMessageId") or "").strip()
    if not sender or not imid:
        raise MsGraphRefused("that message names no sender or carries no internet message id; refusing")
    if sender == normalize_address(ops.mailbox()):
        raise MsGraphRefused("that message was sent by this mailbox itself; refusing")
    reply_to = m.get("replyTo") or []
    others = {normalize_address(r) for r in (reply_to if isinstance(reply_to, list) else [reply_to]) if r} - {sender}
    if others:
        raise MsGraphRefused(
            "that message asks for replies to go to an address other than its sender (replyTo), "
            "and a reply to it would reach that address; refusing"
        )
    return {
        "graph_message_id": str(m.get("id") or ""),
        "sender": sender,
        "conversation_id": str(m.get("conversationId") or ""),
        "received_at": str(m.get("receivedDateTime") or ""),
        "internet_message_id": _bracketed(imid),
    }


def find_received(ops: MsGraphOps, internet_message_id: str) -> dict[str, str] | None:
    """The one Inbox message with this RFC 5322 id, or None."""
    if not str(internet_message_id or "").strip():
        raise MsGraphRefused("no internet message id to look up")
    wanted = _bracketed(internet_message_id)
    inbox = inbox_id(ops)
    path = (
        ops._mail_path("messages")
        + f"?$select={_SELECT}&$top=10&$filter="
        + urllib.parse.quote(f"internetMessageId eq '{_quoted(wanted)}'", safe="")
    )
    value = _read(ops, path).get("value")
    found = [
        v
        for m in (value if isinstance(value, list) else [])
        if isinstance(m, dict) and _bracketed(str(m.get("internetMessageId") or "")) == wanted
        for v in [_vetted(ops, m, inbox)]
        if v is not None
    ]
    if not found:
        return None
    if len({f["sender"] for f in found}) != 1:
        raise MsGraphRefused("the Inbox copies of that message disagree on who sent it; refusing")
    return found[0]


def received_by_graph_id(ops: MsGraphOps, graph_message_id: str) -> dict[str, str] | None:
    """``find_received`` for a mailbox-local Graph id (what a turn is handed).

    The answer's id must be the id asked for: a lookup that resolved to some
    other message is refused rather than answered.
    """
    wanted = str(graph_message_id or "").strip()
    if not wanted:
        raise MsGraphRefused("no message id to look up")
    inbox = inbox_id(ops)
    try:
        m = _read(ops, ops._mail_path("messages", wanted) + f"?$select={_SELECT}")
    except MsGraphTransportError as exc:
        if getattr(exc, "status", None) == 404:
            return None
        raise
    if not isinstance(m, dict):
        return None
    if str(m.get("id") or "") != wanted:
        raise MsGraphRefused("the mailbox answered for a different message than the one named; refusing")
    return _vetted(ops, m, inbox)


def conversation_ids(ops: MsGraphOps, ref: str) -> frozenset[str]:
    """The conversation id of each copy this mailbox holds of the email ``ref``
    names (its RFC id ``<...>``, else its Graph id), and nothing else.

    No reply-target vetting (``_vetted``): this answers only "which thread is
    that email in", for a check that holds a note back (note_hand_filing.py), so
    a sender, replyTo or folder that would refuse a reply to the email says
    nothing here. Empty when the mailbox does not hold it (a 404, or an answer
    for some other message). Raises ``MsGraphTransportError`` when it cannot
    look, and ``MsGraphRefused`` for an id no Graph path can carry."""
    wanted = str(ref or "").strip()
    if not wanted:
        return frozenset()
    if wanted.startswith("<"):
        rfc = _bracketed(wanted)
        path = (
            ops._mail_path("messages")
            + "?$select=conversationId,internetMessageId&$top=10&$filter="
            + urllib.parse.quote(f"internetMessageId eq '{_quoted(rfc)}'", safe="")
        )
        got = _read(ops, path)
        value = got.get("value") if isinstance(got, dict) else None
        found = [
            m
            for m in (value if isinstance(value, list) else [])
            if isinstance(m, dict) and _bracketed(str(m.get("internetMessageId") or "")) == rfc
        ]
    else:
        try:
            m = _read(ops, ops._mail_path("messages", wanted) + "?$select=id,conversationId")
        except MsGraphTransportError as exc:
            if getattr(exc, "status", None) == 404:
                return frozenset()
            raise
        found = [m] if isinstance(m, dict) and str(m.get("id") or "") == wanted else []
    return frozenset(str(m.get("conversationId") or "") for m in found) - {""}


def _address_list(value: object) -> list[str]:
    items = value if isinstance(value, list) else []
    return [a for a in (normalize_address(v) for v in items) if a]


def participants_of(ops: MsGraphOps, graph_message_id: str) -> dict[str, object]:
    """Who sent the email with this Graph id, and whom it reached (To and Cc).

    The participant fence's read (participant_fence.py). RAISES on any failure
    to look, a 404 included, and refuses a draft, an email this mailbox sent,
    or an answer for a different message: the fence reads every one of those as
    "the request could not be verified" and sends nothing.
    """
    wanted = str(graph_message_id or "").strip()
    if not wanted:
        raise MsGraphRefused("no message id to read participants from")
    m = _read(ops, ops._mail_path("messages", wanted) + f"?$select={_PARTICIPANT_SELECT}")
    if not isinstance(m, dict) or str(m.get("id") or "") != wanted:
        raise MsGraphRefused("the mailbox answered for a different message than the one named; refusing")
    if m.get("isDraft") is True:
        raise MsGraphRefused("that message is a draft, not a request anyone sent")
    sender = normalize_address(m.get("from") or m.get("sender"))
    if not sender:
        raise MsGraphRefused("that message names no sender")
    if sender == normalize_address(ops.mailbox()):
        raise MsGraphRefused("that message was sent by this mailbox itself, not to it")
    return {
        "graph_message_id": wanted,
        "sender": sender,
        "to": _address_list(m.get("toRecipients")),
        "cc": _address_list(m.get("ccRecipients")),
        "conversation_id": str(m.get("conversationId") or ""),
        "subject": str(m.get("subject") or ""),
    }


_FILE_ATTACHMENT = "#microsoft.graph.fileAttachment"


#: What a thread's received messages are read with, for what they state.
_THREAD_SELECT = "id,subject,body,from,sender,isDraft,parentFolderId,conversationId"


def received_in_conversation(ops: MsGraphOps, conversation_id: str) -> list[dict[str, object]]:
    """Every message in this conversation that this mailbox RECEIVED into its
    Inbox (not a draft, not one it sent itself): ``{graph_message_id, sender,
    subject, body}``. Read with the read credential, paged up to the same bound
    as the Sent Items read; RAISES when it cannot look. A page past the bound
    is not read, which can only leave a message out (the caller refuses more,
    never less)."""
    if not conversation_id:
        return []
    inbox = inbox_id(ops)
    me = normalize_address(ops.mailbox())
    path = (
        ops._mail_path("messages")
        + f"?$select={_THREAD_SELECT}&$top=50&$filter="
        + urllib.parse.quote(f"conversationId eq '{_quoted(conversation_id)}'", safe="")
    )
    out: list[dict[str, object]] = []
    for _page in range(_MAX_SENT_PAGES):
        page = _read(ops, path)
        value = page.get("value")
        for m in value if isinstance(value, list) else []:
            if not isinstance(m, dict) or str(m.get("conversationId") or "") != conversation_id:
                continue
            if m.get("isDraft") is True or str(m.get("parentFolderId") or "") != inbox:
                continue
            sender = normalize_address(m.get("from") or m.get("sender"))
            if not sender or sender == me:
                continue
            out.append(
                {
                    "graph_message_id": str(m.get("id") or ""),
                    "sender": sender,
                    "subject": str(m.get("subject") or ""),
                    "body": m.get("body"),
                }
            )
        nxt = page.get("@odata.nextLink")
        if not (isinstance(nxt, str) and nxt and nxt.startswith(ops._graph_base + "/")):
            break
        path = nxt[len(ops._graph_base) :]
    return out


def _sent_in_conversation(
    ops: MsGraphOps, conversation_id: str, since: str, *, attachments: bool = False
) -> tuple[list[dict], bool]:
    """This mailbox's Sent Items in one conversation at or after ``since``, and
    whether the read was complete.

    Filtered server-side on the time (newest first, as Graph requires the
    ordered property to lead the filter) and on the conversation, and paged, so
    a long thread cannot hide its newest message past the first page. Incomplete
    when a next page leads off this Graph host or there are more pages than
    :data:`_MAX_SENT_PAGES`: each caller decides what an incomplete read means.
    A message with no ``sentDateTime`` is kept (Graph filtered it in)."""
    path = (
        ops._mail_path("mailFolders", SENT_ITEMS_FOLDER, "messages")
        + "?$select=id,sentDateTime,conversationId,hasAttachments&$top=50"
        + ("&$expand=" + urllib.parse.quote("attachments($select=name,isInline)", safe="") if attachments else "")
        + "&$orderby="
        + urllib.parse.quote("sentDateTime desc", safe="")
        + "&$filter="
        + urllib.parse.quote(f"sentDateTime ge {since} and conversationId eq '{_quoted(conversation_id)}'", safe="")
    )
    found: list[dict] = []
    for _page in range(_MAX_SENT_PAGES):
        page = _read(ops, path)
        value = page.get("value")
        for m in value if isinstance(value, list) else []:
            if not isinstance(m, dict) or str(m.get("conversationId") or "") != conversation_id:
                continue
            sent = str(m.get("sentDateTime") or "")
            if not sent or sent >= since:
                found.append(m)
        nxt = page.get("@odata.nextLink")
        if not (isinstance(nxt, str) and nxt):
            return found, True
        if not nxt.startswith(ops._graph_base + "/"):
            return found, False  # a next page we will not follow is not evidence of absence
        path = nxt[len(ops._graph_base) :]
    return found, False


def sent_in_conversation_since(ops: MsGraphOps, conversation_id: str, since: str) -> bool:
    """Whether this mailbox SENT anything in this conversation at or after ``since``.

    A reply by any path (the inbound turn, a released hold, a person in Outlook)
    counts. An unknown conversation or receipt time, or a read that could not
    reach every page, is treated as answered: the caller refuses rather than
    risk a second reply.
    """
    if not conversation_id or not since:
        return True
    found, complete = _sent_in_conversation(ops, conversation_id, since)
    return bool(found) or not complete


def sent_ids_in_conversation_since(ops: MsGraphOps, conversation_id: str, since: str) -> frozenset[str] | None:
    """The ids of what this mailbox SENT in this conversation at or after ``since``, or None when that
    cannot be told (as :func:`sent_in_conversation_since` counts as answered)."""
    if not conversation_id or not since:
        return None
    found, complete = _sent_in_conversation(ops, conversation_id, since)
    return frozenset(str(m.get("id") or "") for m in found) if complete else None


def ids_in_conversation(ops: MsGraphOps, conversation_id: str) -> frozenset[str]:
    """The ids the conversation's messages have now, in whatever folder. A message that is moved gets a
    new one."""
    path = (
        ops._mail_path("messages")
        + "?$select=id,conversationId&$top=50&$filter="
        + urllib.parse.quote(f"conversationId eq '{_quoted(conversation_id)}'", safe="")
    )
    found, _complete = read_messages(ops, path, "", _MAX_SENT_PAGES)
    return frozenset(str(m.get("id") or "") for m in found if str(m.get("conversationId") or "") == conversation_id)


def sent_file_names_in_conversation(
    ops: MsGraphOps, conversation_id: str, since: str, *, skip: frozenset[str] = frozenset()
) -> set[str]:
    """The names (case-folded) of the FILE attachments on messages this mailbox
    sent in this conversation at or after ``since``, leaving out the message ids
    in ``skip``, read back from Sent Items.

    The proof a records job's files reached the requester when SMD answered by
    hand (``records_verbs`` close, 2026-12-02). Only a file attachment counts:
    an inline one (a signature logo) does not, nor an item or a link attachment
    (a share link is a delivery outside the thread). An unknown conversation or
    time proves nothing, and a read that could not reach every page proves only
    what it saw. A failure to read raises, like every read here."""
    if not conversation_id or not since:
        return set()
    found, _complete = _sent_in_conversation(ops, conversation_id, since, attachments=True)
    names: set[str] = set()
    for m in found:
        if str(m.get("id") or "") in skip:
            continue
        listed = m.get("attachments")
        for a in listed if isinstance(listed, list) else []:
            kind = str(a.get("@odata.type") or _FILE_ATTACHMENT) if isinstance(a, dict) else ""
            if kind == _FILE_ATTACHMENT and a.get("isInline") is not True and str(a.get("name") or "").strip():
                names.add(str(a["name"]).strip().casefold())
    return names


__all__ = [
    "find_received",
    "inbox_id",
    "participants_of",
    "read_messages",
    "received_by_graph_id",
    "received_in_conversation",
    "sent_file_names_in_conversation",
    "sent_in_conversation_since",
]
