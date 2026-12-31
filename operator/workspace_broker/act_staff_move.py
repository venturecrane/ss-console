"""The act a yes performs when a colleague's cases are to move: the list itself, frozen (2026-12-28).

The other call acts (``act_event_set``, ``act_records_order``) take their payload from the call the seat withheld. This
one the broker proposes itself, from the list a first run made (``litigation_asks``), because a run ends in no
person's turn. The payload is that list, by id, and never a task's id: nothing that changes on a task's row afterwards
can change what the yes approves. The agent never proposes it: ``act_propose`` refuses the tool.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from .act_event_set import _shown
from .establishment_validation import EstablishmentValidationError
from .litigation_reassign import validate

MOVE_TOOL = "staff_reassign_move"
CALL_PAYLOAD_ACTS: dict[str, str] = {MOVE_TOOL: "commitment"}
_KEYS = {"reassign", "from", "to", "list"}


def digest(reassign: dict[str, Any]) -> str:
    """The one argument the confirmed call carries: it names the list and nothing else can stand in for it."""
    return hashlib.sha256(json.dumps(reassign, sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:32]


def payload_of(spec: dict[str, Any], plan: dict[str, Any]) -> dict[str, Any]:
    """The act's payload from a first run's spec and the list it made."""
    approved = {
        "from_ids": plan["from_ids"],
        "to_id": plan["to_id"],
        "cases": [c["id"] for c in plan["cases"]],
        "events": plan["events"]["ids"],
        "seen": plan["seen"],
    }
    reassign = validate({**spec, "approved": approved})
    return {"reassign": reassign, "from": plan["from"], "to": plan["to"], "list": digest(reassign)}


def require_move(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict) or set(value) != _KEYS:
        raise EstablishmentValidationError(f"the move carries exactly {sorted(_KEYS)}")
    try:
        reassign = validate(value["reassign"])
    except ValueError as exc:
        raise EstablishmentValidationError(str(exc)) from exc
    if reassign["approved"] is None or value["list"] != digest(reassign):
        raise EstablishmentValidationError("the move does not carry the list it was proposed with")
    return dict(value)


def shown(name: Any) -> str:
    return _shown(str(name or ""), 120)


def names(people: list[str]) -> str:
    kept = [shown(n) for n in people]
    return kept[0] if len(kept) == 1 else f"{', '.join(kept[:-1])} and {kept[-1]}" if kept else "them"


def many(n: int, noun: str) -> str:
    return f"{n} {noun}" + ("" if n == 1 else "s")


def move_readback(payload: dict[str, Any]) -> str:
    """The act's one line, beneath the list it is about."""
    ok = payload["reassign"]["approved"]
    what = [f"the {many(len(ok['cases']), 'case')} listed above"] if ok["cases"] else []
    what += [f"the {many(len(ok['events']), 'calendar event')} counted above"] if ok["events"] else []
    return f"Move {' and '.join(what)} from {names(payload['from'])} to {shown(payload['to'])}. Should I go ahead?"


def counts(payload: dict[str, Any], _outcome: dict[str, Any] | None = None) -> dict[str, Any]:
    ok = payload["reassign"]["approved"]
    return {"case_count": len(ok["cases"]), "event_count": len(ok["events"]), "list": payload["list"]}


__all__ = [
    "CALL_PAYLOAD_ACTS",
    "MOVE_TOOL",
    "counts",
    "digest",
    "many",
    "move_readback",
    "names",
    "payload_of",
    "require_move",
    "shown",
]
