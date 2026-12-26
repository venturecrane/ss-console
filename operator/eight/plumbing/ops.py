"""Each call in the contract as a plain function: ``ops.<call>(seat, **args)``, the arguments exactly as the table in
``__init__.py`` names them, the answer the seat's own dict.

The one thing added is a look at the answer's shape. An ``ok`` with a key missing, or of another type, is no answer:
it comes back as ``no_payload`` (``malformed`` names the keys), which the contract reads as "cut off". So a caller of
a read never works from a guess, and the caller of a write looks whether it happened.
"""

from __future__ import annotations

from typing import Any

from eight.plumbing import Seat

Answer = dict[str, Any]

#: What a good answer must hold for the caller to work from it.
SHAPES: dict[str, dict[str, type]] = {
    "handover_row": {"row": dict},
    "handover_mail": {"request": dict, "thread": list},
    "answer_thread": {"requester": str, "messages": list},
    "answer_file": {"name": str, "sha256": str, "bytes": int},
    "handover_matter": {"matter_id": str},
    "handover_answered": {"answered": bool},
    "handover_stage": {"staged": bool},
    "handover_attach": {"files": list},
    "handover_deliver": {"delivered": bool, "already": bool, "reply": str},
    "handover_prefer": {"accepted": bool},
    "cases": {"more": bool, "matters": list},
    "matter_listing": {"files": list},
    "pull_files": {"sha256": dict, "created": dict, "failed": dict},
    "matter_folders": {"folders": list, "files": list},
    "read_sha": {"version": str, "folder_id": str, "name": str, "sha256": str},
    "make_folder": {"folder_id": str},
    "send_file": {"folder_id": str},
    "send_version": {},
    "page_readings": {"pages": dict},
    "library": {"files": list, "kinds": list, "attorneys": list},
    "firm_files": {"files": dict},
    "responsible_attorney": {"name": str},
    "working_notes": {"notes": dict},
}


def _ask(seat: Seat, op: str, **args: Any) -> Answer:
    got = seat.call(op, **args)
    if not isinstance(got, dict) or not isinstance(got.get("ok"), bool):
        return {"ok": False, "error": "no_payload", "malformed": ["ok"]}
    if not got["ok"]:
        said = isinstance(got.get("error"), str) and got["error"]
        return got if said else {**got, "error": "no_payload", "malformed": ["error"]}
    shape = {"claimed_at": str} if args.get("reclaim") else SHAPES[op]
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


def handover_mail(seat: Seat, *, owed_id: str) -> Answer:
    return _ask(seat, "handover_mail", owed_id=owed_id)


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


def cases(seat: Seat, *, words: str) -> Answer:
    return _ask(seat, "cases", words=words)


def matter_listing(seat: Seat, *, matter_id: str) -> Answer:
    return _ask(seat, "matter_listing", matter_id=matter_id)


def pull_files(seat: Seat, *, matter_id: str, files: dict[str, str], dest: str, partial: bool = False) -> Answer:
    more = {"partial": True} if partial else {}
    return _ask(seat, "pull_files", matter_id=matter_id, files=files, dest=dest, **more)


def matter_folders(seat: Seat, *, matter_id: str) -> Answer:
    return _ask(seat, "matter_folders", matter_id=matter_id)


def read_sha(seat: Seat, *, matter_id: str, file_id: str) -> Answer:
    return _ask(seat, "read_sha", matter_id=matter_id, file_id=file_id)


def make_folder(seat: Seat, *, matter_id: str, name: str, parent_id: str = "") -> Answer:
    return _ask(seat, "make_folder", matter_id=matter_id, name=name, parent_id=parent_id)


def send_file(seat: Seat, **args: str) -> Answer:
    return _ask(seat, "send_file", **args)


def send_version(seat: Seat, **args: str) -> Answer:
    return _ask(seat, "send_version", **args)


def page_readings(seat: Seat, *, sha256: str, pages: list[int]) -> Answer:
    return _ask(seat, "page_readings", sha256=sha256, pages=pages)


def library(seat: Seat, *, kind: str, dest: str) -> Answer:
    return _ask(seat, "library", kind=kind, dest=dest)


def firm_files(seat: Seat, *, names: list[str]) -> Answer:
    return _ask(seat, "firm_files", names=names)


def responsible_attorney(seat: Seat, *, matter_id: str) -> Answer:
    return _ask(seat, "responsible_attorney", matter_id=matter_id)


def working_notes(seat: Seat, *, names: list[str]) -> Answer:
    return _ask(seat, "working_notes", names=names)
