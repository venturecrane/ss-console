"""The daemon's broker client: one JSON line over the broker's unix socket per
request. Split out of ``daemon.py`` so the chronology daemon and the demand kind of work
(``demand_work_kind.py``) speak through one client."""

from __future__ import annotations

import json
from typing import Any
from tasks import broker_socket


class BrokerError(RuntimeError):
    pass


class BrokerUnanswered(BrokerError):
    """The broker did not answer: no connection, no reply in time, or a reply that ended before its closing
    newline and could not be read. Never a refusal or a whole reply, however wrong. A read may be asked again;
    a write may have landed."""


class BrokerClient:
    """The two verbs the daemon speaks: status (does the row exist) and record."""

    def __init__(self, socket_path: str, timeout: float = 5.0) -> None:
        self.socket_path, self.timeout = socket_path, timeout

    def _request(self, payload: dict[str, Any]) -> dict[str, Any]:
        encoded = broker_socket.encode(payload, sort_keys=True, separators=(",", ":"))
        try:
            buf = broker_socket.send_frame(self.socket_path, encoded, timeout=self.timeout)
        except OSError as exc:
            raise BrokerUnanswered(f"broker socket: {exc}") from exc
        try:
            resp = json.loads(bytes(buf).decode() or "{}")
        except ValueError as exc:
            whole = buf.endswith(b"\n")
            raise (BrokerError if whole else BrokerUnanswered)("broker returned no JSON") from exc
        if resp.get("ok") is not True:  # nothing at all is the broker closing on us, in the words callers read already
            raise (BrokerError if buf else BrokerUnanswered)(
                f"broker refused: {resp.get('error')}: {resp.get('message')}"
            )
        return resp

    def status(self, task_id: str) -> dict[str, Any] | None:
        return self._request({"action": "medchron_task_status", "task_id": task_id}).get("job")

    def record(self, task_id: str, state: str, fields: dict[str, Any]) -> dict[str, Any]:
        return self._request({"action": "medchron_task_record", "task_id": task_id, "state": state, "fields": fields})

    def handed_sweep(self) -> dict[str, Any]:
        """End the handed rows past their deadline (the broker's ``handed_sweep``, root only)."""
        return self._request({"action": "handed_sweep"})

    def allowance(self, exclude_task_id: str | None = None) -> dict[str, Any]:
        """The month's page allowance and spend as the broker counts them now.
        `exclude_job_id` leaves THIS task's own row out, so a resume does not
        meter a run against the cents it already recorded."""
        req: dict[str, Any] = {"action": "medchron_allowance"}
        if exclude_task_id:
            req["exclude_task_id"] = exclude_task_id
        return self._request(req)
