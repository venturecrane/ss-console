"""A reply that promises a follow-up is sent only with its owed row written (2026-12-23).

THE GAP. The Operator's reply "Let me look into that. I'll reply in this thread." (or any reply that says it
could not do what was asked, ``shared.reply_could_not``) is true only if somebody is certain to follow up. Until
this module the owed row was written by the seat AFTER the send, from its ``REPLY_SENT`` row
(``shared.smd_owed.owe_reply``), and only logged when it failed. On 2026-12-23 two such replies went out while the
seat's call to this broker timed out: the broker sent each one and wrote ``CONFIRM_SEND_DISPATCHED``, the seat
recorded ``REPLY_FAILED`` (outcome unknown) and never ``REPLY_SENT``, so no owed row was written, and the dispatch
row made the email read as answered, so the no-reply handed request never offered it. Two promises, nobody behind them.

THE RULE. The broker, which every Operator reply to a person passes (``msgraph_reply``, ``agentmail_reply``), reads
the reply's own text with the same closed classifier the seat uses, just before the vendor call. A reply that
carries a could-not code has its owed row written first (``smd_owed.owe_not_fulfilled``: once per email, and on a
seat whose switch hands it over, as the email's handed request row). When that row cannot be written, nothing is sent:
:class:`PromiseUnrecorded` is raised, which the transmit path records as ``CONFIRM_SEND_FAILED`` (refused), so no
dispatch row exists and the email stays unanswered for the no-reply handed request (``shared/no_reply_handed.py``) or
SMD's NO REPLY card. A reply with no such code is sent exactly as before.

WHO IS OWED (review, 2026-12-23). One rule, ``shared.smd_addresses.owed_to``, the one the seat's own owed row reads
(``shared.smd_owed.owe_reply``): a promise to SMD's own address leaves no firm person waiting and writes nothing.
The broker reads who the reply answers from the email itself (the participant lookup, one read, only for a
promising reply); a lookup that cannot complete counts as owed, because a promise nobody can show was SMD's own is
backed.

A PROMISE THAT DID NOT LAND. When the row this send wrote stands and the vendor call then fails, the row says so
(:func:`promise_undelivered`: not sent when the vendor refused it, may not have reached them when the answer was
lost), so whoever answers the email does not refer to a promise the person never saw.

Ids and codes only: the text is read here and never written anywhere.
"""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Callable
from typing import Any

# The overlay's stdlib classifier, copied into the broker image beside the roster's reader (Dockerfile); one copy,
# so the broker reads a reply exactly as the seat stamps it.
from shared import reply_could_not, smd_addresses  # pyright: ignore[reportMissingImports]

from . import participant_lookup, smd_owed
from .agentmail_ops import AgentMailRefused
from .broker_context import BrokerContext
from .msgraph_ops import MsGraphRefused
from .participant_fence import Anchor, FenceRefused

#: The reply verbs whose words the Operator's turn wrote. A task's bound reply and SMD's own sends are the
#: broker's words and go through their own verbs.
VERBS = frozenset({"msgraph_reply", "agentmail_reply"})
#: Each verb's channel, as the participant lookup names it.
_CHANNEL = {"msgraph_reply": "msgraph", "agentmail_reply": "agentmail"}
logger = logging.getLogger(__name__)


class PromiseUnrecorded(MsGraphRefused, AgentMailRefused):
    """The reply promises a follow-up and its owed row could not be written, so nothing was sent.

    The overlay reads the class name as the error code (``request_errors``) and tells the turn that nothing went
    out and to end it; the email then has no reply and no dispatch row, which is what the no-reply handed request reads.
    """


def code_of(payload: dict[str, Any]) -> str:
    """The could-not code of the reply text in ``payload``, or ``""``. The plain body is read where there is one
    (``comment`` on Graph, ``text`` on AgentMail), else the html, as the seat read the text it handed."""
    text = next(
        (payload.get(k) for k in ("comment", "text", "html") if isinstance(payload.get(k), str) and payload.get(k)), ""
    )
    return reply_could_not.metadata(text).get(reply_could_not.METADATA_KEY, "")


def guarded(
    broker: BrokerContext, action: str, request: dict[str, Any], reply: Callable[[dict[str, Any]], Any]
) -> Callable[[dict[str, Any]], Any]:
    """``reply`` with the owed row written before it runs, for a promising reply on one of :data:`VERBS`."""
    if action not in VERBS:
        return reply

    def send(payload: dict[str, Any]) -> Any:
        code = code_of(payload)
        wrote = owe(broker, action, request, payload, code) if code else False
        try:
            return reply(payload)
        except Exception as exc:
            if wrote:
                ref = str(payload.get("message_id") or "").strip()
                promise_undelivered(broker.audit_db_path, ref, sure=isinstance(exc, (MsGraphRefused, AgentMailRefused)))
            raise

    return send


