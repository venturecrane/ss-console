"""Each call in the contract as a plain function: ``ops.<call>(seat, **args)``, the arguments exactly as the table in
``__init__.py`` names them, the answer the seat's own dict.

The one thing added is a look at the answer's shape. An ``ok`` with a key missing, or of another type, is no answer:
it comes back as ``no_payload`` (``malformed`` names the keys), which the contract reads as "cut off". So a caller of
a read never works from a guess, and a caller of a write looks for what it sent and never sends it again.
"""

from __future__ import annotations

from typing import Any

from eight.plumbing import CUT_OFF, NOTHING_SENT, UNREACHABLE, Seat

Answer = dict[str, Any]

_BEGUN = {"url": str, "write": dict}
#: What a good answer must hold for the caller to work from it. A call not named here answers ``ok`` alone.
SHAPES: dict[str, dict[str, type]] = {
    "handover_row": {"row": dict},
    "handover_mail": {"request": dict, "thread": list},
    "answer_thread": {"requester": str, "messages": list},
    "answer_file": {"name": str, "sha256": str, "bytes": int},
    "handover_answered": {"answered": bool},
    "handover_matter": {"matter_id": str},
    "handover_stage": {"staged": bool},
    "cases": {"more": bool, "matters": list},
    "matter_listing": {"files": list},
    "matter_folders": {"folders": list, "files": list},
    "pull_files": {"sha256": dict, "created": dict, "failed": dict},
    "read_sha": {"sha256": str, "folder_id": str, "name": str},
    "page_readings": {"pages": dict},
    "attorney_of": {"attorney": str},
    "library": {"files": list, "kinds": list, "attorneys": list},
    "firm_files": {"files": dict},
    "responsible_attorney": {"name": str},
    "working_notes": {"notes": dict},
    "make_folder": {"folder_id": str},
    "file_meta": {"version": str, "folder_id": str, "name": str, "deleted": bool},
    "send_file": {"folder_id": str},
    "begin_file": {"folder_id": str, "file_id": str, **_BEGUN},
    "begin_version": _BEGUN,
    "handover_deliver": {"delivered": bool, "already": bool, "reply": str},
    "handover_end": {"ended": bool},
    "handover_prefer": {"accepted": bool},
}


def _ask(seat: Seat, op: str, **args: Any) -> Answer:
    got = seat.call(op, **args)
    if not isinstance(got, dict) or not isinstance(got.get("ok"), bool):
        return {"ok": False, "error": "no_payload", "malformed": ["ok"]}
    if not got["ok"]:
        said = isinstance(got.get("error"), str) and got["error"]
        return got if said else {**got, "error": "no_payload", "malformed": ["error"]}
    holds = {"claimed_at": str} if op == "handover_answered" and args.get("reclaim") else SHAPES.get(op, {})
    wrong = [k for k, kind in holds.items() if type(got.get(k)) is not kind]
    return {"ok": False, "error": "no_payload", "malformed": wrong} if wrong else got


def lost(got: Answer) -> bool:
    """Whether a call that did not answer ok may have happened all the same: a write then is looked for, never sent
    again. NOTHING_SENT first: it shares a first word with UNREACHABLE."""
    code = "" if got["ok"] else str(got["error"])
    return code not in NOTHING_SENT and code.partition(":")[0] in UNREACHABLE | CUT_OFF


def _given(**optional: Any) -> dict[str, Any]:
    """The optional arguments that say something: one left at its default is not sent."""
    return {k: v for k, v in optional.items() if v not in (None, "", False)}


def handover_row(seat: Seat, *, owed_id: str) -> Answer:
    return _ask(seat, "handover_row", owed_id=owed_id)


def handover_mail(seat: Seat, *, owed_id: str) -> Answer:
    return _ask(seat, "handover_mail", owed_id=owed_id)


def answer_thread(seat: Seat, *, request_ref: str, since: str) -> Answer:
    return _ask(seat, "answer_thread", request_ref=request_ref, since=since)


def answer_file(seat: Seat, *, graph_message_id: str, attachment_id: str, dest: str) -> Answer:
    return _ask(seat, "answer_file", graph_message_id=graph_message_id, attachment_id=attachment_id, dest=dest)


def handover_answered(seat: Seat, *, owed_id: str, reclaim: bool = False) -> Answer:
    return _ask(seat, "handover_answered", owed_id=owed_id, **_given(reclaim=reclaim))


