"""The calls a hand-over's sitting makes to the firm's seat (mixed into seat_calls ``RealSeat``).

Each is root's ``python -m tasks.handover_seat`` on the seat (runners/tasks/tasks/handed_seat.py), one broker
verb of workspace_broker/handed_return.py, with the broker's socket named from the seat's layout:

- ``handover_row``: the open hand-over row, its envelope and the documents its thread delivered (its claim);
- ``handover_mail``: the request email and its thread, read by id from the Operator's mailbox up to the claim;
- ``handover_answered``: whether a reply went out in the row's thread after the claim (``reclaim``: the claim moved
  to now instead), asked by the finish before anything is filed or sent. Never asked again on its own: an
  answer lost on a dropped connection is a refusal, and nothing is filed;
- ``handover_deliver``: the delivery recorded and the row closed, then the Operator's one reply sent in code
  by the broker (``job_note_send``);
- ``handover_end``: the row ended could-not with one code, back to SMD, paged;
- ``handover_stop_open``: row g, a recipe job's declared stop opened as a hand-over row;
- ``handover_prefer``: a sentence the signer wrote in a message of theirs in the request's thread kept as their rule
  for a kind, once the request is filed and replied (``tasks.handover_seat prefer``, the broker's ``preference_record``);
- ``handover_correct``: files SMD corrected on the matter after the request delivered them, read back there by the seat
  and recorded on the delivery (note_by_hand ``--corrected``); asked again, it changes nothing more;
- ``attorney_of``: the roster attorney whose email is given, by name ("" only when a roster was read and names
  nobody; a missing or unusable roster is an error, asked again later), read from the seat's installed roster (the
  roster the broker reads) under :data:`PREFER_TIMEOUT_S`, for a preference kept on a row with no signer laid;
- ``cases``: the matters matching a name or number, the connector's own matter search (a read, no row).

Ids and codes in the log; the row's envelope reaches only this job's home.
"""

from __future__ import annotations

import json
import re
import secrets
from typing import Any

from bin.lib.seat_names import known_answer, said_before
from document_deliverables.support.seat_errors import BROKER_NOT_UP, SENTINEL, SeatUnreachable, unanswered_call

#: The hand-over ops that only read the seat: asked again on a dropped connection (seat_calls ``READS``).
HANDED_READS = frozenset({"handover_row", "handover_mail", "cases"})
_ID = re.compile(r"^[0-9A-HJKMNP-TV-Z]{26}$")
_CODE = re.compile(r"^[a-z][a-z0-9_]{1,60}$")
#: One preference's call (``op_handover_prefer``): the delivery went before it, so it never waits the seat's 900 s.
PREFER_TIMEOUT_S = 120


