"""Overlay client for the chronology-package task seam (routine 11, ss#2614).

A thin transport
over the capability broker's Unix socket for the five ``medchron_*`` verbs
the broker exposes (ss-console ``operator/workspace_broker/medchron_verbs.py``).
The broker gates each verb by peer identity (submit: the gateway PID or root;
status and allowance: gateway, agent uid, or root; list: agent uid or root;
record: root only), so an ``execute_code`` child reaching the socket directly
gets a refusal, and the agent can never write a transition itself.

Nothing here carries document content: envelopes in, counts and states out.
"""

from __future__ import annotations

import json
import os
from typing import Any

from shared import broker_socket

SOCKET_ENV = "SMD_WORKSPACE_BROKER_SOCKET"
_DEFAULT_TIMEOUT_SECONDS = 5.0
#: How long a call that saves what someone asked waits. The broker looks the email up in the mailbox and hands the
#: request over before it answers: it took about 23 seconds on 2026-12-29, after this side had stopped listening
#: at 5, so the turn said nothing about a request that was saved. An added direction waits up to 25 s for the runner.
SAVE_SECONDS = 40.0


class TasksBrokerError(RuntimeError):
    """A tasks broker request failed (broker unreachable, refused, or malformed)."""


class TasksBrokerClient:
    def __init__(
        self, *, socket_path: str | None = None, timeout: float = _DEFAULT_TIMEOUT_SECONDS
    ) -> None:
        self._socket_path = socket_path or os.environ.get(SOCKET_ENV, "")
        self._timeout = timeout
        if not self._socket_path:
            raise TasksBrokerError(f"{SOCKET_ENV} is unset; cannot reach the broker")

    def submit(self, envelope: dict[str, Any]) -> dict[str, Any]:
        """Returns the broker's answer: ``accepted`` with a ``job_id`` and the
        allowance remainder, or ``accepted: False`` with a prose ``reason``."""
        return self._save({"action": "medchron_task_submit", "envelope": envelope})

    def status(self, task_id: str | None = None, matter_id: str | None = None) -> dict[str, Any]:
        """One task by id, or a MATTER's cumulative delivered coverage, or the
        recent list when neither is given.

        Each key is added only when truthy, so a call that passes neither sends
        exactly the payload it always sent. The broker refuses both at once
        rather than preferring one silently.
        """
        payload: dict[str, Any] = {"action": "medchron_task_status"}
        if task_id:
            payload["task_id"] = task_id
        if matter_id:
            payload["matter_id"] = matter_id
        return self._request(payload)

    def allowance(self) -> dict[str, Any]:
        return self._request({"action": "medchron_allowance"})

    def update_files(
        self, matter_id: str, client_name: str, listing_ids: list[str]
    ) -> dict[str, Any]:
        """An update's new documents: the listing minus what every delivered
        chronology for this client covered, computed by the broker."""
        return self._request(
            {
                "action": "medchron_update_files",
                "matter_id": matter_id,
                "client_name": client_name,
                "listing_ids": listing_ids,
            }
        )

    # -- the demand task (ss-console operator/workspace_broker/demand_verbs.py) --
    def demand_submit(self, envelope: dict[str, Any]) -> dict[str, Any]:
        """``accepted`` with a ``job_id``, or ``accepted: False`` with a ``reason``."""
        return self._save({"action": "demand_task_submit", "envelope": envelope})

    def demand_status(self, task_id: str | None = None) -> dict[str, Any]:
        payload: dict[str, Any] = {"action": "demand_task_status"}
        if task_id:
            payload["task_id"] = task_id
        return self._request(payload)

    def demand_allowance(self) -> dict[str, Any]:
        return self._request({"action": "demand_allowance"})

    # -- the drafting task (ss-console operator/workspace_broker/drafting_verbs.py) --
    def drafting_submit(self, envelope: dict[str, Any]) -> dict[str, Any]:
        """``accepted`` with a ``job_id``, or ``accepted: False`` with a ``reason``."""
        return self._save({"action": "drafting_task_submit", "envelope": envelope})

    def drafting_add_to_request(self, **fields: Any) -> dict[str, Any]:
        """A requester's later words for a running task. ``result`` says what happened."""
        return self._save({"action": "drafting_task_add_to_request", **fields})

    def drafting_status(self, task_id: str | None = None) -> dict[str, Any]:
        payload: dict[str, Any] = {"action": "drafting_task_status"}
        if task_id:
            payload["task_id"] = task_id
        return self._request(payload)

    def drafting_allowance(self) -> dict[str, Any]:
        return self._request({"action": "drafting_allowance"})

    def library_setup_submit(self, envelope: dict[str, Any]) -> dict[str, Any]:
        """A "set up our ..." task (ss-console library_setup_verbs.py): ``accepted``
        with a ``job_id`` and ``live``, or ``accepted: False`` with a ``reason``."""
        return self._save({"action": "library_setup_submit", "envelope": envelope})

    def library_setup_choose(self, envelope: dict[str, Any]) -> dict[str, Any]:
        """The lists open in this thread, or, with ``answers``, the administrator's choices
        from them recorded (ss-console library_setup_choose.py)."""
        return self._save({"action": "library_setup_choose", "envelope": envelope})

    # -- a firm's drafting cost limit (ss-console operator/workspace_broker/drafting_usage_verbs.py) --
    def drafting_usage(self, action: str, values: dict[str, Any]) -> dict[str, Any]:
        """``drafting_usage_read`` or ``drafting_usage_approve``: the broker answers the email itself.
        ``outcome`` and ``sent``, never a figure."""
        return self._save({"action": action, **values})

    # -- the litigation status task (ss-console operator/workspace_broker/litigation_verbs.py) --
    def litigation_submit(self, envelope: dict[str, Any]) -> dict[str, Any]:
        """``accepted`` with a ``job_id``, or ``accepted: False`` with a ``reason``."""
        return self._save({"action": "litigation_task_submit", "envelope": envelope})

    def staff_reassign(self, action: str, values: dict[str, Any]) -> dict[str, Any]:
        """Moving a colleague's cases (ss-console litigation_moves.py): ``staff_reassign_submit``
        with what was ``asked``, or ``staff_reassign_go`` with the approved ``list``."""
        return self._save({"action": action, **values})

    def litigation_status(self, task_id: str) -> dict[str, Any]:
        """One task's state, stage and counts (never matter facts)."""
        return self._request({"action": "litigation_task_status", "task_id": task_id})

    # -- a matter-records request (ss-console operator/workspace_broker/records_verbs.py) --
    def records_submit(self, envelope: dict[str, Any]) -> dict[str, Any]:
        """``accepted`` with a ``job_id`` and the ``ack`` sentence to relay, or
        ``accepted: False`` with a ``reason`` (``already_queued`` /
        ``already_done`` when this email already has a task)."""
        return self._save({"action": "records_task_submit", "envelope": envelope})

    # -- the negotiation watch (ss-console operator/workspace_broker/negotiation_verbs.py) --
    def negotiation_status(self, task_id: str) -> dict[str, Any]:
        """A notice's composed message and subject, or a task's state and counts."""
        return self._request({"action": "negotiation_task_status", "task_id": task_id})

    # -- the turn's thread (ss-console operator/workspace_broker/thread_recent.py) --
    def thread_recent(self, graph_message_id: str) -> dict[str, Any]:
        """What this mailbox sent in the thread of the turn's own email, and the
        drafting files delivered for it: times, previews and file names."""
        return self._request({"action": "thread_recent", "graph_message_id": graph_message_id})

    def thread_answered(self, graph_message_id: str) -> str:
        """The text of the message of ours that a received email answers, or ``""``."""
        answer = self._request({"action": "thread_answered", "graph_message_id": graph_message_id})
        return str(answer.get("text") or "")

    def thread_answered_ref(self, graph_message_id: str) -> str:
        """The ``dispatch_ref`` of the send a received email names as the one it answers, or ``""``."""
        answer = self._request({"action": "thread_answered", "graph_message_id": graph_message_id})
        return str(answer.get("dispatch_ref") or "")

    def list_all(self) -> list[dict[str, Any]]:
        return list(self._request({"action": "medchron_task_list"}).get("jobs") or [])

    def list_with_credits(self) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """The tasks and SMD's page credits (2026-10-29) from one read, so the
        console's cycle figure subtracts the same credits the seat does."""
        resp = self._request({"action": "medchron_task_list"})
        return list(resp.get("jobs") or []), list(resp.get("credits") or [])

    # -- the help review (ss-console operator/workspace_broker/help_signals.py) --
    def help_task_signals(self, days: int = 7) -> dict[str, Any]:
        """Held and failed tasks in the window: kind of work, state, hold class and
        request ref per row, never matter content. Raises when the broker or
        the ledger cannot answer, so "could not look" never reads as "none"."""
        return self._request({"action": "help_task_signals", "days": days})

    def _save(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._request(payload, wait=max(self._timeout, SAVE_SECONDS))

    def _request(self, payload: dict[str, Any], wait: float | None = None) -> dict[str, Any]:
        encoded = broker_socket.encode(payload, sort_keys=True, separators=(",", ":"))
        try:
            buf = broker_socket.send_frame(
                self._socket_path, encoded, timeout=wait or self._timeout
            )
        except OSError as exc:
            raise TasksBrokerError(f"broker socket error: {exc}") from exc
        try:
            resp = json.loads(bytes(buf).decode("utf-8") or "{}")
        except ValueError as exc:
            raise TasksBrokerError("broker returned malformed JSON") from exc
        if not isinstance(resp, dict) or resp.get("ok") is not True:
            err = resp.get("error") if isinstance(resp, dict) else "unknown"
            msg = resp.get("message") if isinstance(resp, dict) else ""
            raise TasksBrokerError(f"broker refused: {err}: {msg}")
        return resp
