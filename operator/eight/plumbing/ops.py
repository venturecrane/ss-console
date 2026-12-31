"""Each call in the contract as a plain function: ``ops.<call>(seat, **args)``, the arguments exactly as ``OPS``
names them, the answer the seat's own dict.

The one thing added is a look at the answer's shape. An ``ok`` with a key missing, or of another type, is no answer:
it comes back as ``no_payload`` (``malformed`` names the keys), which the contract reads as "cut off".
"""

from __future__ import annotations

from functools import partial
from typing import Any

from eight.plumbing import OPS, Seat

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
    got = _ask(seat, "handover_row", owed_id=owed_id)
    if not got["ok"]:
        return got
    row, env = got["row"], got["row"].get("envelope") or {}
    if env.get("tasks") and "tasks" in row:  # it takes their ids at the stage too, as a seat not updated yet does not
        return got | {"supports": [*(got.get("supports") or []), "tasks"]}
    whole = {"id": "", "lane": env.get("lane") or "", "matter_id": row.get("matter_id"), "envelope": {}}
    row["tasks"] = env.get("tasks") or [whole]  # it keeps the request as one piece of work, and nothing names a task
    return got


cases, library, read_sha, pull_files = (partial(_ask, op=op) for op in ("cases", "library", "read_sha", "pull_files"))
send_file, send_version, make_folder = (partial(_ask, op=op) for op in ("send_file", "send_version", "make_folder"))
firm_files, working_notes, answer_file = (partial(_ask, op=op) for op in ("firm_files", "working_notes", "answer_file"))
handover_mail, answer_thread, page_readings = (
    partial(_ask, op=op) for op in ("handover_mail", "answer_thread", "page_readings")
)
matter_listing, matter_folders = (partial(_ask, op=op) for op in ("matter_listing", "matter_folders"))
person_ways, responsible_attorney = (partial(_ask, op=op) for op in ("person_ways", "responsible_attorney"))
handover_answered, handover_stage = (partial(_ask, op=op) for op in ("handover_answered", "handover_stage"))
handover_prefer, handover_matter = (partial(_ask, op=op) for op in ("handover_prefer", "handover_matter"))
handover_attach, handover_deliver = (partial(_ask, op=op) for op in ("handover_attach", "handover_deliver"))
