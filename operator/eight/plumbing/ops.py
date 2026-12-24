"""Each call in the contract as a plain function: ``ops.<call>(seat, **args)``, the arguments exactly as the table in
``__init__.py`` names them, the answer the seat's own dict.

The one thing added is a look at the answer's shape. An ``ok`` with a key missing, or of another type, is no answer:
it comes back as ``no_payload`` (``malformed`` names the keys), which the contract reads as "cut off". So a caller of
a read never works from a guess, and the caller of the one write looks whether it was set.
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
    "cases": {"more": bool, "matters": list},
    "matter_listing": {"files": list},
    "pull_files": {"sha256": dict, "created": dict, "failed": dict},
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
    wrong = [k for k, kind in SHAPES[op].items() if type(got.get(k)) is not kind]
    return {"ok": False, "error": "no_payload", "malformed": wrong} if wrong else got


def handover_row(seat: Seat, *, owed_id: str) -> Answer:
    return _ask(seat, "handover_row", owed_id=owed_id)


def handover_mail(seat: Seat, *, owed_id: str) -> Answer:
    return _ask(seat, "handover_mail", owed_id=owed_id)


def answer_thread(seat: Seat, *, request_ref: str, since: str) -> Answer:
    return _ask(seat, "answer_thread", request_ref=request_ref, since=since)


def answer_file(seat: Seat, *, graph_message_id: str, attachment_id: str, dest: str) -> Answer:
    return _ask(seat, "answer_file", graph_message_id=graph_message_id, attachment_id=attachment_id, dest=dest)


def handover_matter(seat: Seat, *, owed_id: str, number: str, id: str) -> Answer:
    return _ask(seat, "handover_matter", owed_id=owed_id, number=number, id=id)


def cases(seat: Seat, *, words: str) -> Answer:
    return _ask(seat, "cases", words=words)


def matter_listing(seat: Seat, *, matter_id: str) -> Answer:
    return _ask(seat, "matter_listing", matter_id=matter_id)


def pull_files(seat: Seat, *, matter_id: str, files: dict[str, str], dest: str, partial: bool = False) -> Answer:
    return _ask(
        seat, "pull_files", matter_id=matter_id, files=files, dest=dest, **({"partial": True} if partial else {})
    )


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