def handover_matter(seat: Seat, *, owed_id: str, number: str, id: str) -> Answer:
    return _ask(seat, "handover_matter", owed_id=owed_id, number=number, id=id)


def handover_stage(seat: Seat, *, owed_id: str) -> Answer:
    return _ask(seat, "handover_stage", owed_id=owed_id)


def cases(seat: Seat, *, words: str) -> Answer:
    return _ask(seat, "cases", words=words)


def matter_listing(seat: Seat, *, matter_id: str) -> Answer:
    return _ask(seat, "matter_listing", matter_id=matter_id)


def matter_folders(seat: Seat, *, matter_id: str) -> Answer:
    return _ask(seat, "matter_folders", matter_id=matter_id)


def pull_files(seat: Seat, *, matter_id: str, files: dict[str, str], dest: str, partial: bool = False) -> Answer:
    return _ask(seat, "pull_files", matter_id=matter_id, files=files, dest=dest, **_given(partial=partial))


def read_sha(seat: Seat, *, matter_id: str, file_id: str) -> Answer:
    return _ask(seat, "read_sha", matter_id=matter_id, file_id=file_id)


def page_readings(seat: Seat, *, sha256: str, pages: list[int]) -> Answer:
    return _ask(seat, "page_readings", sha256=sha256, pages=pages)


def attorney_of(seat: Seat, *, email: str) -> Answer:
    return _ask(seat, "attorney_of", email=email)


def library(seat: Seat, *, kind: str, dest: str) -> Answer:
    return _ask(seat, "library", kind=kind, dest=dest)


def firm_files(seat: Seat, *, names: list[str]) -> Answer:
    return _ask(seat, "firm_files", names=names)


def responsible_attorney(seat: Seat, *, matter_id: str) -> Answer:
    return _ask(seat, "responsible_attorney", matter_id=matter_id)


def working_notes(seat: Seat, *, names: list[str]) -> Answer:
    return _ask(seat, "working_notes", names=names)


def make_folder(seat: Seat, *, matter_id: str, name: str, parent_id: str = "") -> Answer:
    return _ask(seat, "make_folder", matter_id=matter_id, name=name, **_given(parent_id=parent_id))


def file_meta(seat: Seat, *, matter_id: str, file_id: str) -> Answer:
    return _ask(seat, "file_meta", matter_id=matter_id, file_id=file_id)


def send_file(seat: Seat, *, matter_id: str, folder_id: str, folder_name: str, name: str, path: str) -> Answer:
    return _ask(
        seat, "send_file", matter_id=matter_id, folder_id=folder_id, folder_name=folder_name, name=name, path=path
    )


def send_version(
    seat: Seat, *, matter_id: str, file_id: str, version: str, folder_id: str, name: str, path: str
) -> Answer:
    return _ask(
        seat,
        "send_version",
        matter_id=matter_id,
        file_id=file_id,
        version=version,
        folder_id=folder_id,
        name=name,
        path=path,
    )


def begin_file(seat: Seat, *, matter_id: str, folder_id: str, folder_name: str, name: str, sha256: str) -> Answer:
    return _ask(
        seat, "begin_file", matter_id=matter_id, folder_id=folder_id, folder_name=folder_name, name=name, sha256=sha256
    )


def begin_version(
    seat: Seat, *, matter_id: str, file_id: str, version: str, folder_id: str, name: str, sha256: str
) -> Answer:
    return _ask(
        seat,
        "begin_version",
        matter_id=matter_id,
        file_id=file_id,
        version=version,
        folder_id=folder_id,
        name=name,
        sha256=sha256,
    )


def put_bytes(seat: Seat, *, url: str, path: str) -> Answer:
    return _ask(seat, "put_bytes", url=url, path=path)


def end_upload(seat: Seat, *, write: dict[str, Any], error: str | None) -> Answer:
    return _ask(seat, "end_upload", write=write, error=error)


def handover_deliver(seat: Seat, *, record: dict[str, Any]) -> Answer:
    return _ask(seat, "handover_deliver", record=record)


def handover_end(seat: Seat, *, owed_id: str, code: str) -> Answer:
    return _ask(seat, "handover_end", owed_id=owed_id, code=code)


def handover_prefer(seat: Seat, *, owed_id: str, quote: str, kind: str, signer: str, about: str = "wording") -> Answer:
    return _ask(seat, "handover_prefer", owed_id=owed_id, quote=quote, kind=kind, signer=signer, about=about)
