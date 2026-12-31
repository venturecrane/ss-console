"""Every act whose payload rides on the withheld CALL, in one table.

Three acts have that shape: the calendar deletion (``act_event_set``,
DESTRUCTIVE), the vendor's records order (``act_records_order``, COMMITMENT) and
the move of a colleague's cases (``act_staff_move``, COMMITMENT), which the
broker proposes itself. ``establishment_acts`` commits them the same way,
through the same row, tag, TTL and ledger types; what differs per act is only
how its payload is validated, how its line is rendered, which exposure class a
seat must author at ``confirm``, and which bounded counts the ledger keeps.
This table holds exactly those things, so another act is one entry here
rather than another ``if tool ==`` in the lifecycle.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from . import act_event_set, act_records_order, act_staff_move
from .establishment_validation import EstablishmentValidationError, _hash_text


@dataclass(frozen=True)
class CallPayloadAct:
    exposure_class: str
    require: Callable[[Any], dict[str, Any]]
    readback: Callable[[dict[str, Any]], str]
    proposed_metadata: Callable[[dict[str, Any]], dict[str, Any]]
    committed_metadata: Callable[[dict[str, Any], dict[str, Any]], dict[str, Any]]
    #: Proposed by the broker alone, never by the seat.
    by_broker: bool = False
    #: Whether the broker itself holds the act's effect (given the store's db path and the act's id). None: the seat's
    #: word that its tool succeeded is all there is.
    performed: Callable[[str, str], bool] | None = None


def _event_count(payload: dict[str, Any]) -> dict[str, Any]:
    return {"event_count": len(payload.get("events") or [])}


def _move_queued(db_path: str, act_id: str) -> bool:
    """A task was queued on this act's yes: a refused move (one already underway, say) leaves the act open."""
    from .litigation_asks import answered

    return answered(db_path, act_id)


ACTS: dict[str, CallPayloadAct] = {
    act_event_set.DELETE_EVENTS_TOOL: CallPayloadAct(
        exposure_class=act_event_set.CALL_PAYLOAD_ACTS[act_event_set.DELETE_EVENTS_TOOL],
        require=act_event_set.require_event_set,
        readback=act_event_set.event_set_readback,
        proposed_metadata=_event_count,
        committed_metadata=lambda payload, outcome: {
            **_event_count(payload),
            "outcome_counts": act_event_set.outcome_counts(outcome),
        },
    ),
    act_records_order.PLACE_ORDER_TOOL: CallPayloadAct(
        exposure_class=act_records_order.CALL_PAYLOAD_ACTS[act_records_order.PLACE_ORDER_TOOL],
        require=act_records_order.require_order,
        readback=act_records_order.order_readback,
        proposed_metadata=act_records_order.proposed_metadata,
        committed_metadata=act_records_order.committed_metadata,
    ),
    act_staff_move.MOVE_TOOL: CallPayloadAct(
        exposure_class=act_staff_move.CALL_PAYLOAD_ACTS[act_staff_move.MOVE_TOOL],
        require=act_staff_move.require_move,
        readback=act_staff_move.move_readback,
        proposed_metadata=act_staff_move.counts,
        committed_metadata=act_staff_move.counts,
        by_broker=True,
        performed=_move_queued,
    ),
}

#: Tool -> the exposure class it is withheld under (the union of the modules).
CALL_PAYLOAD_ACTS: dict[str, str] = {tool: act.exposure_class for tool, act in ACTS.items()}


def require_exposure(data: dict[str, Any], tool: str) -> None:
    """Refuse unless SOME persona authors ``<class>: confirm`` for this act."""
    klass = ACTS[tool].exposure_class
    for persona in data.get("personas") or []:
        exposure = ((persona or {}).get("entitlements") or {}).get("exposure") if isinstance(persona, dict) else None
        if isinstance(exposure, dict) and exposure.get(klass) == "confirm":
            return
    raise EstablishmentValidationError(
        f"this seat authors no persona with exposure.{klass} set to 'confirm', so {tool} "
        "cannot be proposed to anybody. Authoring it is a config change the firm agrees to, "
        "not something this turn can do"
    )


def payload_digest(payload: dict[str, Any]) -> str:
    return _hash_text(json.dumps(payload, sort_keys=True, separators=(",", ":")))


__all__ = ["ACTS", "CALL_PAYLOAD_ACTS", "CallPayloadAct", "payload_digest", "require_exposure"]
