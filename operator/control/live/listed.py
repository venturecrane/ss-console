"""What the mailbox poller does with a new email (``shared/request_control.py`` asks): ``forward`` (the Operator gets
it now, as on every seat), ``hold`` (it waits for the control's word, asked again next cycle) or ``taken`` (the
control answers for it, and no turn runs).

The poller runs as the agent. It reads the switch and speaks to the broker; it sees none of the record.
"""

from __future__ import annotations

import logging
from typing import Any

from control.live import switch
from control.live.mail import Broker, broker, socket
from control.ports import PortFailed

FORWARD, HOLD, TAKEN = "forward", "hold", "taken"
#: The poller waits on this answer with the rest of the mail behind it.
CALL_S = 10.0
_NOT_TAKEN = ("broker_ValueError", "broker_PermissionError")

logger = logging.getLogger("request_control")


def listed(dto: dict[str, Any], ask: Broker | None = None) -> str:
    said = switch.read().value
    if said == switch.OFF:
        return FORWARD
    refs = dto.get("provider_refs") or {}
    email = {
        "graph_id": str(dto.get("message_id") or ""),
        "internet_message_id": str(refs.get("internet_message_id") or ""),
        "conversation_id": str(dto.get("thread_ref") or refs.get("conversation_id") or ""),
    }
    try:
        ask = ask or broker(socket(), CALL_S)
        got = ask("listed", **email, control="live" if said == switch.ON else "shadow")["said"]
    except PortFailed as exc:
        logger.warning("control: an email could not be listed (%s)", exc.code)
        # Under ``on`` it may have been listed all the same, and a turn beside the control's answer is two answers.
        # Not when the broker would not take it at all.
        return HOLD if said == switch.ON and exc.code not in _NOT_TAKEN else FORWARD
    if said != switch.ON or got == "forward":
        return FORWARD
    return HOLD if got == "hold" else TAKEN


__all__ = ["CALL_S", "FORWARD", "HOLD", "TAKEN", "listed"]
