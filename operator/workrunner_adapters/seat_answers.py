"""The calls that carry the firm's answer to a job's one fixed question from the seat (mixed into seat_calls
``RealSeat``).

Each is root's ``python -m jobs.handover_seat`` on the seat (runners/jobs/jobs/handover_seat.py), one broker
verb of workspace_broker/firm_answer.py, with the broker's socket named from the seat's layout:

- ``answer_thread``: every message received in the request's thread after the question was asked (``since``),
  with its own words, its file attachments and whether the seat took it as a request of its own;
- ``answer_file``: one of those attachments, written to ``dest`` here and checked against its sha256.

Both only read the seat. Ids and codes in the log; the text and the bytes reach only this job's home.
"""

from __future__ import annotations

import base64
import hashlib
from pathlib import Path
from typing import Any

from workrunner_adapters.seat_errors import SeatUnreachable

ANSWER_READS = frozenset({"answer_thread", "answer_file"})


class AnswerOps:
    """Mixed into RealSeat: uses its ``_root``, ``_payload``, ``broker_env`` and ``layout``."""

    layout: dict[str, str]

    def _answers(self, *args: str) -> dict[str, Any]:
        argv = ["env", self.broker_env(), self.layout["JOBS_PYTHON"], "-m", "jobs.handover_seat", *args]  # type: ignore[attr-defined]
        done = self._root(argv)  # type: ignore[attr-defined]
        try:
            return self._payload(done.stdout)  # type: ignore[attr-defined]
        except ValueError as exc:
            raise SeatUnreachable("no answer from the seat") from exc

    def op_answer_thread(self, request_ref: str, since: str) -> dict[str, Any]:
        if not request_ref or not since:
            return {"ok": False, "error": "bad_ref"}
        return self._answers("answers", request_ref, since)

    def op_answer_file(self, graph_message_id: str, attachment_id: str, dest: str) -> dict[str, Any]:
        got = self._answers("answer-file", graph_message_id, attachment_id)
        if not got.get("ok"):
            return got
        try:
            data = base64.b64decode(str(got.get("b64") or ""), validate=True)
        except ValueError:
            return {"ok": False, "error": "file_unreadable"}
        sha = hashlib.sha256(data).hexdigest()
        if sha != got.get("sha256"):
            return {"ok": False, "error": "file_unreadable"}
        Path(dest).write_bytes(data)
        return {"ok": True, "name": str(got.get("name") or ""), "sha256": sha, "bytes": len(data)}


__all__ = ["ANSWER_READS", "AnswerOps"]
