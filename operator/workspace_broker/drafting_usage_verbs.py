"""The drafting cost limit's three verbs.

* ``usage_report`` (root, for the firm's workspace): what each request's runs cost, kept; then the email the total now
  calls for, if any.
* ``drafting_usage_read`` (gateway): ``{"message_ref", "asks_more"}``, the email that asks what drafting has cost.
* ``drafting_usage_approve`` (gateway): ``{"message_ref", "asks_more", "said", "amount", "words"}``: ``said`` ``yes``, ``no`` or
  ``unclear``, the amount the person named or null, and their own words, copied from the email.

The last two end in the one reply to that email, written and sent here. Who sent it, its thread and its words are read
from the mailbox; ``message_ref`` alone comes from the turn's verified email. The answer says what became of it,
``{"ok", "outcome", "sent", "reason"?}``, never a figure: what the person was told is in the reply.

An email gets one reply about cost, ever. ``asks_more`` true: the email asks for something else as well. The reply then
goes under a key of its own (``answered_since.COST_KIND``), which nothing on the seat reads as that email's answer, so
the rest is still owed, and it goes though the rest was answered first. False, or not given: it is the email's one
answer."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from . import answered_since, asked_words, bound_replies, reply_binding
from . import drafting_usage as rules
from . import drafting_usage_events as events
from . import drafting_usage_mail as mail
from . import drafting_usage_seat as seat
from . import drafting_usage_store as store
from . import drafting_usage_words as words
from . import msgraph_lookup, recipient_policy, thread_recent
from .broker_context import BrokerContext
from .cycle_window import AnchorInvalid
from .html_canon import plain_html
from .mailbox_keeper_classify import strip_quoted
from .msgraph_ops import MsGraphOps, MsGraphRefused, MsGraphTransportError

logger = logging.getLogger(__name__)

VERBS = ("usage_report", "drafting_usage_read", "drafting_usage_approve")
SAID = ("yes", "no", "unclear")
#: What became of the email. An approval's are ``drafting_usage``'s own (``approved``, ``nothing_changes``,
#: ``not_a_yes``).
ANSWERED, NOT_ADMINISTRATOR, NO_LIMIT = "answered", "not_an_administrator", "no_limit"
NOT_THEIR_WORDS, NOT_FOUND, UNREAD = "not_their_words", "email_not_found", "limit_unread"


def report_verb(
    broker: BrokerContext, _action: str, request: dict[str, Any], _pid: int, _uid: int | None
) -> dict[str, Any]:
    requests = request.get("requests")
    if not isinstance(requests, list):
        raise ValueError("usage_report takes a list of requests")
    kept = store.keep(seat.db_of(broker), requests, library_kinds=seat.library_kinds(), at=seat.now())
    try:
        now = seat.read(broker)
        if now is not None:
            _tell_smd(broker, now.totals)
            mail.send_due(broker, now)
    except Exception as exc:  # noqa: BLE001 - the costs are kept whatever becomes of the email, and SMD is told
        seat.unread(broker, exc)
    return {"ok": True, **kept}


def _tell_smd(broker: BrokerContext, t: rules.Totals) -> None:
    for code, runs, why in (
        (seat.UNPRICED, t.unpriced, "known only at its limit, so it is not billed"),
        (seat.UNKNOWN_STEP, t.unknown_steps, "at a step nobody classified, so it is free"),
    ):
        for run in runs:
            request_id, _, name = run.partition("/")
            seat.page_once(broker, code, request_id, f"{name}: a drafting run {why}")


def reply_verb(
    broker: BrokerContext, action: str, request: dict[str, Any], _pid: int, _uid: int | None
) -> dict[str, Any]:
    """``drafting_usage_read`` and ``drafting_usage_approve``."""
    ref = str(request.get("message_ref") or "").strip()
    if not ref:
        raise ValueError(f"{action} needs the message_ref of the email it answers")
    if action == "drafting_usage_approve" and request.get("said") not in SAID:
        raise ValueError(f"said must be one of {list(SAID)}")
    asks_more = request.get("asks_more", False)
    if not isinstance(asks_more, bool):
        raise ValueError("asks_more is true or false")
    if broker.msgraph is None:
        raise ValueError("no mailbox on this seat")
    try:
        now = seat.read(broker)
    except (rules.LimitUnread, AnchorInvalid) as exc:
        seat.unread(broker, exc)
        return {"ok": True, "outcome": UNREAD, "sent": False}
    if now is None:
        return {"ok": True, "outcome": NO_LIMIT, "sent": False}
    email = reply_binding.request_email(broker.msgraph, ref)
    if email is None:
        return {"ok": True, "outcome": NOT_FOUND, "sent": False}
    if not rules.may_approve(email["sender"], seat.administrators(broker.customer_path)):
        text, outcome = words.private(seat.names(broker.customer_path).values()), NOT_ADMINISTRATOR
    elif action == "drafting_usage_read":
        text, outcome = _answer(broker, now), ANSWERED
    else:
        try:
            text, outcome = _approve(broker, now, email, request)
        except asked_words.NotTheirWords as exc:  # the turn may copy them again: nothing was sent
            return {"ok": True, "outcome": NOT_THEIR_WORDS, "sent": False, "reason": str(exc)}
    return _reply(broker, email, words.signed(text), outcome, asks_more=asks_more)


def _approve(broker: BrokerContext, now: seat.Seat, email: dict[str, str], request: dict[str, Any]) -> tuple[str, str]:
    """What the administrator's email approves, kept, and what they are told."""
    said, amount, given = str(request["said"]), request.get("amount"), ""
    if said == "yes":
        own = _own_words(reply_binding._ops(broker), email["graph_message_id"])
        given = asked_words.require(own, request.get("words"), "the approval")
    asked = events.newest_asked(now.db, now.window)
    outcome, usd = rules.approval(
        said, amount, given, conversation_id=email["conversation_id"], asked=asked, t=now.totals, settings=now.settings
    )
    if outcome == rules.NOT_A_YES:
        return _answer(broker, now), outcome
    if outcome == rules.APPROVED:
        imid = email["internet_message_id"]
        store.record_approval(now.db, now.window, usd, who=email["sender"], email_id=imid, words=given, at=now.at)
    after, _opening = store.cycle_totals(now.db, now.window, now.settings)
    return words.approved(after, now.window), outcome


