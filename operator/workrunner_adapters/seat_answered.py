"""A revision code proved needs nothing, ended on the seat: the unchanged files recorded, one fixed line sent.

WHY (2026-12-14). A formatting revision whose every delivered document already was as the request asked was held
for SMD: a person paged to tell the firm what code had proven (packs/law_ca/documents/revise/format_answer.py).
The seat had no ending for a job that files nothing and replies: its recorder refuses a delivery of no files
(jobs/drafting/deliver_by_smd.py ``parse_record``); a stopped job alone reads ``failed`` to the firm; and a
delivered row with no files would leave the next reply in the thread nothing to revise
(workspace_broker/drafting_route.py).

WHAT IT DOES, in this order. Every check that can refuse runs before anything is written, and each ends the job
with a code for SMD, the seat job left as it was:

1. Each delivered file the revision read carries the role its delivery recorded (seat_revise.py ``roles_of``):
   one with none ends ``answer_role_unknown``. A file is never recorded under a role guessed for it (an attorney
   notes file recorded as a draft is revised as a response next time: review of #4626).
2. Each is read back by its id on the matter (``read_sha``): it must still be there with the sha256 the revision
   read it at (``delivered-by-id.json``). A read that fails ends ``answer_read_back_failed``, a file that changed
   ``answer_file_changed``: never a guessed file recorded.
3. The fixed lines (revise/notes.toml ``[answers]``) are previewed in the request's thread (the broker's
   ``note_preview``, through seat_calls ``op_ask``, once more on a lost answer). A refusal (the request email not
   in the inbox, too old, a sender not allowed) ends ``answer_<code>`` with nothing recorded.

Then the writes:

4. The seat job is stopped and those files, by those ids, sha256s and roles, are recorded as its delivery, each a
   version of itself, WITHOUT the delivery email (``notify`` off): the next reply in the thread revises the same
   files. A refusal ends with the recorder's code, as any delivery's does.
5. The previewed lines go once through the broker's ``note_send``, with its digest and no model turn. Sent or
   already sent ends ``delivered``; any other outcome ends ``answer_<outcome>`` for SMD (``unknown``: a send was
   attempted and may have reached the firm, never sent again).

A RUN CUT SHORT after step 4 cannot record again (the job is delivered: the seat refuses to stop it). So step 4
first reads the job's delivery (seat_kept ``revise_parts``): delivered with exactly these files, by id, sha256 and
role, it goes straight to the send, which the broker sends once for the same words and email. Delivered with any
other files ends ``answer_delivered_otherwise``.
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
#: The roles a delivery records a file under (jobs/drafting/deliver_by_smd.py ``ROLES``).
ROLES = ("draft", "attorney_notes", "exhibit", "exhibit_index", "form")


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
                    "role": f["role"], "revises": fid})  # fmt: skip
    return out


def _ask(seat: SeatCall, ask: dict[str, Any], confirm: str | None) -> dict[str, Any]:
    """One preview or send through ``op_ask``, once more on a lost answer (the broker answers a repeat with what
    the first call settled: never a second send)."""
    got = seat("ask", {**ask, "confirm": confirm})
    return got if got.get("ok") else seat("ask", {**ask, "confirm": confirm})


def _recorded(seat: SeatCall, job_id: str, read: list[dict[str, Any]]) -> bool | str:
    """Whether the job is already delivered with exactly these files (a run cut short after recording); a code
    when it is delivered with others."""
    from workspace_broker.drafting_ledger import pair_proven

    got = seat("revise_parts", {"job": job_id})
    if not got.get("ok") or got.get("state") != "delivered":
        return False
    paired = pair_proven(got.get("files"), got.get("proven")) or []
    mine = sorted((f["file_id"], f["sha256"], f["role"]) for f in read)
    theirs = sorted((str(f["file_id"]), str(f["sha256"]), str(f["role"])) for f in paired)
    return True if mine == theirs else "answer_delivered_otherwise"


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


def _checked(home: Path) -> tuple[dict[str, Any], str, dict[str, Any]] | str:
    """The answer, its words and the delivered files, every one with its role; else the code that refuses."""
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
    if any(f.get("role") not in ROLES for f in files.values()):
        return "answer_role_unknown"
    return kept, text, delivered


def answer(seat: SeatCall, home: Path, job_id: str) -> str:
    """The answered job ended on the seat (the module's steps); ``delivered``, or the code SMD sees."""
    checked = _checked(home)
    if isinstance(checked, str):
        return checked
    kept, text, delivered = checked
    read = _read_back(seat, str(kept["matter_id"]), delivered["files"])
    if isinstance(read, str):
        return read
    ask = {"job": job_id, "request_ref": kept["message_ref"], "text": text,
           "approved_by": f"work runner, fixed answer of {kept['kind']} v{kept['version']}"}  # fmt: skip
    preview = _ask(seat, ask, None)
    if not preview.get("ok") or not preview.get("digest"):
        return f"answer_{preview.get('error') or 'no_digest'}"  # nothing recorded: the job as it was
    done = _recorded(seat, job_id, read)
    if isinstance(done, str):
        return done
    if not done:
        failed = _record(seat, job_id, {"folder_id": str(delivered["folder_id"]), "files": read})
        if failed:
            return failed
    sent = _ask(seat, ask, str(preview["digest"]))
    if not sent.get("ok"):
        return f"answer_{sent.get('error') or 'failed'}"
    outcome = str(sent.get("asked") or "")
    if outcome not in ("sent", "already_sent"):
        return f"answer_{outcome or 'no_outcome'}"
    try:
        keep_as_delivered(home)
        write_whole(home / "delivered.json", json.dumps({"job": job_id, "at": time.time(), "answered": True}))
    except OSError:
        return "delivered:not_marked"
    return "delivered"


__all__ = ["ANSWERED", "ROLES", "STEP", "answer", "codes_of", "keep"]
