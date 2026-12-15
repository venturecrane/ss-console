"""A firm person's job request goes straight to the firm's workspace (the Captain, 2026-12-15).

When a firm email asks for a job (a draft, a demand, records, a chronology), the Operator does not start its
own job. The model turn picks the lane as it does today and calls that lane's submit, and the lane's handler
runs EVERY check it runs today (the Named Administrator, the skill and class enabled, the allowance, the
duplicate and the job already underway, the revision routing). Only where it would write its job, its ledger
calls :func:`at_create`, which stops the write (rolled back, no queue file) and the broker opens the email's
hand-over row for the firm's workspace instead (kind :data:`handover.KIND_JOB_REQUEST`, reason
:data:`handover.REQUEST`). A refusal, an ``underway`` or a change kept waiting is the lane's own answer,
unchanged, and opens no row (bug review of PR #4664, 2026-12-15: the row had opened before those checks). The workspace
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
opened (the switch off, SMD already owes the email by hand, the write failed), the lane's own handler runs
again as today and writes its job, so a request is never dropped. Ids and codes only (Law 15).
"""

from __future__ import annotations

import contextvars
import functools
import logging
import re
import sqlite3
from dataclasses import dataclass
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

#: Set only while a gateway's job submit runs with ``request`` on (:func:`straight_to_workspace`).
_HANDING: contextvars.ContextVar[bool] = contextvars.ContextVar("job_intake_handing", default=False)


class Handed(Exception):
    """A lane's ledger reached its job's write with every check passed: the request goes to the workspace."""


def at_create(conn: sqlite3.Connection | None = None) -> None:
    """Called by each request lane's ledger at the one point it writes its job. Under a gateway's submit with
    ``request`` on, the write is rolled back and :class:`Handed` raised; anywhere else, nothing."""
    if not _HANDING.get():
        return
    if conn is not None:
        conn.rollback()
    raise Handed()


#: Where each lane's tool writes the request email's RFC id, who asked, and the matter, in the order read. The
#: tools write the same facts under two spellings: the records tool (hermes-smd-lanes/records.py) as
#: ``internet_message_id``, ``requester`` and ``matter_id`` (a number as written, or an id), every other lane's
#: as ``request_ref``, ``requested_by`` and ``matter`` ``{id, number}``. Read here, once, for every lane (the
#: 12-15 miss: a records request was read as having no email id, so it took the seat's own route).
REF_KEYS = ("request_ref", "internet_message_id")
SENDER_KEYS = ("requested_by", "requester")
_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.IGNORECASE)


@dataclass(frozen=True)
class Asked:
    """A lane envelope's request, whatever lane wrote it: the email's RFC id, who asked, the request's own
    words, the matter (its id and number, each "" when the envelope does not say) and the document class."""

    ref: str
    sender: str
    words: str
    matter_id: str
    matter_number: str
    document_class: str


def _first(envelope: dict[str, Any], keys: tuple[str, ...]) -> str:
    return next((str(envelope[k]).strip() for k in keys if str(envelope.get(k) or "").strip()), "")


def asked(envelope: dict[str, Any]) -> Asked:
    """The one reader of a lane's submit envelope (see :data:`REF_KEYS`)."""
    matter = envelope.get("matter")
    if isinstance(matter, dict):
        mid, number = str(matter.get("id") or "").strip(), " ".join(str(matter.get("number") or "").split())
    else:
        raw = " ".join(str(envelope.get("matter_id") or "").split())
        mid, number = (raw.lower(), "") if _UUID.match(raw) else ("", raw)
    return Asked(
        ref=_first(envelope, REF_KEYS),
        sender=_first(envelope, SENDER_KEYS),
        words=str(envelope.get("request_text") or ""),
        matter_id=mid,
        matter_number=number[:64],
        document_class=str(envelope.get("document_class") or ""),
    )


def _passes(broker: BrokerContext, action: str, request: dict[str, Any], peer_pid: int) -> bool:
    """Whether this submit is a gateway's job request that may be passed on (the switch on, a message id)."""
    envelope = request.get("envelope")
    if action not in LANES or peer_pid != broker.gateway_pid or not isinstance(envelope, dict):
        return False
    return bool(smd_owed._MESSAGE_ID.match(asked(envelope).ref)) and handover.REQUEST in handover.switched_on()


def hand(broker: BrokerContext, action: str, request: dict[str, Any]) -> dict[str, Any] | None:
    """The hand-over row opened for a submit whose lane passed every check: the answer, or None (not opened)."""
    lane = LANES.get(action)
    envelope = request.get("envelope")
    if lane is None or not isinstance(envelope, dict) or handover.REQUEST not in handover.switched_on():
        return None
    got = asked(envelope)
    ref = got.ref
    if not smd_owed._MESSAGE_ID.match(ref):
        return None
    detail = f"a firm person's {lane} request, passed to the workspace at intake"
    # What the workspace reads back with the row (handover_return.row): the lane (its kind and cap there), the
    # matter the turn named (its id and number, or only its number, as the records tool gives it), and
    # the request's words should the mailbox not give them.
    kept: dict[str, Any] = {"lane": lane}
    if got.matter_id or got.matter_number:
        kept["matter"] = {"id": got.matter_id, "number": got.matter_number}
    if got.words.strip():
        kept["request_text"] = got.words
    twin: list[str] = []
    opened = smd_owed.record(
        broker.audit_db_path,
        None,
        handover.KIND_JOB_REQUEST,
        ref,
        detail,
        page=False,
        document_class=got.document_class,
        matter_number=got.matter_number,
        envelope=kept,
        underway=twin,
        # Should a held request already have this lane, matter and class, this email is its follow-up: its
        # words go onto the held row, so its worker takes them in before its result can be staged.
        follow_up={"message_id": ref, "sender": got.sender, "text": got.words},
    )
    if twin:
        # A follow-up on a request the workspace already holds (no seat job for the lane to collide with): the
        # lane's own underway answer, and no second row (one filing, one reply). Its id, sender and words were
        # appended to the held row's follow-ups in the same transaction (``smd_owed.record``), whichever thread
        # it came in: the worker reads the thread only at its claim, and never another thread.
        logger.info("job_intake: %s for %s already held as %s", lane, ref[-16:], twin[0])
        return {"ok": True, "accepted": False, "code": "underway", "underway": True,
                "reason": f"{lane} on this matter is already underway"}  # fmt: skip
    if not opened:
        logger.info("job_intake: %s for %s not handed over; the lane takes it", lane, ref[-16:])
        return None
    logger.info("job_intake: %s for %s handed to the workspace", lane, ref[-16:])
    return {"ok": True, "accepted": False, "code": CODE, "handed_to_workspace": True, "smd_told": False}


def straight_to_workspace(handler: Handler) -> Handler:
    """``handler`` with a gateway's job submit passed to the workspace at its job's write (see the module)."""

    @functools.wraps(handler)
    def wrapped(
        broker: BrokerContext, action: str, request: dict[str, Any], peer_pid: int, peer_uid: int | None
    ) -> dict[str, Any]:
        if _passes(broker, action, request, peer_pid):
            token = _HANDING.set(True)
            try:
                return handler(broker, action, request, peer_pid, peer_uid)  # a refusal or underway: the lane's
            except Handed:
                pass
            finally:
                _HANDING.reset(token)
            out = hand(broker, action, request)
            if out is not None:
                return out
        # Not passed on, or the row could not be opened: today's path, so a request is never dropped.
        return handler(broker, action, request, peer_pid, peer_uid)

    return wrapped


__all__ = ["CODE", "LANES", "Asked", "Handed", "asked", "at_create", "hand", "straight_to_workspace"]
