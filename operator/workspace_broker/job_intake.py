"""A firm person's job request goes straight to the firm's workspace (the Captain, 2026-12-15).

When a firm email asks for a job (a draft, a demand, records, a chronology), the Operator does not start its
own job. The model turn picks the lane as it does today and calls that lane's submit; here, before the lane's
handler runs, the broker opens the email's hand-over row for the firm's workspace instead (kind
:data:`handover.KIND_JOB_REQUEST`, reason :data:`handover.REQUEST`), and no lane job is queued. The workspace
takes the row from there: the work runner claims it and a code-started workspace session does the work
(ops-machine/bin/ops-supervise).

ONE SWITCH, per seat: ``request`` in ``handover_reasons`` in the seat's root-owned lane-proofs.yaml
(:func:`handover.switched_on`, the switch every hand-over reason has). Off, absent or unreadable: today's
path exactly.

Only a submit from the GATEWAY (the model turn of the email that asked) is passed on. Root's submits (SMD on
the seat, the firm's workspace) and the scheduled lanes (the negotiation check and the litigation list, which
are not listed in :data:`LANES`) are untouched. A plain question the Operator answers itself never calls a
submit, so it never reaches here.

The answer the lane's tool reads: ``accepted`` false, ``code`` :data:`CODE`, ``handed_to_workspace`` true,
``smd_told`` false. Each lane's tool says nothing to the firm about the request on that answer (``say:
"none"``): the first thing the firm receives is the result (silence reads as working). When the row cannot be
opened (the switch off, SMD already owes the email by hand, the write failed), the lane's own handler runs as
today, so a request is never dropped. Ids and codes only (Law 15).
"""

from __future__ import annotations

import functools
import logging
from typing import Any, Callable

from . import handover, job_lanes, smd_owed
from .broker_context import BrokerContext

logger = logging.getLogger(__name__)

#: The lanes whose submit a firm email makes, by their submit verb: each lane that writes a request card and
#: is never a scheduled run's (operator/contracts/job-lanes.yaml, ``request_card`` and ``scheduled``).
LANES: dict[str, str] = {
    f"{lane}_job_submit": lane
    for lane in job_lanes.REQUEST_CARD_LANES
    if job_lanes.LANE_JOB_KIND[lane] not in job_lanes.SCHEDULED_JOB_KINDS
}
CODE = "handed_to_workspace"

Handler = Callable[[BrokerContext, str, dict[str, Any], int, "int | None"], dict[str, Any]]


def hand(broker: BrokerContext, action: str, request: dict[str, Any]) -> dict[str, Any] | None:
    """The answer for a submit passed to the workspace, or None for today's path."""
    lane = LANES.get(action)
    envelope = request.get("envelope")
    if lane is None or not isinstance(envelope, dict) or handover.REQUEST not in handover.switched_on():
        return None
    ref = str(envelope.get("request_ref") or "")
    if not smd_owed._MESSAGE_ID.match(ref):
        return None
    matter = envelope.get("matter")
    number = str(matter.get("number") or "") if isinstance(matter, dict) else str(envelope.get("matter_id") or "")
    klass = str(envelope.get("document_class") or "")
    detail = f"a firm person's {lane} request, passed to the workspace at intake"
    # What the workspace reads back with the row (handover_return.row): the lane (its kind and cap there), the
    # matter the turn named when it carries an id, and the request's words should the mailbox not give them.
    kept: dict[str, Any] = {"lane": lane}
    if isinstance(matter, dict) and str(matter.get("id") or "").strip():
        kept["matter"] = {"id": str(matter["id"]), "number": number[:64]}
    if str(envelope.get("request_text") or "").strip():
        kept["request_text"] = str(envelope["request_text"])
    opened = smd_owed.record(
        broker.audit_db_path,
        None,
        handover.KIND_JOB_REQUEST,
        ref,
        detail,
        page=False,
        document_class=klass,
        matter_number=number[:64],
        envelope=kept,
    )
    if not opened:
        logger.info("job_intake: %s for %s not handed over; the lane takes it", lane, ref[-16:])
        return None
    logger.info("job_intake: %s for %s handed to the workspace", lane, ref[-16:])
    return {"ok": True, "accepted": False, "code": CODE, "handed_to_workspace": True, "smd_told": False}


def straight_to_workspace(handler: Handler) -> Handler:
    """``handler`` with a gateway's job submit passed to the workspace first (see the module)."""

    @functools.wraps(handler)
    def wrapped(
        broker: BrokerContext, action: str, request: dict[str, Any], peer_pid: int, peer_uid: int | None
    ) -> dict[str, Any]:
        if action in LANES and peer_pid == broker.gateway_pid:
            out = hand(broker, action, request)
            if out is not None:
                return out
        return handler(broker, action, request, peer_pid, peer_uid)

    return wrapped


__all__ = ["CODE", "LANES", "hand", "straight_to_workspace"]
