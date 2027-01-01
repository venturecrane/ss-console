"""The two emails to the firm's administrators, sent by code: drafting is near its amount, and has reached it.

Which one is due is ``drafting_usage.email_due``'s. Each is on record before it is sent, so two reports in one minute
send one. One Graph refused is given back and tried again; one whose outcome is not known is never sent again. SMD is
paged for either."""

from __future__ import annotations

import time

from . import drafting_usage as rules
from . import drafting_usage_seat as seat
from . import drafting_usage_store as store
from . import drafting_usage_words as words
from .broker_context import BrokerContext
from .html_canon import plain_html
from .msgraph_ops import MsGraphRefused, MsGraphTransportError, collect_recipients
from .participant_fence import LANE_DRAFTING_COST
from .transmit_verbs import dispatch_transmit

#: When each seat's email was last tried on its clock, by this process, and how often it is.
_TRIED: dict[str, float] = {}
_HOUR_S = 3600.0


def tick(broker: BrokerContext) -> None:
    """On the seat's clock, once an hour: no report comes once nothing is underway, and an email may not have gone."""
    db, clock = str(broker.audit_db_path), time.monotonic()
    if clock - _TRIED.get(db, -_HOUR_S) >= _HOUR_S:
        _TRIED[db] = clock
        send_due(broker)


def send_due(broker: BrokerContext) -> None:
    """The email the cycle's total calls for, if any, sent. Never raises: SMD is told."""
    try:
        now = seat.read(broker)
        if now is None:
            return
        in_force, held = now.totals.in_force, store.events(now.db, now.window)
        what = rules.email_due(now.totals, now.settings, [(e["what"], e["usd"]) for e in held])
        if not what:
            return
        asked = rules.asked_usd(now.totals, now.settings) if what == rules.CAP_EMAIL else None
        if asked is None:
            subject, text = words.warning_email(now.totals, now.window)
        else:
            subject, text = words.cap_email(now.totals, now.window, asked, seat.names(broker.customer_path).values())
        to = seat.administrators(broker.customer_path)
        if not store.record(now.db, now.window, what, in_force, at=now.at, asked_usd=asked):
            return
    except Exception as exc:  # noqa: BLE001 - never stops a report or the seat's clock
        seat.unread(broker, exc)
        return
    thread, came = None, "did not go, and is tried again every hour"
    try:
        thread = send(broker, to, list(now.settings.copy_to), subject, text)
    except Exception as exc:  # noqa: BLE001 - a send that broke is settled and paged, and never stops a report
        if not (isinstance(exc, MsGraphRefused) or 400 <= (getattr(exc, "status", None) or 0) < 500):
            thread, came = "", "may have gone, and is never sent again"
        about = f"{now.window.start[:10]} {in_force:.0f} {what} {'refused' if thread is None else 'unknown'}"
        seat.page_once(broker, seat.EMAIL_FAILED, about, f"{type(exc).__name__}: the drafting cost email {came}")
    store.settle_email(now.db, now.window, what, in_force, thread)


def send(broker: BrokerContext, to: list[str], cc: list[str], subject: str, text: str) -> str:
    """A new email about drafting cost, to the firm's administrators alone (the fence's kind of work); the thread it is
    in."""
    if broker.msgraph is None:
        raise MsGraphRefused("no mailbox on this seat")
    text = words.signed(text)
    payload = {"to": to, "cc": cc, "subject": subject, "body_text": text, "html": plain_html(text)}
    sent = dispatch_transmit(
        broker,
        "msgraph_send",
        {"payload": payload, "session_id": ""},
        send=broker.msgraph.send,
        reply=broker.msgraph.reply,
        refused=MsGraphRefused,
        transport=MsGraphTransportError,
        attempted_for_send=collect_recipients,
        identity_key="mailbox",
        channel="msgraph",
        internal_lane=LANE_DRAFTING_COST,
    )
    return str(sent.get("conversation_id") or "")
