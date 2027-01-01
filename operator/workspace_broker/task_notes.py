"""``task_note_send``: the runner daemon has the broker send a task's reply in the
broker's own words, with no model and no gateway turn.

WHY. A lost DELIVER wake leaves no turn to send a delivered task's reply, so the
broker sends it itself (2026-11-06). The same verb answers what the daemon
needs for SMD's ``job_stopped`` page (``tasks/task_notes.py``): the task's state,
its stop class and its reason.

A STOPPED TASK IS TOLD NOTHING (Captain, 2026-11-06, ``stop_note``). For a task
that held, failed or waited on its kind's proof run this verb sends nothing to
anyone and answers ``not_owed`` with the class, before the binding is even
read; the binding refuses those states as well, so a gateway turn cannot send
one either. (#3816 had this verb send a fixed "we are checking it" note; that
note is gone.)

THE EXCEPTION (2026-12-28): a staff reassignment's question to the person who
asked, the list of what would move above all (``litigation_asks``). The act the
list's yes answers is opened here, just before the send, and ended if the send
does not happen.

WHAT IT DOES otherwise. Root only (the runner daemon). For a kind in
``reply_text.CODE_SENT_KINDS``: verify the task's binding exactly as the
gateway's bind does (``reply_binding.verify``: the requester's own email in
this seat's Inbox, the sender check, once per ``attempt:state``), render the
task's one text (``reply_text.fixed_texts``), and send it through the same bound
reply verb the gateway uses, so the send check, the claim, the participant
fence, the audit row and the Sent Items proof are the same ones. A reply
already sent for that key is ``already_sent``, and one attempted that may not
have gone is ``unknown`` (``bound_replies.asked_again``); nothing goes twice. It writes no
alert itself: the daemon owns the alert path and its de-duplication.
"""

from __future__ import annotations

import logging
from typing import Any

from . import bound_replies, litigation_asks, reply_binding, reply_text, stop_note
from .broker_context import BrokerContext
from .msgraph_ops import MsGraphRefused, MsGraphTransportError

logger = logging.getLogger(__name__)

VERBS: tuple[str, ...] = ("task_note_send",)
REASON_MAX = 300


def _row(broker: BrokerContext, kind: str, task_id: str) -> dict[str, Any] | None:
    if not broker.audit_db_path:
        return None
    try:
        return reply_binding.task_ledger(broker, kind).read(task_id)
    except Exception:  # an unreadable row answers "refused", never raises
        logger.exception("the %s %s row could not be read for its note", kind, task_id)
        return None


def send_verb(
    broker: BrokerContext, _action: str, request: dict[str, Any], pid: int, uid: int | None
) -> dict[str, Any]:
    kind = str(request.get("kind") or "")
    task_id = str(request.get("task_id") or "").strip()
    if kind not in reply_text.CODE_SENT_KINDS and kind != "litigation_task":
        raise ValueError(f"task_note_send sends only {sorted(reply_text.CODE_SENT_KINDS)} and litigation_task replies")
    binding = {"kind": kind, "task_id": task_id}
    row = _row(broker, kind, task_id)
    about = {
        "state": str((row or {}).get("state") or ""),
        "stop_class": stop_note.stop_class(kind, row) or "",
        "job_reason": str((row or {}).get("reason") or "")[:REASON_MAX],
        "key": reply_binding.reply_key(kind, task_id, row) if row else "",
    }

    def answer(outcome: str, why: str = "") -> dict[str, Any]:
        return {"ok": True, "outcome": outcome, **about, **({"why": why[:REASON_MAX]} if why else {})}

    if about["stop_class"]:
        return answer("not_owed", "a stopped task's requester is told nothing; SMD is paged")
    if kind == "litigation_task" and not litigation_asks.asks(kind, row):
        return answer("not_owed", "only a staff reassignment's question is sent here")
    try:
        v = reply_binding.verify(broker, binding)
    except reply_binding.BindingRefused as exc:
        if exc.code == "already_replied":
            return answer("already_sent")
        if exc.code == "reply_unknown":
            return answer("unknown", str(exc))
        if exc.code in ("job_failed", "job_held", "not_ended"):
            return answer("not_owed", str(exc))
        return answer("refused", str(exc))
    except (MsGraphRefused, MsGraphTransportError, ValueError) as exc:
        return answer("failed", f"the binding could not be checked: {type(exc).__name__}")
    if not litigation_asks.asks(kind, v.row):
        return answer(*_send(broker, v.key, binding, v.row, pid, uid))
    row, outcome = v.row, ("refused", "the list could not be written")
    with broker._establish_lock:  # the act beneath the list opens here, and nobody answers it before it is sent
        try:
            row = litigation_asks.ready(broker, row, v.graph_message_id)
            outcome = _send(broker, v.key, binding, row, pid, uid)
        finally:
            litigation_asks.sent(broker, row, outcome[0] in ("sent", "already_sent"))
    return answer(*outcome)


def _send(
    broker: BrokerContext, key: str, binding: dict[str, Any], row: dict[str, Any], pid: int, uid: int | None
) -> tuple[str, str]:
    """(outcome, why) of sending the row's one text on its verified binding, claimed under ``key``."""
    texts = reply_text.fixed_texts(broker, binding["kind"], row)
    if len(texts) != 1 or not texts[0].strip():
        return "refused", "the record gives no single wording for this reply"
    try:
        reply_binding.reply_verb(
            broker,
            "msgraph_reply_bound",
            {"binding": binding, "payload": {"comment": texts[0]}, "audit_extra": {"sent_by": "task_note"}},
            pid,
            uid,
        )
    except (MsGraphRefused, MsGraphTransportError, ValueError, OSError) as exc:
        # A claim on the reply says what is known of it, whatever this ask was refused with.
        claimed = bound_replies.outcome(str(broker.audit_db_path), key)
        if claimed is not None:
            return bound_replies.asked_again(claimed), ""
        if isinstance(exc, reply_binding.BindingRefused):
            return "refused", str(exc)
        return "failed", f"the send failed: {type(exc).__name__}"
    return "sent", ""


__all__ = ["VERBS", "send_verb"]
