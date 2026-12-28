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


def answer_thread(seat: Seat, *, request_ref: str, since: str) -> Answer:
    return _ask(seat, "answer_thread", request_ref=request_ref, since=since)


def answer_file(seat: Seat, *, graph_message_id: str, attachment_id: str, dest: str) -> Answer:
    return _ask(seat, "answer_file", graph_message_id=graph_message_id, attachment_id=attachment_id, dest=dest)


def handover_matter(seat: Seat, *, owed_id: str, number: str, id: str) -> Answer:
    return _ask(seat, "handover_matter", owed_id=owed_id, number=number, id=id)


def handover_answered(seat: Seat, *, owed_id: str, reclaim: bool = False) -> Answer:
    return _ask(seat, "handover_answered", owed_id=owed_id, **({"reclaim": True} if reclaim else {}))


def handover_stage(seat: Seat, *, owed_id: str, tasks: list[str] | None = None) -> Answer:
    return _ask(seat, "handover_stage", owed_id=owed_id, **({"tasks": tasks} if tasks else {}))


def handover_attach(seat: Seat, *, owed_id: str, attach: list[Answer]) -> Answer:
    return _ask(seat, "handover_attach", owed_id=owed_id, attach=attach)


def handover_deliver(seat: Seat, *, record: Answer) -> Answer:
    return _ask(seat, "handover_deliver", record=record)


def handover_prefer(seat: Seat, *, owed_id: str, quote: str, kind: str, signer: str, about: str = "wording") -> Answer:
    return _ask(seat, "handover_prefer", owed_id=owed_id, quote=quote, kind=kind, signer=signer, about=about)


def pull_files(seat: Seat, *, matter_id: str, files: dict[str, str], dest: str, partial: bool = False) -> Answer:
    more = {"partial": True} if partial else {}
    return _ask(seat, "pull_files", matter_id=matter_id, files=files, dest=dest, **more)


def read_sha(seat: Seat, *, matter_id: str, file_id: str) -> Answer:
    return _ask(seat, "read_sha", matter_id=matter_id, file_id=file_id)


def make_folder(seat: Seat, *, matter_id: str, name: str, parent_id: str = "") -> Answer:
    return _ask(seat, "make_folder", matter_id=matter_id, name=name, parent_id=parent_id)


send_file, send_version = partial(_ask, op="send_file"), partial(_ask, op="send_version")
matter_listing, matter_folders = partial(_ask, op="matter_listing"), partial(_ask, op="matter_folders")
cases, responsible_attorney = partial(_ask, op="cases"), partial(_ask, op="responsible_attorney")
firm_files, working_notes = partial(_ask, op="firm_files"), partial(_ask, op="working_notes")
person_ways, handover_mail = partial(_ask, op="person_ways"), partial(_ask, op="handover_mail")


def page_readings(seat: Seat, *, sha256: str, pages: list[int]) -> Answer:
    return _ask(seat, "page_readings", sha256=sha256, pages=pages)


def library(seat: Seat, *, kind: str, dest: str) -> Answer:
    return _ask(seat, "library", kind=kind, dest=dest)
