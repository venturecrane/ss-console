"""The seat op that hands a reply's change back to the revision of the delivery it replied to (2026-12-13).

``hand_back`` runs one program as root on the seat (the jobs runner's own socket client, as seat_notes.py does),
asking the broker's ``drafting_job_submit`` for the reply job's own email again with ``revise_of`` (the delivery)
and ``hand_back_of`` (the reply job): the broker routes it as that delivery's revision, once per reply job, as the
attorney's request (workspace_broker/drafting_hand_back.py). The envelope is the reply job's queue record, so
nothing here is typed; the words are the reply's own (or its agreed change quotes), which the broker checks.
Asked once: a write is never repeated here, and a second ask answers the first's job (``repeat``).
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

#: Only ``drafting_job_submit`` with a hand-back passes this program; anything else is refused on the seat.
HAND_BACK_SCRIPT = r"""
import json, sys
from jobs.broker_socket import connect, encode, read_reply
sock_path, req_path, timeout = sys.argv[1], sys.argv[2], float(sys.argv[3])
req = json.load(open(req_path, encoding="utf-8"))
env = req.get("envelope") or {}
if req.get("action") != "drafting_job_submit" or not env.get("hand_back_of") or not env.get("revise_of"):
    print("@@SEAT@@" + json.dumps({"ok": False, "error": "not_a_hand_back"}))
    raise SystemExit
try:
    s = connect(sock_path, timeout=timeout)
except OSError as exc:
    print("@@SEAT@@" + json.dumps({"ok": False, "error": "broker_unreachable", "why": type(exc).__name__}))
    raise SystemExit
try:
    with s:
        s.sendall(encode(req))
        buf = bytes(read_reply(s))
except OSError as exc:
    print("@@SEAT@@" + json.dumps({"ok": False, "error": "no_answer", "why": type(exc).__name__}))
    raise SystemExit
try:
    reply = json.loads(buf.decode("utf-8") or "{}")
except ValueError:
    reply = {}
if not isinstance(reply, dict) or not reply:
    print("@@SEAT@@" + json.dumps({"ok": False, "error": "no_answer"}))
    raise SystemExit
print("@@SEAT@@" + json.dumps({"ok": True, "reply": reply}))
"""
SOCKET_S = 60.0


def envelope(job: dict[str, Any], revise_of: str, words: str) -> dict[str, Any]:
    """The hand-back's envelope, from the reply job's own queue record (workspace_broker/drafting_ledger.py
    ``queue_record``): its matter, filing target, requester, email and class; the words given."""
    to = (
        {"id": job["file_to_matter_id"], "number": job["file_to_matter_number"]}
        if job.get("file_to_matter_id")
        else None
    )
    return {
        "matter": {"id": job["matter_id"], "number": job["matter_number"]},
        "file_to": to if to and to["id"] != job["matter_id"] else None,
        "requested_by": job["requester"],
        "request_ref": job["message_ref"],
        "request_text": words,
        "document_class": job["document_class"],
        "revise_of": revise_of,
        "hand_back_of": job["job_id"],
    }


class HandBackOps:
    """``hand_back`` for the work runner's seat driver (seat_calls.RealSeat)."""

    def op_hand_back(self, job: str, record: dict[str, Any], revise_of: str, words: str) -> dict[str, Any]:
        """``job``: the reply job's id; ``record``: its queue record as the seat's envelope read gave it."""
        if str(record.get("job_id")) != job:
            return {"ok": False, "error": "record_mismatch"}
        body = json.dumps({"action": "drafting_job_submit", "envelope": envelope(record, revise_of, words)},
                          ensure_ascii=False).encode("utf-8")  # fmt: skip
        path = f"/tmp/workrunner-hand-back-{hashlib.sha256(body).hexdigest()[:16]}.json"
        with self._placed(path, body) as placed:  # type: ignore[attr-defined]
            if not placed:
                return {"ok": False, "error": "request_not_placed"}
            sock = self._broker_socket()  # type: ignore[attr-defined]
            argv = [self.layout["JOBS_PYTHON"], "-I", "-c", HAND_BACK_SCRIPT, sock, path, str(SOCKET_S)]  # type: ignore[attr-defined]
            got = self._payload(self._root(argv).stdout)  # type: ignore[attr-defined]
        reply = got.get("reply") or {}
        if not got.get("ok"):
            return got
        if reply.get("accepted") is True:
            return {"ok": True, "job_id": reply.get("job_id"), "repeat": bool(reply.get("repeat"))}
        return {"ok": False, "error": str(reply.get("code") or "refused")}


__all__ = ["HAND_BACK_SCRIPT", "HandBackOps", "envelope"]
