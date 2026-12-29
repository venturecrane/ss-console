"""The calls that carry the firm's answer to a job's one fixed question from the seat (mixed into seat_calls
``RealSeat``).

Each is root's ``python -m tasks.handover_seat`` on the seat (runners/tasks/tasks/handover_seat.py), one broker
verb of workspace_broker/firm_answer.py, with the broker's socket named from the seat's layout:

- ``answer_thread``: every message received in the request's thread after the question was asked (``since``),
  with its own words, its file attachments and whether the seat took it as a request of its own;
- ``answer_file``: one of those attachments, written to ``dest`` here and checked against its sha256. A file
  larger than one console answer carries (the seat refuses it whole, ``file_in_pieces``) is read in pieces by byte
  offset, each piece giving the whole file's size and sha256, and the joined bytes are checked against that sha256
  before anything is written. An older seat refuses it ``file_too_large``, as before; the lead is told either code.

Both only read the seat. Ids and codes in the log; the text and the bytes reach only this job's home.
"""

from __future__ import annotations

import base64
import hashlib
import os
from pathlib import Path
from typing import Any

from workrunner_adapters.seat_errors import SeatUnreachable

ANSWER_READS = frozenset({"answer_thread", "answer_file"})
#: The seat's refusal of a file too large for one answer: read it in pieces (workspace_broker/firm_answer.py).
IN_PIECES = "file_in_pieces"
#: The suffix a file has while it is written: never a fetched file.
PART = ".part"


def write_complete(dest: Path, data: bytes) -> None:
    """The file at ``dest`` whole or not at all: written beside it as ``<name>.part``, then renamed into place, so
    a write cut short leaves only the ``.part`` (rewritten on the next fetch), never a short file under the name
    the lead's ``thread`` takes as fetched."""
    part = dest.with_name(dest.name + PART)
    part.write_bytes(data)
    os.replace(part, dest)


class AnswerOps:
    """Mixed into RealSeat: uses its ``_root``, ``_payload``, ``broker_env`` and ``layout``."""

    layout: dict[str, str]

    def _answers(self, *args: str) -> dict[str, Any]:
        argv = ["env", self.broker_env(), self.layout["TASKS_PYTHON"], "-m", "tasks.handover_seat", *args]  # type: ignore[attr-defined]
        done = self._root(argv)  # type: ignore[attr-defined]
        try:
            return self._payload(done.stdout)  # type: ignore[attr-defined]
        except ValueError as exc:
            raise SeatUnreachable("no answer from the seat") from exc

    def op_answer_thread(self, request_ref: str, since: str) -> dict[str, Any]:
        if not request_ref or not since:
            return {"ok": False, "error": "bad_ref"}
        return self._answers("answers", request_ref, since)

    def op_request_mail(self, ref: str) -> dict[str, Any]:
        """The request email's own subject and words from the Operator's mailbox, read only: a replay's envelope
        rebuild once the request index has let its copy go (readiness_rebuild ``_index``). They stay in the
        replay's memory on the workspace."""
        if not ref:
            return {"ok": False, "error": "bad_ref"}
        got = self._answers("request", ref)
        words = got.get("request") if got.get("ok") else None
        if not isinstance(words, dict) or not str(words.get("text") or "").strip():
            return {"ok": False, "error": str(got.get("error") or "no_request")}
        return {"ok": True, "text": str(words["text"]), "subject": str(words.get("subject") or "")}

    def op_answer_file(self, graph_message_id: str, attachment_id: str, dest: str) -> dict[str, Any]:
        got = self._answers("answer-file", graph_message_id, attachment_id)
        if got.get("error") == IN_PIECES:
            got = self._pieces(graph_message_id, attachment_id)
        if not got.get("ok"):
            return got
        try:
            data = base64.b64decode(str(got.get("b64") or ""), validate=True)
        except ValueError:
            return {"ok": False, "error": "file_unreadable"}
        sha = hashlib.sha256(data).hexdigest()
        if sha != got.get("sha256"):
            return {"ok": False, "error": "file_unreadable"}
        write_complete(Path(dest), data)
        return {"ok": True, "name": str(got.get("name") or ""), "sha256": sha, "bytes": len(data)}

    def _pieces(self, graph_message_id: str, attachment_id: str) -> dict[str, Any]:
        """A file too large for one answer, read piece by piece from byte 0 to its size: the whole file's answer,
        joined, or the first refusal. Every piece must name the same size and sha256, start where the last
        ended and carry bytes, or the file is ``file_unreadable``: never a file joined from two versions."""
        parts: list[bytes] = []
        first: dict[str, Any] = {}
        offset = 0
        while True:
            got = self._answers("answer-file", graph_message_id, attachment_id, str(offset))
            if not got.get("ok"):
                return got
            first = first or got
            try:
                piece = base64.b64decode(str(got.get("b64") or ""), validate=True)
            except ValueError:
                return {"ok": False, "error": "file_unreadable"}
            same = all(got.get(k) == first.get(k) for k in ("size", "sha256"))
            if not same or got.get("offset") != offset or not piece or type(got.get("size")) is not int:
                return {"ok": False, "error": "file_unreadable"}
            parts.append(piece)
            offset += len(piece)
            if offset >= got["size"]:
                break
        whole = b"".join(parts)
        if len(whole) != first["size"]:
            return {"ok": False, "error": "file_unreadable"}
        return {**first, "b64": base64.b64encode(whole).decode("ascii")}


__all__ = ["ANSWER_READS", "IN_PIECES", "PART", "AnswerOps", "write_complete"]
