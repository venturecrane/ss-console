"""The two emails to the firm's administrators, sent by code: drafting is near its amount, and has reached it.

Which one is due is ``drafting_usage.email_due``'s. Each is claimed in the ledger right before Graph is asked to send
it, so two reports in one minute send one. A send Graph refused is given back and tried again; one whose outcome is
not known is never sent again, and SMD is paged."""

from __future__ import annotations

import copy
import logging
from typing import Any

from . import drafting_usage as rules
from . import drafting_usage_events as events
from . import drafting_usage_seat as seat
from . import drafting_usage_store as store
from . import drafting_usage_words as words
from .broker_context import BrokerContext
from .cycle_window import Window
from .html_canon import plain_html
from .msgraph_ops import MsGraphOps, MsGraphRefused, MsGraphTransportError, collect_recipients
from .participant_fence import LANE_DRAFTING_COST
from .transmit_verbs import dispatch_transmit

logger = logging.getLogger(__name__)


class AlreadyTaken(MsGraphRefused):
    """Another report is sending this email, or has."""


def send_due(broker: BrokerContext, now: seat.Seat) -> str:
    """The email the cycle's total calls for, sent; which one, "" for none. Never raises."""
    try:
        what = rules.email_due(now.totals, now.settings, events.emails_sent(now.db, now.window))
        if what:
            _send(broker, now, what)
        return what
    except AlreadyTaken:
        return ""
    except Exception as exc:
        logger.exception("drafting usage: an email did not go")
        about = f"{now.window.start[:10]} {now.totals.in_force:.0f} not sent"
        detail = f"{type(exc).__name__}: the drafting cost email to the firm did not go; it is tried again every hour"
        seat.page_once(broker, seat.EMAIL_FAILED, about, detail)
        return ""


def _send(broker: BrokerContext, now: seat.Seat, what: str) -> None:
    if broker.msgraph is None:
        raise ValueError("no mailbox on this seat")
    asked = rules.asked_usd(now.totals, now.settings) if what == rules.CAP_EMAIL else None
    if asked is not None:
        subject, text = words.cap_email(now.totals, now.window, asked, seat.names(broker.customer_path).values())
    else:
        subject, text = words.warning_email(now.totals, now.window)
    text = words.signed(text)
    payload = {
        "to": seat.administrators(broker.customer_path),
        "cc": list(now.settings.copy_to),
        "subject": subject,
        "body_text": text,
        "html": plain_html(text),
    }
    email = (now.db, now.window, what, now.totals.in_force)
    claimed: list[str] = []
    ops = _claiming(broker.msgraph, email, asked, now.at, claimed)
    try:
        sent = dispatch_transmit(
            broker,
            "msgraph_send",
            {"payload": payload, "session_id": ""},
            send=ops.send,
            reply=ops.reply,
            refused=MsGraphRefused,
            transport=MsGraphTransportError,
            attempted_for_send=collect_recipients,
            identity_key="mailbox",
            channel="msgraph",
            internal_lane=LANE_DRAFTING_COST,
        )
    except Exception as exc:
        status = getattr(exc, "status", None)
        if not claimed:
            raise
        if isinstance(status, int) and 400 <= status < 500:  # Graph refused it, so nothing went
            events.release_email(*email)
            raise
        _unknown(broker, now, what, f"{type(exc).__name__} at the send: it may have gone and is never sent again")
        return
    if thread := str(sent.get("conversation_id") or ""):
        events.settle_email(*email, thread)
    else:
        _unknown(
            broker, now, what, "it went, and its thread is not known: a plain yes in reply cannot be matched to it"
        )


def _claiming(
    ops: MsGraphOps, email: tuple[str, Window, str, float], asked: float | None, at: str, claimed: list[str]
) -> MsGraphOps:
    """A copy of ``ops`` whose first sending POST takes the email's one place in the ledger, and nothing before it."""
    original = ops._request

    def request(path: str, method: str, body: Any, **kw: Any) -> dict[str, Any]:
        if method == "POST" and kw.get("role") != "read" and not claimed:
            if not store.claim_email(*email, asked, at=at):
                raise AlreadyTaken("that email was already sent")
            claimed.append(at)
        return original(path, method, body, **kw)

    bound = copy.copy(ops)
    bound._request = request  # type: ignore[method-assign]
    return bound


def _unknown(broker: BrokerContext, now: seat.Seat, what: str, why: str) -> None:
    about = f"{now.window.start[:10]} {now.totals.in_force:.0f} {what}"
    seat.page_once(broker, seat.EMAIL_FAILED, about, f"the drafting cost email to the firm: {why}")
