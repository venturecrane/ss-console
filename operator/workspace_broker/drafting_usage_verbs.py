"""The drafting cost limit's three verbs.

* ``usage_report`` (root, for the firm's workspace): what each request's runs cost, kept; then the email the total now
  calls for, if any.
* ``drafting_usage_read`` (gateway): ``{"message_ref", "asks_more"}``, the email that asks what drafting has cost.
* ``drafting_usage_approve`` (gateway): the same with ``said`` (``yes``, ``no`` or ``unclear``), ``amount``, the one the
  person named or null, and ``words``, their own, copied from the email.

The last two end in one answer to that person alone, written and sent here. Who sent the email, its thread and its words
are read from the mailbox; ``message_ref`` comes from the turn's verified email. The verb says what became of it,
``{"ok", "outcome", "sent"}``, never a figure.

``asks_more`` true: the email asks for something else as well. The answer then goes as a new email outside the thread,
so nothing on the seat reads the email as answered. Someone who is not an administrator gets no such email: ``say`` is
the one sentence for the turn's own reply. False: the answer is the email's one bound reply."""

from __future__ import annotations

from typing import Any

from . import asked_words, msgraph_lookup, reply_binding, thread_recent
from . import drafting_usage as rules
from . import drafting_usage_mail as mail
from . import drafting_usage_seat as seat
from . import drafting_usage_store as store
from . import drafting_usage_words as words
from .broker_context import BrokerContext
from .html_canon import plain_html
from .mailbox_keeper_classify import strip_quoted
from .msgraph_ops import MsGraphOps, MsGraphRefused, MsGraphTransportError

VERBS = ("usage_report", "drafting_usage_read", "drafting_usage_approve")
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
    kept = store.keep(str(broker.audit_db_path), requests, library_kinds=seat.library_kinds(), at=seat.now())
    mail.send_due(broker)
    return {"ok": True, **kept}


def reply_verb(
    broker: BrokerContext, action: str, request: dict[str, Any], _pid: int, _uid: int | None
) -> dict[str, Any]:
    """``drafting_usage_read`` and ``drafting_usage_approve``."""
    ref, asks_more = str(request.get("message_ref") or "").strip(), request.get("asks_more") is True
    if not ref or broker.msgraph is None:
        raise ValueError(f"{action} needs a mailbox, and the message_ref of the email it answers")
    try:
        now = seat.read(broker)
    except Exception as exc:  # noqa: BLE001 - no figure is guessed, and SMD is told
        seat.unread(broker, exc)
        return {"ok": True, "outcome": UNREAD, "sent": False}
    if now is None:
        return {"ok": True, "outcome": NO_LIMIT, "sent": False}
    email = reply_binding.request_email(broker.msgraph, ref)
    if email is None:
        return {"ok": True, "outcome": NOT_FOUND, "sent": False}
    if not rules.may_approve(email["sender"], seat.administrators(broker.customer_path)):
        text, outcome = words.private(seat.names(broker.customer_path).values()), NOT_ADMINISTRATOR
        if asks_more:
            return {"ok": True, "outcome": outcome, "sent": False, "say": text}
    elif action == "drafting_usage_read":
        text, outcome = _answer(broker, now), ANSWERED
    else:
        try:
            text, outcome = _approve(broker, now, email, request)
        except asked_words.NotTheirWords:  # the turn may copy them again: nothing was sent
            return {"ok": True, "outcome": NOT_THEIR_WORDS, "sent": False}
    try:
        sent = _tell(broker, now, email, text, asks_more)
    except (MsGraphRefused, MsGraphTransportError):  # what was approved stands
        sent = False
    return {"ok": True, "outcome": outcome, "sent": sent}


def _approve(broker: BrokerContext, now: seat.Seat, email: dict[str, str], request: dict[str, Any]) -> tuple[str, str]:
    """What the administrator's email approves, kept, and what they are told."""
    said, given, thread = str(request.get("said")), "", email["conversation_id"]
    if said == "yes":
        own = _own_words(reply_binding._ops(broker), email["graph_message_id"])
        given = asked_words.require(own, request.get("words"), "the approval")
    then = seat.read(broker, email["received_at"]) or now  # the cycle it was sent in
    asked = [e for e in store.events(then.db, then.window) if e["what"] == rules.CAP_EMAIL][-1:]
    outcome, usd = rules.approval(
        said,
        request.get("amount"),
        given,
        conversation_id=thread,
        asked=rules.Asked(asked[0]["conversation_id"], asked[0]["asked_usd"]) if asked else None,
        t=then.totals,
        settings=then.settings,
    )
    if outcome == rules.NOT_A_YES or store.of_another_cycle(then.db, then.window, thread):
        how = "" if said == "no" else f" {words.not_approved(now.totals.in_force > now.settings.per_cycle_usd)}"
        return _answer(broker, now) + how, rules.NOT_A_YES
    if outcome == rules.APPROVED:
        who, imid = email["sender"], email["internet_message_id"]
        store.record(then.db, then.window, store.APPROVAL, usd, at=now.at, who=who, email_id=imid, words=given)
    after, _opening = store.cycle_totals(then.db, then.window, then.settings)
    return words.approved(after, then.window), outcome


def _own_words(ops: MsGraphOps, graph_id: str) -> str:
    """What the person wrote in this email: nothing they quoted or forwarded, even in an email that holds only that."""
    read = msgraph_lookup._read(ops, ops._mail_path("messages", graph_id) + "?$select=uniqueBody,body")
    return strip_quoted("\n" + thread_recent._own_text(read))


def _answer(broker: BrokerContext, now: seat.Seat) -> str:
    path, held = broker.customer_path, store.events(now.db, now.window)
    whose = [e["who"] for e in held if e["what"] == store.APPROVAL and e["usd"] == now.totals.in_force]
    return words.answer(
        words.Position(
            window=now.window,
            totals=now.totals,
            opening=now.opening,
            reported_at=store.last_report(now.db, now.window),
            waiting=store.waiting(now.db),
            approved_by=seat.names(path).get(whose[0], "An administrator") if whose else "",
            zone=seat.zone(path),
            now=now.at,
        )
    )


def _tell(broker: BrokerContext, now: seat.Seat, email: dict[str, str], text: str, asks_more: bool) -> bool:
    """The one answer about cost an email gets, to its sender and nobody they copied; False when it has had it."""
    imid = email["internet_message_id"]
    if not store.record(now.db, now.window, store.REPLY, 0, at=now.at, email_id=imid):
        return False
    if not asks_more:
        said = words.signed(text)
        ask = {
            "binding": {"kind": "message", "internet_message_id": imid},
            "payload": {"comment": said, "html": plain_html(said), "asker_only": True},
        }
        try:
            reply_binding.reply_verb(broker, "msgraph_reply_bound", ask, 0, None)
            return True
        except reply_binding.BindingRefused:
            pass  # we wrote in the thread since, as to the other administrator: it goes as an email of its own
    mail.send(broker, [email["sender"]], [], words.SUBJECT, text)
    return True
