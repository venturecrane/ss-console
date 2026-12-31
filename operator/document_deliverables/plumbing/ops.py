"""Each call in the contract as a plain function (``handed_*`` for ``handover_*``), its arguments as ``OPS`` names them,
its answer the seat's own dict. An ``ok`` with a key missing, or of another type, is no answer: it comes back as
``no_payload`` (``malformed`` names the keys), which the contract reads as "cut off"."""

from __future__ import annotations

from functools import partial
from typing import Any

from bin.lib import seat_names
from document_deliverables.plumbing import OPS, Seat

Answer = dict[str, Any]


def _ask(seat: Seat, op: str, **args: Any) -> Answer:
    got = seat.call(op, **args)
    if not isinstance(got, dict) or not isinstance(got.get("ok"), bool):
        return {"ok": False, "error": "no_payload", "malformed": ["ok"]}
    if not got["ok"]:
        said = isinstance(got.get("error"), str) and got["error"]
        return got if said else {**got, "error": "no_payload", "malformed": ["error"]}
    shape = {"claimed_at": str} if args.get("reclaim") else OPS[op].holds
    wrong = [k for k, kind in shape.items() if type(got.get(k)) is not kind]
    return {"ok": False, "error": "no_payload", "malformed": wrong} if wrong else got


def handed_row(seat: Seat, *, owed_id: str) -> Answer:
    if not (got := seat_names.known_answer(_ask(seat, "handover_row", owed_id=owed_id)))["ok"]:
        return got
    row, env = got["row"], got["row"].get("envelope") or {}
    if env.get("tasks") and "tasks" in row:  # it takes their ids at the stage too, as a seat not updated yet does not
        return got | {"supports": [*(got.get("supports") or []), "tasks"]}
    whole = {"id": "", "work_kind": env.get("work_kind") or "", "matter_id": row.get("matter_id"), "envelope": {}}
    row["tasks"] = env.get("tasks") or [whole]  # it keeps the request as one piece of work, and nothing names a task
    return got


def __getattr__(name: str) -> partial[Answer]:  # every other call is OPS's own, by its name there
    op = name.replace("handed_", "handover_", 1)  # what the seat hears (code-names.md, slice F2)
    if op not in OPS:
        raise AttributeError(name)
    return partial(_ask, op=op)
