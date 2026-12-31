"""The two verbs that move a colleague's cases: what a person asked for, and the yes to the list (2026-12-28).

``staff_reassign_submit`` takes the values the agent read in an email, with the person's words
(``litigation_reassign.read`` checks each is there), and queues a first run, which writes nothing and makes the list.
``staff_reassign_go`` is the confirmed act's tool: it queues the second run from the list the open act holds, never from
anything passed here. Both need the sender to be a Named Administrator, and the seat to have the work switched on and to
hold such an act for a yes. ``list`` on a submit names the list the email answers ("yes, but leave 2291 with her"): the
values are the whole request as it now stands, with words from this email or the ones before it, and that list stays
open until the new one is sent.
"""

from __future__ import annotations

from typing import Any

from . import act_call_payloads, act_staff_move, litigation_asks
from .asked_words import NotTheirWords
from .broker_context import BrokerContext
from .delivered_wording import obj
from .establishment_validation import EstablishmentValidationError
from .litigation_envelope import validate_envelope
from .litigation_ledger import SubmitRefused
from .litigation_reassign import REASSIGN_KEY, REASSIGN_ON, Unasked, read
from .litigation_report import EnvelopeError
from .litigation_verbs import LitigationVerbs, _Refused, _refusal

VERBS = ("staff_reassign_submit", "staff_reassign_go")
_MAIL_KEYS = {"requester", "message_ref", "request_text"}


def _gates(verbs: LitigationVerbs, broker: BrokerContext, requester: str, uid: int | None) -> dict[str, Any]:
    """The skill's settings, once this sender may ask for a move on this seat."""
    settings, admins = verbs._seat_gates("request", uid)
    if requester not in admins:
        raise _Refused(
            "cases are only moved for one of the firm's Named Administrators, and the sender is not one of them; "
            "nothing was queued"
        )
    if str(settings.get(REASSIGN_KEY) or "").strip() != REASSIGN_ON:
        raise _Refused("moving cases between staff is not switched on for this seat; nothing was queued")
    act_call_payloads.require_exposure(litigation_asks.seat_doc(broker), act_staff_move.MOVE_TOOL)
    return settings


def _queue(
    verbs: LitigationVerbs, mail: dict[str, Any], settings: dict[str, Any], spec: dict[str, Any], **row: Any
) -> dict[str, Any]:
    library, file_to, folder = verbs._filing_target(settings, "reassign")
    _firm, cents = verbs._budget(spends=False)
    valid = validate_envelope(
        {
            "trigger": "request",
            **mail,
            "scope": {"all": True},  # one move runs at a time on the seat
            "file_to_matter_id": file_to,
            "file_to_matter_number": library,
            "folder_name": folder,
            "report": "reassign",
            "reassign": spec,
        }
    )
    task_id = verbs._db.submit(valid, **row)
    verbs._audit_submitted(task_id, valid, cents)
    return {"ok": True, "accepted": True, "task_id": task_id, "state": "queued", "report": "reassign"}


def _submit(broker: BrokerContext, verbs: LitigationVerbs, request: dict[str, Any], uid: int | None) -> dict[str, Any]:
    if set(request) - {"action"} != _MAIL_KEYS | {"asked"}:
        raise EnvelopeError(f"staff_reassign_submit carries exactly {sorted(_MAIL_KEYS | {'asked'})}")
    mail = _mail(request)
    settings = _gates(verbs, broker, mail["requester"], uid)
    asked, kept = request["asked"], {"words": mail["request_text"]}
    if isinstance(asked, dict) and asked.get("list"):
        before = next(iter(verbs._db.reassignments("of_ask", str(asked["list"]).strip().lower())), None)
        if before is None:
            raise _Refused("that is not the id of a list this seat sent; nothing was queued")
        kept = {
            "words": f"{kept['words']}\n|\n{obj(before, 'asked_json').get('words', '')}",
            "changes": before["ask_id"],
        }
    spec = read(asked, kept["words"])
    return {**_queue(verbs, mail, settings, spec, kept=kept), "reassign": spec}


def _go(broker: BrokerContext, verbs: LitigationVerbs, request: dict[str, Any], uid: int | None) -> dict[str, Any]:
    if set(request) - {"action"} != _MAIL_KEYS | {"list"}:
        raise EnvelopeError(f"staff_reassign_go carries exactly {sorted(_MAIL_KEYS | {'list'})}")
    mail = _mail(request)
    settings = _gates(verbs, broker, mail["requester"], uid)
    row, act = litigation_asks.of_list(broker, str(request["list"])) or (None, None)
    task = litigation_asks.answers(broker, row) if row else None
    if task is not None:  # the same yes, said again: one act never queues two moves
        if task["state"] in ("held", "failed"):
            raise _Refused(
                "that list was already approved, and its move stopped before it finished; SMD has it, and nothing new "
                "was queued"
            )
        return {"ok": True, "accepted": True, "task_id": task["id"], "state": task["state"], "report": "reassign"}
    if row is None or act is None or row["state"] != "held" or not litigation_asks.under_way(act):
        raise _Refused("that list is no longer open, so nothing was moved; ask again and a new list is made")
    out = _queue(verbs, mail, settings, act["payload"]["reassign"], answers_ask=row["ask_id"])
    litigation_asks.end(broker, row, "approved")
    return out


def _mail(request: dict[str, Any]) -> dict[str, Any]:
    mail = {k: request[k] for k in sorted(_MAIL_KEYS)}
    if not all(isinstance(v, str) and v.strip() for v in mail.values()):
        raise EnvelopeError("a move is asked for in an email: its sender, its id and its own words")
    return {**mail, "requester": mail["requester"].strip().lower()}


def dispatch(broker: BrokerContext, action: str, request: dict[str, Any], _pid: int, uid: int | None) -> dict[str, Any]:
    verbs = broker.litigation
    if verbs is None or verbs.ledger is None or broker.establishment is None:
        raise ValueError("moving cases between staff is not configured on this broker")
    handler = _submit if action == "staff_reassign_submit" else _go
    with broker._establish_lock:
        broker.establishment.sweep()
        litigation_asks.settle(broker)
        try:
            return handler(broker, verbs, request, uid)
        except SubmitRefused as exc:
            return _refusal(f"{exc}; nothing new was queued", **({"task_id": exc.task_id} if exc.task_id else {}))
        except (EnvelopeError, _Refused, Unasked, NotTheirWords, EstablishmentValidationError) as exc:
            return _refusal(str(exc))


__all__ = ["VERBS", "dispatch"]