#: What :func:`promise_undelivered` adds to the owed row (``smd_owed``)'s detail, so whoever takes it does not refer to a promise the
#: person never saw.
UNDELIVERED_SENT = "; the reply saying so was not sent, so they have not been told anything"
UNDELIVERED_UNKNOWN = "; the reply saying so may not have reached them: do not refer to it"


def owed_now(db_path: str | None, request_ref: str, graph_id: str = "") -> bool:
    """Whether an open item already owes this email (``smd_owed.owe_not_fulfilled`` then writes no second row)."""
    return bool(db_path) and smd_owed._open_for(str(db_path), request_ref, graph_id)


def promise_undelivered(db_path: str | None, message_id: str, *, sure: bool) -> int:
    """The reply whose owed row was just written did not go out (``sure``: the vendor refused it, so it was not
    sent) or its answer was lost (it may not have reached them): every open could-not row of this email says so,
    once. ``message_id``: the email's id in the mailbox. Called only for a row this send wrote. The number of rows
    marked; never raises."""
    if not db_path or not message_id:
        return 0
    marker = UNDELIVERED_SENT if sure else UNDELIVERED_UNKNOWN
    try:
        conn = smd_owed._connect(db_path)
        try:
            with conn:
                rows = [
                    (marker, smd_owed.DETAIL_MAX, r["id"])
                    for r in smd_owed.of_email(conn, "", message_id)
                    if r["kind"] == smd_owed.KIND_NOT_FULFILLED
                    and r["closed_at"] is None
                    and UNDELIVERED_SENT not in r["detail"]
                    and UNDELIVERED_UNKNOWN not in r["detail"]
                ]
                conn.executemany("UPDATE smd_owed SET detail = substr(detail || ?, 1, ?) WHERE id = ?", rows)
                return len(rows)
        finally:
            conn.close()
    except sqlite3.Error:
        logger.exception("smd_owed: an undelivered promise for %s could not be marked", message_id[-16:])
        return 0


def answers_owed(broker: BrokerContext, action: str, ref: str) -> tuple[bool, str]:
    """Whether the person the reply answers is owed (``smd_addresses.owed_to``), and the email's RFC id, both read
    from the email ``ref`` itself. A lookup that cannot complete is owed, under the mailbox's own id."""
    channel = _CHANNEL.get(action, "")
    kind = participant_lookup.CHANNEL_KIND.get(channel)
    if not kind:
        return True, ""
    try:
        asked = participant_lookup.resolver(broker, channel)(Anchor(kind, ref))
    except (FenceRefused, AttributeError, ValueError):
        return True, ""
    return smd_addresses.owed_to(asked.sender), asked.internet_message_id


def owe(broker: BrokerContext, action: str, request: dict[str, Any], payload: dict[str, Any], code: str) -> bool:
    """Write the owed row for the email ``payload`` answers, or raise :class:`PromiseUnrecorded`. True when this
    send wrote the row (no item already owed the email); False when nothing was written: the email was already owed,
    or the reply answers SMD's own address (:func:`answers_owed`)."""
    graph_id = str(payload.get("message_id") or "").strip()
    owed, rfc = answers_owed(broker, action, graph_id) if graph_id else (True, "")
    if not owed:
        return False
    ref = smd_owed.email_ref(rfc, graph_id)
    matter_ref = request.get("matter_ref")
    matter = smd_owed.inferred_matter({"id": matter_ref, "number": ""}) if isinstance(matter_ref, str) else {}
    ledger = broker.ledger
    append = ledger.append if ledger is not None else None
    fresh = bool(ref) and not owed_now(broker.audit_db_path, ref, graph_id)
    fields = {**matter, "request_graph_id": graph_id}
    if not ref or not smd_owed.owe_not_fulfilled(broker.audit_db_path, append, ref, code, **fields):
        raise PromiseUnrecorded(
            "promise_unrecorded: this reply says the Operator will follow up, and that follow-up could not be "
            "recorded, so nothing was sent."
        )
    return fresh


__all__ = [
    "UNDELIVERED_SENT",
    "UNDELIVERED_UNKNOWN",
    "VERBS",
    "PromiseUnrecorded",
    "answers_owed",
    "code_of",
    "guarded",
    "owe",
    "owed_now",
    "promise_undelivered",
]
