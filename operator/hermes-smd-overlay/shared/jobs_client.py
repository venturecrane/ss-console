"""Overlay client for the chronology-package job seam (routine 11, ss#2614).

Twin of :class:`shared.job_ledger_client.BrokerJobClient`: a thin transport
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


class JobsBrokerError(RuntimeError):
    """A jobs broker request failed (broker unreachable, refused, or malformed)."""


class JobsBrokerClient:
    def __init__(
        self, *, socket_path: str | None = None, timeout: float = _DEFAULT_TIMEOUT_SECONDS
    ) -> None:
        self._socket_path = socket_path or os.environ.get(SOCKET_ENV, "")
        self._timeout = timeout
        if not self._socket_path:
            raise JobsBrokerError(f"{SOCKET_ENV} is unset; cannot reach the broker")

    def submit(self, envelope: dict[str, Any]) -> dict[str, Any]:
        """Returns the broker's answer: ``accepted`` with a ``job_id`` and the
        allowance remainder, or ``accepted: False`` with a prose ``reason``."""
        return self._request({"action": "medchron_job_submit", "envelope": envelope})

    def status(self, job_id: str | None = None, matter_id: str | None = None) -> dict[str, Any]:
        """One job by id, or a MATTER's cumulative delivered coverage, or the
        recent list when neither is given.

        Each key is added only when truthy, so a call that passes neither sends
        exactly the payload it always sent. The broker refuses both at once
        rather than preferring one silently.
        """
        payload: dict[str, Any] = {"action": "medchron_job_status"}
        if job_id:
            payload["job_id"] = job_id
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

    # -- the demand job (ss-console operator/workspace_broker/demand_verbs.py) --
    def demand_submit(self, envelope: dict[str, Any]) -> dict[str, Any]:
        """``accepted`` with a ``job_id``, or ``accepted: False`` with a ``reason``."""
        return self._request({"action": "demand_job_submit", "envelope": envelope})

    def demand_status(self, job_id: str | None = None) -> dict[str, Any]:
        payload: dict[str, Any] = {"action": "demand_job_status"}
        if job_id:
            payload["job_id"] = job_id
        return self._request(payload)

    def demand_allowance(self) -> dict[str, Any]:
        return self._request({"action": "demand_allowance"})

    # -- the drafting job (ss-console operator/workspace_broker/drafting_verbs.py) --
    def drafting_submit(self, envelope: dict[str, Any]) -> dict[str, Any]:
        """``accepted`` with a ``job_id``, or ``accepted: False`` with a ``reason``."""
        return self._request({"action": "drafting_job_submit", "envelope": envelope})

    def drafting_add_to_request(self, **fields: Any) -> dict[str, Any]:
        """A requester's later words for a running job. ``result`` says what happened."""
        return self._request({"action": "drafting_job_add_to_request", **fields})

    def drafting_status(self, job_id: str | None = None) -> dict[str, Any]:
        payload: dict[str, Any] = {"action": "drafting_job_status"}
        if job_id:
            payload["job_id"] = job_id
        return self._request(payload)

    def drafting_allowance(self) -> dict[str, Any]:
        return self._request({"action": "drafting_allowance"})

    def library_setup_submit(self, envelope: dict[str, Any]) -> dict[str, Any]:
        """A "set up our ..." job (ss-console library_setup_verbs.py): ``accepted``
        with a ``job_id`` and ``live``, or ``accepted: False`` with a ``reason``."""
        return self._request({"action": "library_setup_submit", "envelope": envelope})

    def library_setup_choose(self, envelope: dict[str, Any]) -> dict[str, Any]:
        """The administrator's choice from a list (ss-console library_setup_choose.py)."""
        return self._request({"action": "library_setup_choose", "envelope": envelope})

    # -- the litigation status job (ss-console operator/workspace_broker/litigation_verbs.py) --
    def litigation_submit(self, envelope: dict[str, Any]) -> dict[str, Any]:
        """``accepted`` with a ``job_id``, or ``accepted: False`` with a ``reason``."""
        return self._request({"action": "litigation_job_submit", "envelope": envelope})

    def litigation_status(self, job_id: str) -> dict[str, Any]:
        """One job's state, stage and counts (never matter facts)."""
        return self._request({"action": "litigation_job_status", "job_id": job_id})

    # -- the Case File Manager (ss-console operator/workspace_broker/casefile_verbs.py) --
    def casefile_submit(self, envelope: dict[str, Any]) -> dict[str, Any]:
        """``accepted`` with a ``job_id``, or ``accepted: False`` with a ``reason``."""
        return self._request({"action": "casefile_job_submit", "envelope": envelope})

    def casefile_status(self, job_id: str) -> dict[str, Any]:
        """One job's state, stage and counts (never matter facts)."""
        return self._request({"action": "casefile_job_status", "job_id": job_id})

    def casefile_apply(
        self,
        thread_ref: str,
        approver: str,
        message_ref: str,
        request_text: str,
        numbers: list[int],
    ) -> dict[str, Any]:
        """Queue the apply of the lines this reply named (``numbers``) and
        approved on ``thread_ref``; the broker builds the set. Called by the casework reply path, never a turn's tool.

        Carries the seat's Smokeball token age (``connector_check.token_ages``,
        the heartbeat's own reader; None when unknown): the broker holds an
        apply when the connection is about to lapse (``casefile_schedule``)."""
        from shared.connector_check import token_ages

        try:
            age = token_ages().get("smokeball")
        except Exception:  # noqa: BLE001 - unknown is refused by the broker, never guessed
            age = None
        return self._request(
            {
                "action": "casefile_apply_submit",
                "thread_ref": thread_ref,
                "approver": approver,
                "message_ref": message_ref,
                "request_text": request_text,
                "numbers": list(numbers),
                "smokeball_token_age_seconds": age,
            }
        )

    # -- a matter-records request (ss-console operator/workspace_broker/records_verbs.py) --
    def records_submit(self, envelope: dict[str, Any]) -> dict[str, Any]:
        """``accepted`` with a ``job_id`` and the ``ack`` sentence to relay, or
        ``accepted: False`` with a ``reason`` (``already_queued`` /
        ``already_done`` when this email already has a job)."""
        return self._request({"action": "records_job_submit", "envelope": envelope})

    # -- the negotiation watch (ss-console operator/workspace_broker/negotiation_verbs.py) --
    def negotiation_status(self, job_id: str) -> dict[str, Any]:
        """A notice's composed message and subject, or a job's state and counts."""
        return self._request({"action": "negotiation_job_status", "job_id": job_id})

    # -- an SMD note (ss-console operator/workspace_broker/note_verbs.py) --
    def note_status(self, job_id: str) -> dict[str, Any]:
        """A note job's state and the text SMD recorded, to be sent word for word."""
        return self._request({"action": "note_job_status", "job_id": job_id})

    # -- the turn's thread (ss-console operator/workspace_broker/thread_recent.py) --
    def thread_recent(self, graph_message_id: str) -> dict[str, Any]:
        """What this mailbox sent in the thread of the turn's own email, and the
        drafting files delivered for it: times, previews and file names."""
        return self._request({"action": "thread_recent", "graph_message_id": graph_message_id})

    def list_all(self) -> list[dict[str, Any]]:
        return list(self._request({"action": "medchron_job_list"}).get("jobs") or [])

    def records_list(self) -> list[dict[str, Any]]:
        """The records lane's jobs not yet ended (``records_job_list``): ids, states, times, and a reason only
        where it is the lane's own bookkeeping (a lane note, a take). Never a requester, matter or request."""
        return list(self._request({"action": "records_job_list"}).get("jobs") or [])

    def list_with_credits(self) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """The jobs and SMD's page credits (2026-10-29) from one read, so the
        console's cycle figure subtracts the same credits the seat does."""
        resp = self._request({"action": "medchron_job_list"})
        return list(resp.get("jobs") or []), list(resp.get("credits") or [])

    # -- the help review (ss-console operator/workspace_broker/help_signals.py) --
    def help_job_signals(self, days: int = 7) -> dict[str, Any]:
        """Held and failed jobs in the window: lane, state, hold class and
        request ref per row, never matter content. Raises when the broker or
        the ledger cannot answer, so "could not look" never reads as "none"."""
        return self._request({"action": "help_job_signals", "days": days})

    def _request(self, payload: dict[str, Any]) -> dict[str, Any]:
        encoded = broker_socket.encode(payload, sort_keys=True, separators=(",", ":"))
        try:
            buf = broker_socket.send_frame(self._socket_path, encoded, timeout=self._timeout)
        except OSError as exc:
            raise JobsBrokerError(f"broker socket error: {exc}") from exc
        try:
            resp = json.loads(bytes(buf).decode("utf-8") or "{}")
        except ValueError as exc:
            raise JobsBrokerError("broker returned malformed JSON") from exc
        if not isinstance(resp, dict) or resp.get("ok") is not True:
            err = resp.get("error") if isinstance(resp, dict) else "unknown"
            msg = resp.get("message") if isinstance(resp, dict) else ""
            raise JobsBrokerError(f"broker refused: {err}: {msg}")
        return resp
