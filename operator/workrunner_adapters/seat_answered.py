"""A revision code proved needs nothing, ended on the seat: the unchanged files recorded, one fixed line sent.

WHY (2026-12-14). A formatting revision whose every delivered document already was as the request asked was held
for SMD: a person paged to tell the firm what code had proven (packs/law_ca/documents/revise/format_answer.py).
The seat had no ending for a job that files nothing and replies: its recorder refuses a delivery of no files
(jobs/drafting/deliver_by_smd.py ``parse_record``); a stopped job alone reads ``failed`` to the firm; and a
delivered row with no files would leave the next reply in the thread nothing to revise
(workspace_broker/drafting_route.py).

WHAT IT DOES, in this order, each step ending the job with a code for SMD when it cannot be done:

1. Each delivered file the revision read is read back by its id on the matter (``read_sha``): it must still be
   there with the sha256 the revision read it at (``delivered-by-id.json``). A read that fails ends
   ``answer_read_back_failed``, a file that changed ``answer_file_changed``: never a guessed file recorded.
2. The seat job is stopped and those files, by those ids and sha256s, are recorded as its delivery, each a
   version of itself, WITHOUT the delivery email (``notify`` off): the next reply in the thread revises the same
   files. A refusal ends with the recorder's code, as any delivery's does.
3. The fixed lines (revise/notes.toml ``[answers]``) go once, through the broker's ``note_send`` in the
   request's thread, with no model turn (seat_calls ``op_ask``, the path the firm's questions take). Sent or
   already sent ends ``delivered``; any other outcome ends ``answer_<outcome>`` for SMD (``unknown``: a send
   was attempted and may have reached the firm, never sent again).

A run cut short is finished by running it again: the recorder answers ``already_delivered`` and the broker sends
the same words to the same email once.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from workrunner_adapters.seat_calls import SeatCall
from workrunner_adapters.seat_home import keep_as_delivered, write_whole
from workrunner_adapters.seat_revise import KEPT

#: Beside a job's runner state: the answer's codes and where to send it, written when the runner finishes.
ANSWERED = "answered.json"
#: The step whose result carries the answer (the check passes the draft's result on).
STEP = "check"


def codes_of(conn: Any, job_id: int) -> list[str]:
    """The answer's sentence codes from a finished job's check result; [] when it answered nothing."""
    from packs.law_ca.documents.revise import format_answer

    row = conn.execute(
        "SELECT result_json FROM step_results WHERE job_id = ? AND step = ? ORDER BY generation DESC LIMIT 1",
        (job_id, STEP),
    ).fetchone()
    try:
        got = json.loads(row[0]).get(format_answer.KEY) if row is not None else None
    except (TypeError, ValueError, AttributeError):
        return []
    return [str(c) for c in got] if isinstance(got, list) else []


def keep(home: Path, codes: list[str], job: dict[str, Any], kind: str) -> None:
    """The answer kept beside the runner state for ``answer``: its codes, the matter and the request's thread."""
    from workrunner.core.registry import Registry
    from workrunner_adapters.seat_job import PACK_KINDS

    found = Registry([PACK_KINDS]).get(kind)
    version = found.decl.version if found is not None else ""
    record = {"codes": codes, "matter_id": str(job["matter_id"]), "message_ref": str(job.get("message_ref") or ""),
              "kind": kind, "version": version}  # fmt: skip
    write_whole(home / ANSWERED, json.dumps(record))


def _read_back(seat: SeatCall, matter_id: str, files: dict[str, Any]) -> list[dict[str, Any]] | str:
    out = []
    for fid, f in sorted(files.items()):
        got = seat("read_sha", {"matter_id": matter_id, "file_id": fid})
        if not got.get("ok") or not got.get("sha256"):
            return "answer_read_back_failed"
        if got["sha256"] != f.get("base_sha256"):
            return "answer_file_changed"
        out.append({"file_id": fid, "name": f["name"], "bytes": f.get("bytes"), "sha256": got["sha256"],
                    "role": f.get("role") or "draft", "revises": fid})  # fmt: skip
    return out


def _record(seat: SeatCall, job_id: str, record: dict[str, Any]) -> str:
    """The files recorded as the job's delivery, with no delivery email; "" when recorded."""
    stopped = seat("stop", {"job": job_id})
    if not stopped.get("ok"):
        return f"stop_{stopped.get('error')}"
    dry = seat("deliver", {"job": job_id, "record": record, "confirm": None, "notify": False})
    if dry.get("error") == "already_delivered":
        return ""
    if not dry.get("ok") or not dry.get("digest"):
        return f"deliver_{dry.get('error') or 'no_digest'}"
    live = seat("deliver", {"job": job_id, "record": record, "confirm": dry["digest"], "notify": False})
    return "" if live.get("ok") else f"deliver_{live.get('error')}"


def _send(seat: SeatCall, job_id: str, kept: dict[str, Any], text: str) -> str:
    """The fixed lines sent once in the request's thread; "" when sent or already sent."""
    ask = {"job": job_id, "request_ref": kept["message_ref"], "text": text,
           "approved_by": f"work runner, fixed answer of {kept['kind']} v{kept['version']}"}  # fmt: skip
    dry = seat("ask", {**ask, "confirm": None})
    if not dry.get("ok") or not dry.get("digest"):
        return f"answer_{dry.get('error') or 'no_digest'}"
    live = seat("ask", {**ask, "confirm": dry["digest"]})
    if not live.get("ok"):  # an answer lost on the way: the same confirm answers what the first call settled
        live = seat("ask", {**ask, "confirm": dry["digest"]})
    if not live.get("ok"):
        return f"answer_{live.get('error') or 'failed'}"
    outcome = str(live.get("asked") or "")
    return "" if outcome in ("sent", "already_sent") else f"answer_{outcome or 'no_outcome'}"


def answer(seat: SeatCall, home: Path, job_id: str) -> str:
    """The answered job ended on the seat (the module's steps); ``delivered``, or the code SMD sees."""
    from packs.law_ca.documents.revise import format_answer

    kept = json.loads((home / ANSWERED).read_text())
    try:
        text = "\n\n".join(format_answer.lines(list(kept["codes"])))
    except KeyError:
        return "answer_unknown_code"
    if not kept.get("message_ref"):
        return "answer_no_thread"
    laid = home / "inputs" / KEPT
    delivered = json.loads(laid.read_text()) if laid.exists() else {}
    files = delivered.get("files") or {}
    if not files or not delivered.get("folder_id"):
        return "answer_nothing_delivered"
    read = _read_back(seat, str(kept["matter_id"]), files)
    if isinstance(read, str):
        return read
    failed = _record(seat, job_id, {"folder_id": str(delivered["folder_id"]), "files": read})
    if failed:
        return failed
    failed = _send(seat, job_id, kept, text)
    if failed:
        return failed
    try:
        keep_as_delivered(home)
        write_whole(home / "delivered.json", json.dumps({"job": job_id, "at": time.time(), "answered": True}))
    except OSError:
        return "delivered:not_marked"
    return "delivered"


__all__ = ["ANSWERED", "STEP", "answer", "codes_of", "keep"]
