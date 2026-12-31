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
  (``inbound.SESSION_INBOUND_ORIGIN``), or the one a job's wake bound the reply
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
body, the quoted thread the prompt shows with it), never one it was not. A matter
number and a date on one line of an act are one claim (a PAIR), and an email is its
source as a record is: when it holds both, together (:func:`_as_record`).
"""

from __future__ import annotations

import logging
import re
import threading
from collections import OrderedDict
from collections.abc import Iterable

from shared import inbound, inbound_bodies, provenance, request_index
from shared.identifier_filter import (
    IdentifierHit,
    IdKind,
    ProvenanceRegister,
    _canon_digits,
    _extract,
    _known_number_re,
)

logger = logging.getLogger(__name__)

#: What the firm's own email vouches for as a record does.
_EMAIL_KINDS = frozenset({IdKind.DATE, IdKind.CASE_NUMBER, IdKind.PAIR})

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


def _texts(message_id: str) -> list[str]:
    """The firm's own words in this email and its thread, or ``[]`` when the
    email is not an indexed firm request."""
    row = request_index.read_request(message_id)
    if row is None:
        return []
    texts = [inbound_bodies.body_for(message_id)]
    rows = [row]
    thread_ref = row.get("thread_ref")
    if isinstance(thread_ref, str) and thread_ref:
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


def _shown(message_id: str) -> list[str]:
    """The subject and the body of this email line for line, as the prompt shows them, or ``[]`` when it is not an
    indexed firm request. After a restart the words the index kept, whose lines it keeps too, stand in for the
    body."""
    row = request_index.read_request(message_id) or {}
    texts = [row.get("subject"), inbound_bodies.body_for(message_id) or row.get("request_text")]
    return [t for t in texts if row and isinstance(t, str) and t]


def _named(text: str, known: re.Pattern[str] | None) -> set[str]:
    """The case and matter numbers in ``text``, as it writes them: by shape, and the firm's own bare ones that a
    record read this session holds."""
    shaped = {h.raw for h in _extract(text, include_names=False) if h.kind is IdKind.CASE_NUMBER}
    return shaped | (set(known.findall(text)) if known else set())


def _may_name_another(text: str, number: str) -> bool:
    """Whether ``text`` holds a bare number that could be a second matter's: as long as ``number`` and no part of a
    date. A bare number no record read this session holds is known by nothing but its length."""
    for hit in sorted(_extract(text, include_names=False), key=lambda h: h.span, reverse=True):
        if hit.kind is IdKind.DATE:
            text = text[: hit.span[0]] + " / " + text[hit.span[1] :]
    alike = re.findall(rf"(?<![\w.,$-])\d{{{len(number)}}}(?![\w-]|[.,]\d)", text)
    return number.isdigit() and any(other != number for other in alike)


def _as_record(texts: list[str], known: re.Pattern[str] | None) -> ProvenanceRegister:
    """One email as the identifier gate reads a tool's result, its pairs included.

    A matter number and a date are a pair when ONE record holds both. An email that names one matter is such a
    record. One that names several, or may, is a collection, and only a line of it that holds both says they go
    together: the unit the gate judges the act by (``identifier_filter._extract_pairs``)."""
    shown, whole = ProvenanceRegister(), "\n".join(texts)
    shown.add_read_text(whole)
    named = _named(whole, known)
    if len({_canon_digits(n) for n in named}) == 1 and not _may_name_another(whole, min(named)):
        shown.add_record(min(named), texts)
        return shown
    for line in whole.splitlines():
        for number in _named(line, known):
            shown.add_record(number, [line])
    return shown


def _emails_read(session_id: str) -> list[ProvenanceRegister]:
    """The firm's email(s) this session was shown, each by itself: none when no email opened it, or an outsider's
    did. The one that anchors the session and the one that opened this turn are the same but for a session handed
    two."""
    origins = inbound.SESSION_INBOUND_ORIGIN
    anchor = getattr(origins.get(session_id), "message_id", "")
    known = _known_number_re(provenance.register_for(session_id).matter_numbers())
    out = []
    for mid in {anchor, origins.turn_prompt_id(session_id)} - {""}:
        try:
            out.append(_as_record(_shown(mid), known))
        except Exception:  # noqa: BLE001 — an unreadable email grants nothing
            logger.debug("firm_captions: email %s unreadable; not counted", mid, exc_info=True)
    return out


def not_in_email(hits: Iterable[IdentifierHit], session_id: str) -> list[IdentifierHit]:
    """``hits``, found in no record, less each date, case number and pair of them that the firm wrote in one email
    the session was shown."""
    hits = list(hits)
    if not any(h.kind in _EMAIL_KINDS for h in hits):
        return hits
    emails = _emails_read(session_id)
    return [h for h in hits if h.kind not in _EMAIL_KINDS or not any(e.verifies(h) for e in emails)]


def quotable(read: Iterable[str], session_id: str, message_id: str = "") -> frozenset[str]:
    """The captions a reply may name: those read off the firm's records
    (``read``, the provenance register's) and those the firm wrote to us."""
    return frozenset(read) | captions_for(session_id, message_id)


def _reset_for_tests() -> None:
    with _LOCK:
        _ANSWERED.clear()


__all__ = ["MAX_SESSIONS", "captions_for", "not_in_email", "note_answered", "quotable"]
