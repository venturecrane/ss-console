"""An act an administrator agreed to, around the one call that does it.

The broker gives an act out once (:func:`start`), right before its call, and is told how the
call ended (:func:`finished`). A call refused on the way leaves the act for SMD and the next
one free to be tried (:func:`refused`).
"""

from __future__ import annotations

import logging
from typing import Any

from shared import act_broker, hook_worker, smd_owed
from shared.casework_acts import CASEWORK_ACTS
from shared.pending_acts import PENDING_ACTS, ConfirmedAct, tool_call_failed
from shared.result_unwrap import read_tool_result

logger = logging.getLogger(__name__)

_TELL_SMD = hook_worker.HookWorker("smd-act-outcome")


def start(session_id: str, act: ConfirmedAct) -> dict | None:
    """Take an agreed act at the broker right before its tool runs, or block the call and set the act aside. Another
    yes, a no or the clock may have come first; the broker takes an act once, and says how it stands. The call
    already carries the stored payload, which the broker compares with its own."""
    try:
        answer = act_broker.claim(
            proposal_id=act.proposal_id,
            tool=act.tool,
            payload=act.payload,
            confirmed_by=act.confirmed_by,
            confirmed_message_id=act.confirmed_message_id,
        )
    except Exception:  # noqa: BLE001 - not known to be ours to run, so it does not run
        logger.warning("trust: act %s could not be taken", act.proposal_id, exc_info=True)
        answer = {}
    if answer.get("ok") is True and answer.get("run_id"):
        PENDING_ACTS.take_in_flight(session_id, act.tool, str(answer["run_id"]))
        return None
    PENDING_ACTS.set_aside(session_id, act.proposal_id, ended=bool(answer.get("state")))
    why = act_broker.refusal(answer) or (
        f"act {act.proposal_id} could not be started, so this call did not run; SMD is told"
    )
    logger.info("trust: act %s not started: %s", act.proposal_id, why)
    return {"action": "block", "message": f"Refused: {why}"}


def refused(session_id: str, queued: Any, act: ConfirmedAct | None, verdict: dict | None) -> None:
    """A blocked call (``verdict``) that was to do a ``queued`` task write or an agreed ``act``."""
    if verdict is None:
        return
    if queued is not None:
        CASEWORK_ACTS.blocked(session_id, str(verdict.get("message") or "refused"))
    if act is not None:
        PENDING_ACTS.set_aside(session_id, act.proposal_id)


def _reference(answer: dict[str, Any]) -> str:
    """The vendor's id for what an act created, or ``""``: a row that says so is
    better than failing an act that already happened."""
    for key in ("id", "matter_id", "matterId", "ref"):
        value = answer.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _result(status: Any, error_type: Any, answer: dict[str, Any], error: Any) -> str:
    """How an act's call ended. ``not_done`` opens the act again, so it takes a call that never
    reached its tool or a tool that says it did nothing; a failure may have come after the vendor acted."""
    nothing = answer.get("status") in ("not_connected", "refused") or answer.get("accepted") is False
    if status == "blocked" or nothing:
        return "not_done"
    failed = tool_call_failed(status, error_type) or error
    short = answer.get("status") in ("readback_mismatch", "link_not_visible")
    return "unknown" if failed or short else "done"


def _record(act: ConfirmedAct, result: str, ref: str) -> dict[str, Any]:
    """The broker's answer to how the run ended; ``{}`` when it could not be told."""
    try:
        return act_broker.commit(proposal_id=act.proposal_id, run_id=act.run_id, result=result, ref=ref)
    except Exception:  # noqa: BLE001 - the act stays taken there, and its row without an outcome reaches SMD
        logger.warning("trust: how act %s ended was not recorded", act.proposal_id, exc_info=True)
        return {}


def finished(tool_name: str, session_id: str, kwargs: dict[str, Any]) -> None:
    """Tell the broker how the act this call was taken for ended, if it was one.

    Exception-safe: an outcome that cannot be recorded leaves the act taken, so
    nothing runs it again, and the broker's own record of the run reaches SMD.
    """
    try:
        if not tool_name or not act_broker.is_act_tool(tool_name):
            return
        answer, error = read_tool_result(kwargs.get("result"))
        result = _result(kwargs.get("status"), kwargs.get("error_type"), answer, error)
        act = PENDING_ACTS.running(session_id, tool_name)
        if act is None:
            return
        recorded = _record(act, result, _reference(answer))
        # The broker may hold the act's effect itself, and then what it recorded is how the act ended.
        result = str(recorded.get("result") or result)
        PENDING_ACTS.finish(session_id, tool_name, not_done=result == "not_done")
        if result == "unknown":
            _TELL_SMD.submit(
                smd_owed.record,
                smd_owed.KIND_NOT_FULFILLED,
                act.confirmed_message_id,
                f"started, and not known whether it was done: act {act.proposal_id}",
                code=smd_owed.ACT_OUTCOME_UNKNOWN,
            )
        log = logger.info if recorded.get("ok") and result == "done" else logger.warning
        log("hermes-smd-trust: act %s ended %s (%s)", act.proposal_id, result, recorded)
    except Exception:  # noqa: BLE001 - the act is over: a Record that cannot be written must not change its answer
        logger.warning("hermes-smd-trust: act outcome not recorded", exc_info=True)


_NO_EVENTS = (
    "Refused: mcp_smokeball_delete_events needs the events list that "
    "mcp_smokeball_prepare_event_deletion returned. Call that first for the "
    "matters, then call this with its events unchanged. Nothing was deleted."
)

#: Per call-payload act: what to say when the call arrives without its payload.
_NO_PAYLOAD: dict[str, str] = {
    "mcp_smokeball_delete_events": _NO_EVENTS,
    "mcp_smokeball_place_records_order": (
        "Refused: mcp_smokeball_place_records_order needs the order that "
        "mcp_smokeball_prepare_records_order returned with status ready. Call "
        "that first, then call this with its order unchanged. Nothing was ordered."
    ),
    "staff_reassign_move": (
        "Refused: no administrator has said yes to a list on this turn, so nothing was moved. "
        "Call staff_reassign with what the email asks for; it makes the list and asks."
    ),
}


def no_payload(tool_name: str) -> str:
    """What to say when an act's call arrives without its payload."""
    return _NO_PAYLOAD.get(tool_name, _NO_EVENTS)
