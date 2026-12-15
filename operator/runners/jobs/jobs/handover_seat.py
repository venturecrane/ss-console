"""Root's half of a hand-over on the seat, called by the firm's workspace over the seat's own ssh.

    python -m jobs.handover_seat row <owed id>
    python -m jobs.handover_seat mail <owed id>
    python -m jobs.handover_seat deliver <request.json>
    python -m jobs.handover_seat end <owed id> <could-not code>
    python -m jobs.handover_seat stage <owed id>
    python -m jobs.handover_seat stop-open <request.json>
    python -m jobs.handover_seat answers <request email's Message-ID> <ISO time asked>
    python -m jobs.handover_seat answer-file <Graph message id> <attachment id>
    python -m jobs.handover_seat request <request email's Message-ID or Graph id>

Root only, with the broker's socket in the daemon's own variable (``daemon.SOCKET_ENV``; the workspace's ``seat_calls`` names it from the seat's
layout). Each subcommand is one broker verb of
``workspace_broker/handover_return.py``:

* ``row``: the open hand-over row the workspace works from (``handover_row``);
* ``mail``: the request email and its thread up to the claim, read by id from the Operator's mailbox
  (``handover_mail``); text, for the workspace's job home only;
* ``deliver``: ``{"owed_id", "form", "files", "answer"}``: the delivery recorded and the row closed
  (``handover_deliver``), then the Operator's one reply sent in code by the broker itself
  (``job_note_send``, kind ``handover_job``): no model, no gateway turn, once per hand-over. A row
  already delivered still asks for its reply, which answers ``already_sent`` when it went;
* ``end``: the row ended could-not with one code of the closed list, back to SMD, paged (``handover_end``);
* ``stage``: the row staged for SMD's check, its deadline moved to the staged one (``handover_stage``);
* ``stop-open``: row g, ``{"job_id", "kind", "stop_code", "request_ref", "matter_number", "handover"}``
  (``handover_stop_open``).
* ``answers``: every message received in a job's request thread after its one fixed question was asked,
  for the firm's workspace to read the firm's answer from (``firm_answer_thread``,
  ``workspace_broker/firm_answer.py``); text, for the workspace's job home only;
* ``answer-file``: one file attached to such a message, base64 (``firm_answer_file``).

Prints one line, ``@@SEAT@@<json>``, and exits 0 when the broker answered: ids and codes only, but for ``answers``
and ``answer-file``, whose text and bytes go to the workspace job home that asked for them.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any, Callable

from .broker_client import BrokerClient, BrokerError
from .daemon import SOCKET_ENV

SENTINEL = "@@SEAT@@"


def _deliver(request: Callable[[dict[str, Any]], dict[str, Any]], args: dict[str, Any]) -> dict[str, Any]:
    keys = ("owed_id", "form", "files", "answer")
    got = request({"action": "handover_deliver", **{k: args.get(k) for k in keys}})
    if not got.get("ok"):
        return {"ok": False, "error": str(got.get("error") or "refused")}
    sent = request({"action": "job_note_send", "kind": "handover_job", "job_id": str(args.get("owed_id") or "")})
    return {
        "ok": True,
        "delivered": got.get("delivered") is True,
        "already": got.get("code") == "already_delivered",
        "reply": str(sent.get("outcome") or "unknown"),
    }


#: A ``since`` no message is received after: the thread read gives the request email's words and no message.
NEVER = "9999-12-31T23:59:59Z"


def run(argv: list[str], request: Callable[[dict[str, Any]], dict[str, Any]]) -> dict[str, Any]:
    """One subcommand against the broker's ``request``; the answer printed."""
    if len(argv) == 2 and argv[0] == "row":
        return request({"action": "handover_row", "owed_id": argv[1]})
    if len(argv) == 2 and argv[0] == "stage":
        return request({"action": "handover_stage", "owed_id": argv[1]})
    if len(argv) == 2 and argv[0] == "mail":
        return request({"action": "handover_mail", "owed_id": argv[1]})
    if len(argv) == 3 and argv[0] == "answers":
        return request({"action": "firm_answer_thread", "request_ref": argv[1], "since": argv[2]})
    if len(argv) == 2 and argv[0] == "request":
        # The request email's own words (a replay's envelope rebuild): no thread message is after this time.
        return request({"action": "firm_answer_thread", "request_ref": argv[1], "since": NEVER, "with_request": True})
    if len(argv) == 3 and argv[0] == "answer-file":
        return request({"action": "firm_answer_file", "graph_message_id": argv[1], "attachment_id": argv[2]})
    if len(argv) == 3 and argv[0] == "end":
        return request({"action": "handover_end", "owed_id": argv[1], "code": argv[2]})
    if len(argv) == 2 and argv[0] in ("deliver", "stop-open"):
        args = json.loads(Path(argv[1]).read_text(encoding="utf-8"))
        if not isinstance(args, dict):
            return {"ok": False, "error": "not_an_object"}
        if argv[0] == "deliver":
            return _deliver(request, args)
        return request({"action": "handover_stop_open", **args})
    return {"ok": False, "error": "usage"}


def main(argv: list[str] | None = None, *, euid: Callable[[], int] = os.geteuid) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if euid() != 0:
        print(SENTINEL + json.dumps({"ok": False, "error": "not_root"}))
        return 2
    socket_path = os.environ.get(SOCKET_ENV, "").strip()
    if not socket_path:
        print(SENTINEL + json.dumps({"ok": False, "error": "no_broker_socket"}))
        return 2
    client = BrokerClient(socket_path, timeout=120.0)

    def request(payload: dict[str, Any]) -> dict[str, Any]:
        try:
            return client._request(payload)
        except BrokerError as exc:
            said = str(exc)
            if not said.startswith("broker refused: "):
                return {"ok": False, "error": "broker_unreachable"}
            code = said[len("broker refused: ") :].split(":", 1)[0].strip()
            return {"ok": False, "error": code if code.replace("_", "").isalnum() else "broker_refused"}

    try:
        out = run(argv, request)
    except (OSError, ValueError) as exc:
        out = {"ok": False, "error": type(exc).__name__}
    print(SENTINEL + json.dumps(out, sort_keys=True))
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
