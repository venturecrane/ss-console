"""What the firm itself wrote in the email a turn answers: its case captions, its dates and its case numbers.

WHY (2026-12-15, vfy_01M9XZFZPPF58C095YMFQJR8HS). 13 of 14 reply holds on the
law seat that day were ``fabrication:tier2_citation``, on four emails, and
every one of those emails carried the firm's own case caption in its subject
("Re: <party> v. <party>"). The citation filter's case-name pattern matches any
"X v. Y", and the only captions exempt from it were ones the session READ from
a system of record (``shared.provenance``). A caption the attorney wrote in the
email being answered was not, so an ordinary reply naming the attorney's own
case was refused as invented authority and nothing was sent.

A caption the firm wrote to us is not one the model invented. This module is
the one place that says which captions those are, for every gate that scans a
reply or a draft to that person (the trust plugin's draft and send gates,
``hermes-smd-trust/outbound.py``, and the reply relay,
``hermes-smd-reply/relay_checks.py``):

* the email the session answers: the one that opened it
  (``inbound.SESSION_INBOUND_ORIGIN``), or the one a task's wake bound the reply
  to (:func:`note_answered`, called by the reply plugin's binding);
* only when that email is a FIRM request: the request index
  (``shared.request_index``) holds a row only for an internal, rostered,
  non-automated sender, so an outside sender's email exempts nothing;
* its subject, its own words, its whole body as received (the quoted thread
  under it, ``shared.inbound_bodies``), and every other firm request indexed in
  the same email thread.

Only CAPTIONS, harvested by the citation filter's own case-name patterns
(``provenance.harvest_captions``). Reporter cites, statutes and rules are never
exempt anywhere, so a caption followed by a reporter cite still holds. A case
name the firm did not write stays held. Every fault yields no exemption.

DATES AND CASE NUMBERS TOO (2026-12-31). The identifier gate had the same gap: the
email that opens a turn is pasted into its prompt, so no tool read it, and
``hand_over_email`` was refused for a date copied out of it. :func:`not_in_email`
reads that email as a record is read, by the same rule of whose email counts, and
narrower in one way: only the email the session was shown (its subject and its whole
body, the quoted thread the prompt shows with it), never one it was not.
"""

from __future__ import annotations

import logging
import threading
from collections import OrderedDict
from collections.abc import Iterable

from shared import inbound, inbound_bodies, provenance, request_index
from shared.identifier_filter import IdentifierHit, IdKind, ProvenanceRegister

logger = logging.getLogger(__name__)

#: What the firm's own email vouches for as a record does.
_EMAIL_KINDS = frozenset({IdKind.DATE, IdKind.CASE_NUMBER})

#: Sessions whose bound email is remembered, oldest dropped first.
MAX_SESSIONS = 256

_ANSWERED: OrderedDict[str, str] = OrderedDict()
_LOCK = threading.Lock()


def note_answered(session_id: str, message_id: str) -> None:
    """Remember the email a turn with no email of its own was bound to answer."""
    if not session_id or not isinstance(message_id, str) or not message_id:
        return
    with _LOCK:
        _ANSWERED[session_id] = message_id
        _ANSWERED.move_to_end(session_id)
        while len(_ANSWERED) > MAX_SESSIONS:
            _ANSWERED.popitem(last=False)


def _message_ids(session_id: str, message_id: str) -> list[str]:
    ids = [message_id]
    origin = inbound.SESSION_INBOUND_ORIGIN.get(session_id) if session_id else None
    ids.append(getattr(origin, "message_id", "") or "")
    with _LOCK:
        ids.append(_ANSWERED.get(session_id, "") if session_id else "")
    return list(dict.fromkeys(i for i in ids if isinstance(i, str) and i))


def _texts(message_id: str, *, thread: bool = True) -> list[str]:
    """The firm's own words in this email and (``thread``) its other requests in the same
    thread, or ``[]`` when the email is not an indexed firm request."""
    row = request_index.read_request(message_id)
    if row is None:
        return []
    texts = [inbound_bodies.body_for(message_id)]
    rows = [row]
    thread_ref = row.get("thread_ref")
    if thread and isinstance(thread_ref, str) and thread_ref:
        rows.extend(request_index.read_thread(thread_ref))
    for r in rows:
        texts.extend((r.get("subject"), r.get("request_text"), r.get("request_opening")))
    return [t for t in texts if isinstance(t, str) and t]


def captions_for(session_id: str, message_id: str = "") -> frozenset[str]:
    """The canonical captions the firm wrote in the email(s) this session answers."""
    out: set[str] = set()
    for mid in _message_ids(session_id, message_id):
        try:
            for text in _texts(mid):
                out.update(provenance.harvest_captions(text))
        except Exception:  # noqa: BLE001 — an unreadable email grants nothing
            logger.debug("firm_captions: email %s unreadable; no exemption", mid, exc_info=True)
    return frozenset(out)


def _email_read(session_id: str) -> ProvenanceRegister:
    """The firm's email(s) this session was shown, as the identifier gate reads a tool's result: empty when no
    email opened it, or an outsider's did. The one that anchors the session and the one that opened this turn are
    the same but for a session handed two."""
    shown = ProvenanceRegister()
    origins = inbound.SESSION_INBOUND_ORIGIN
    anchor = getattr(origins.get(session_id), "message_id", "")
    for mid in {anchor, origins.turn_prompt_id(session_id)} - {""}:
        try:
            for text in _texts(mid, thread=False):
                shown.add_read_text(text)
        except Exception:  # noqa: BLE001 — an unreadable email grants nothing
            logger.debug("firm_captions: email %s unreadable; not counted", mid, exc_info=True)
    return shown


def not_in_email(hits: Iterable[IdentifierHit], session_id: str) -> list[IdentifierHit]:
    """``hits``, found in no record, less each date and case number the firm wrote in the email the session was
    shown."""
    hits = list(hits)
    if not any(h.kind in _EMAIL_KINDS for h in hits):
        return hits
    shown = _email_read(session_id)
    return [h for h in hits if h.kind not in _EMAIL_KINDS or not shown.verifies(h)]


def quotable(read: Iterable[str], session_id: str, message_id: str = "") -> frozenset[str]:
    """The captions a reply may name: those read off the firm's records
    (``read``, the provenance register's) and those the firm wrote to us."""
    return frozenset(read) | captions_for(session_id, message_id)


def _reset_for_tests() -> None:
    with _LOCK:
        _ANSWERED.clear()


__all__ = ["MAX_SESSIONS", "captions_for", "not_in_email", "note_answered", "quotable"]