def _own_words(ops: MsGraphOps, graph_id: str) -> str:
    """What the person wrote in this email: nothing they quoted or forwarded, even in an email that holds only that."""
    read = msgraph_lookup._read(ops, ops._mail_path("messages", graph_id) + "?$select=uniqueBody,body")
    return strip_quoted("\n" + thread_recent._own_text(read))


def _answer(broker: BrokerContext, now: seat.Seat) -> str:
    path = broker.customer_path
    approver = events.approved_by(now.db, now.window, now.totals.in_force)
    return words.answer(
        words.Position(
            window=now.window,
            totals=now.totals,
            opening=now.opening,
            reported_at=events.last_report(now.db),
            waiting=len(events.held(now.db)),
            approved_by=seat.names(path).get(approver, "An administrator") if approver else "",
            zone=seat.zone(path),
            now=now.at,
        )
    )


def _bound(
    broker: BrokerContext, email: dict[str, str], binding: dict[str, str], asks_more: bool
) -> reply_binding.Verified:
    """The reply's binding, checked; ``BindingRefused`` when the email has had its reply about cost."""
    imid, db = email["internet_message_id"], seat.db_of(broker)
    key = f"{answered_since.COST_KIND}:{imid}"
    why = recipient_policy.reply_refusal(broker.customer_path, email["sender"], "", job=False) or ""
    oldest = datetime.now(timezone.utc) - timedelta(days=reply_binding.RECENCY_DAYS)
    if any(bound_replies.claimed(db, k) for k in (key, f"message:{imid}")):
        why = "that email has already had its reply about drafting cost"
    elif asks_more and email["received_at"] < oldest.strftime("%Y-%m-%dT%H:%M:%SZ"):
        why = f"that email is older than {reply_binding.RECENCY_DAYS} days"
    if why:
        reply_binding._audit(broker, "send_refused", binding, reason=why)
        raise reply_binding.BindingRefused(why)
    if not asks_more:
        return reply_binding._verified_or_audited(broker, binding, "send")
    return reply_binding.Verified(
        kind="message",
        key=key,
        job_id="",
        internet_message_id=imid,
        graph_message_id=email["graph_message_id"],
        sender=email["sender"],
        conversation_id=email["conversation_id"],
    )


def _reply(broker: BrokerContext, email: dict[str, str], text: str, outcome: str, *, asks_more: bool) -> dict[str, Any]:
    """The one reply about cost. What was approved stands whether or not it could go."""
    ask = {
        "binding": {"kind": "message", "internet_message_id": email["internet_message_id"]},
        "payload": {"comment": text, "html": plain_html(text)},
        "session_id": "",
    }
    try:
        v = _bound(broker, email, ask["binding"], asks_more)
        reply_binding.send_verified(broker, "msgraph_reply_bound", ask, v)
    except (MsGraphRefused, MsGraphTransportError) as exc:
        logger.warning("drafting usage: the reply did not go (%s)", type(exc).__name__)
        return {"ok": True, "outcome": outcome, "sent": False, "reason": str(exc)}
    return {"ok": True, "outcome": outcome, "sent": True}


__all__ = ["SAID", "VERBS", "reply_verb", "report_verb"]
