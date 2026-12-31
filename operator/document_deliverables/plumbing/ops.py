"""Each call in the contract as a plain function: ``ops.<call>(seat, **args)``, the arguments exactly as ``OPS``
names them, the answer the seat's own dict.

The one thing added is a look at the answer's shape. An ``ok`` with a key missing, or of another type, is no answer:
it comes back as ``no_payload`` (``malformed`` names the keys), which the contract reads as "cut off".
"""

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


def handover_row(seat: Seat, *, owed_id: str) -> Answer:
    if not (got := seat_names.known_answer(_ask(seat, "handover_row", owed_id=owed_id)))["ok"]:
        return got
    row, env = got["row"], got["row"].get("envelope") or {}
    if env.get("tasks") and "tasks" in row:  # it takes their ids at the stage too, as a seat not updated yet does not
        return got | {"supports": [*(got.get("supports") or []), "tasks"]}
    whole = {"id": "", "lane": env.get("lane") or "", "matter_id": row.get("matter_id"), "envelope": {}}
    row["tasks"] = env.get("tasks") or [whole]  # it keeps the request as one piece of work, and nothing names a task
    return got


handover_answered, handover_stage = partial(_ask, op="handover_answered"), partial(_ask, op="handover_stage")
pull_files, make_folder = partial(_ask, op="pull_files"), partial(_ask, op="make_folder")
send_file, send_version = partial(_ask, op="send_file"), partial(_ask, op="send_version")
matter_listing, matter_folders = partial(_ask, op="matter_listing"), partial(_ask, op="matter_folders")
cases, responsible_attorney = partial(_ask, op="cases"), partial(_ask, op="responsible_attorney")
firm_files, working_notes = partial(_ask, op="firm_files"), partial(_ask, op="working_notes")
person_ways, handover_mail, read_sha = (partial(_ask, op=op) for op in ("person_ways", "handover_mail", "read_sha"))
page_readings, handover_prefer = partial(_ask, op="page_readings"), partial(_ask, op="handover_prefer")
handover_attach, handover_deliver = partial(_ask, op="handover_attach"), partial(_ask, op="handover_deliver")
answer_thread, answer_file = partial(_ask, op="answer_thread"), partial(_ask, op="answer_file")
handover_matter, usage_report = partial(_ask, op="handover_matter"), partial(_ask, op="usage_report")


def library(seat: Seat, *, kind: str, dest: str) -> Answer:
    return _ask(seat, "library", kind=kind, dest=dest)
