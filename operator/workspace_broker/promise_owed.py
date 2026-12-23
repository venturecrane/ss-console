"""A reply that promises a follow-up is sent only with its owed row written (2026-12-23).

THE GAP. The Operator's reply "Let me look into that. I'll reply in this thread." (or any reply that says it
could not do what was asked, ``shared.reply_could_not``) is true only if somebody is certain to follow up. Until
this module the owed row was written by the seat AFTER the send, from its ``REPLY_SENT`` row
(``shared.smd_owed.owe_reply``), and only logged when it failed. On 2026-12-23 two such replies went out while the
seat's call to this broker timed out: the broker sent each one and wrote ``CONFIRM_SEND_DISPATCHED``, the seat
recorded ``REPLY_FAILED`` (outcome unknown) and never ``REPLY_SENT``, so no owed row was written, and the dispatch
row made the email read as answered, so the no-reply hand-over never offered it. Two promises, nobody behind them.

THE RULE. The broker, which every Operator reply to a person passes (``msgraph_reply``, ``agentmail_reply``), reads
the reply's own text with the same closed classifier the seat uses, just before the vendor call. A reply that
carries a could-not code has its owed row written first (``smd_owed.owe_not_fulfilled``: once per email, and on a
seat whose switch hands it over, as the email's hand-over row). When that row cannot be written, nothing is sent:
:class:`PromiseUnrecorded` is raised, which the transmit path records as ``CONFIRM_SEND_FAILED`` (refused), so no
dispatch row exists and the email stays unanswered for the no-reply hand-over (``shared/no_reply_handover.py``) or
SMD's NO REPLY card. A reply with no such code is sent exactly as before.

Ids and codes only: the text is read here and never written anywhere.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

# The overlay's stdlib classifier, copied into the broker image beside the roster's reader (Dockerfile); one copy,
# so the broker reads a reply exactly as the seat stamps it.
from shared import reply_could_not  # pyright: ignore[reportMissingImports]

from . import smd_owed
from .agentmail_ops import AgentMailRefused
from .broker_context import BrokerContext
from .msgraph_ops import MsGraphRefused

#: The reply verbs whose words the Operator's turn wrote. A job's bound reply and SMD's own sends are the
#: broker's words and go through their own verbs.
VERBS = frozenset({"msgraph_reply", "agentmail_reply"})


class PromiseUnrecorded(MsGraphRefused, AgentMailRefused):
    """The reply promises a follow-up and its owed row could not be written, so nothing was sent.

    The overlay reads the class name as the error code (``request_errors``) and tells the turn that nothing went
    out and to end it; the email then has no reply and no dispatch row, which is what the no-reply hand-over reads.
    """


def code_of(payload: dict[str, Any]) -> str:
    """The could-not code of the reply text in ``payload``, or ``""``. The plain body is read where there is one
    (``comment`` on Graph, ``text`` on AgentMail), else the html, as the seat read the text it handed over."""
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
        if code:
            owe(broker, request, payload, code)
        return reply(payload)

    return send


def owe(broker: BrokerContext, request: dict[str, Any], payload: dict[str, Any], code: str) -> None:
    """Write the owed row for the email ``payload`` answers, or raise :class:`PromiseUnrecorded`."""
    ref = str(payload.get("message_id") or "").strip()
    matter_ref = request.get("matter_ref")
    matter = smd_owed.inferred_matter({"id": matter_ref, "number": ""}) if isinstance(matter_ref, str) else {}
    ledger = broker.ledger
    append = ledger.append if ledger is not None else None
    if not ref or not smd_owed.owe_not_fulfilled(broker.audit_db_path, append, ref, code, **matter):
        raise PromiseUnrecorded(
            "promise_unrecorded: this reply says the Operator will follow up, and that follow-up could not be "
            "recorded, so nothing was sent."
        )


__all__ = ["VERBS", "PromiseUnrecorded", "code_of", "guarded", "owe"]