class HandedOps:
    """Mixed into RealSeat: uses its ``_root``, ``_payload``, ``_placed``, ``broker_env`` and ``layout``."""

    layout: dict[str, str]

    def _handed(self, *args: str, timeout_s: int | None = None) -> dict[str, Any]:
        argv = ["env", self.broker_env(), self.layout["TASKS_PYTHON"], "-m", "tasks.handover_seat", *args]  # type: ignore[attr-defined]
        bound = {"timeout_s": timeout_s} if timeout_s else {}
        done = self._root(argv, **bound)  # type: ignore[attr-defined]
        if unanswered_call(done, SENTINEL.encode()):  # tasks.handover_seat prints it on every answer, a refusal too
            raise SeatUnreachable(f"no {args[0]} answer from the seat")
        try:
            got: dict[str, Any] = self._payload(done.stdout)  # type: ignore[attr-defined]
        except ValueError as exc:
            raise SeatUnreachable("no answer from the seat") from exc
        if got.get("error") == BROKER_NOT_UP:  # the seat is up, its broker not yet: nothing reached the broker
            raise SeatUnreachable(f"no {args[0]} answer from the broker")
        return got

    def op_handover_row(self, owed_id: str) -> dict[str, Any]:
        if not _ID.match(owed_id):
            return {"ok": False, "error": "bad_id"}
        return known_answer(self._handed("row", owed_id))

    def op_handover_mail(self, owed_id: str) -> dict[str, Any]:
        """The request email and its thread up to the claim, by id: text into this job's home only."""
        if not _ID.match(owed_id):
            return {"ok": False, "error": "bad_id"}
        return self._handed("mail", owed_id)

    def op_handover_answered(self, owed_id: str, reclaim: bool = False) -> dict[str, Any]:
        """Whether a reply went out in the row's thread after its claim; with ``reclaim``, the claim moved to now."""
        if not _ID.match(owed_id):
            return {"ok": False, "error": "bad_id"}
        return self._handed("answered", owed_id, *(["reclaim"] if reclaim else []))

    def op_handover_stage(self, owed_id: str) -> dict[str, Any]:
        """The row marked staged for SMD's check on the seat (its longer deadline): nothing filed or sent."""
        if not _ID.match(owed_id):
            return {"ok": False, "error": "bad_id"}
        return self._handed("stage", owed_id)

    def op_handover_end(self, owed_id: str, code: str) -> dict[str, Any]:
        if not _ID.match(owed_id) or not _CODE.match(code):
            return {"ok": False, "error": "bad_id"}
        return self._handed("end", owed_id, code)

    def _placed_call(
        self, verb: str, name: str, record: dict[str, Any], timeout_s: int | None = None
    ) -> dict[str, Any]:
        path = f"/tmp/workrunner-handover-{name}.json"
        bound = {"timeout_s": timeout_s} if timeout_s else {}
        with self._placed(path, json.dumps(said_before(record)).encode(), **bound) as placed:  # type: ignore[attr-defined]
            if not placed:
                return {"ok": False, "error": "record_not_placed"}
            return self._handed(verb, path, timeout_s=timeout_s)

    def op_handover_deliver(self, record: dict[str, Any]) -> dict[str, Any]:
        owed = str(record.get("owed_id") or "")
        if not _ID.match(owed):
            return {"ok": False, "error": "bad_id"}
        return self._placed_call("deliver", owed, record)

    def op_handover_correct(self, owed_id: str, files: list[dict[str, Any]]) -> dict[str, Any]:
        """``{"ok", "recorded"}``: ``files`` ``{file_id, bytes, sha256}`` as they are on the matter now."""
        if not _ID.match(owed_id):
            return {"ok": False, "error": "bad_id"}
        return self._placed_call("correct", f"correct-{owed_id}", {"owed_id": owed_id, "files": files})

    def op_handover_matter(self, owed_id: str, number: str, id: str) -> dict[str, Any]:
        """The matter a lead found for a row with none (lead_seat ``set_matter``): the seat matches the number to
        the id itself and refuses any other (``tasks.handover_seat matter``); the seat's own keys."""
        if not _ID.match(owed_id):
            return {"ok": False, "error": "bad_id"}
        return self._placed_call("matter", f"matter-{owed_id}", {"owed_id": owed_id, "number": number, "id": id})

    def op_cases(self, words: str) -> dict[str, Any]:
        """``{"ok", "matters": [{"number", "id", "title", "caption", "status"}]}`` for the words (row_tools ``cases``)."""
        from document_deliverables.support.seat_scripts import CASES_SCRIPT

        words = " ".join(str(words).split())
        if not words or len(words) > 120:
            return {"ok": False, "error": "bad_words"}
        return self._connector(CASES_SCRIPT, words)  # type: ignore[attr-defined]

    def op_attorney_of(self, email: str) -> dict[str, Any]:
        """``{"ok", "attorney"}``: the roster's attorney for the email, "" for nobody (result_preferences). A roster
        not installed or not usable cannot say who is an attorney: ``roster_missing`` / ``roster_unusable``, never
        "" (a real attorney's rule would read as a paralegal's). Asked once, under :data:`PREFER_TIMEOUT_S`: the
        delivery went before it, and an unanswered one is asked again at a later delivery."""
        from tasks.attorneys import roster  # pyright: ignore[reportMissingImports] - the task runner, stdlib only

        from document_deliverables.support import firm_rules

        data = self._read_file(firm_rules.roster_path(), timeout_s=PREFER_TIMEOUT_S)  # type: ignore[attr-defined]
        if not data or not data.strip():
            return {"ok": False, "error": "roster_missing"}
        try:
            found = roster.parse(data.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            found = None
        if found is None or found.status != roster.OK:
            return {"ok": False, "error": "roster_unusable"}
        person = found.by_email(str(email or "").strip().lower())
        return {"ok": True, "attorney": person.name if person is not None else ""}

    def op_handover_prefer(
        self, owed_id: str, quote: str | list[str], kind: str, signer: str, about: str = "wording"
    ) -> dict[str, Any]:
        """One preference of the lead's, for the seat to check is the signer's own and keep (handover_finish),
        under :data:`PREFER_TIMEOUT_S`: nothing waits on it, and one not answered is asked again later."""
        if not _ID.match(owed_id):
            return {"ok": False, "error": "bad_id"}
        record = {"owed_id": owed_id, "quote": quote, "kind": kind, "signer": signer, "about": about}
        name = f"prefer-{owed_id}-{secrets.token_hex(4)}"
        return self._placed_call("prefer", name, record, timeout_s=PREFER_TIMEOUT_S)

    def op_handover_stop_open(self, record: dict[str, Any]) -> dict[str, Any]:
        task = str(record.get("task_id") or "")
        if not _ID.match(task):
            return {"ok": False, "error": "bad_id"}
        return self._placed_call("stop-open", task, record)


__all__ = ["HANDED_READS", "HandedOps"]
