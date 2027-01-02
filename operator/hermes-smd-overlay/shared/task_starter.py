"""A scheduled task starter: one submit to the broker, one recorded outcome, never a wake.

``litigation-status`` and ``negotiation-watch`` are the same starter: each asks
the broker to queue its scheduled task, records what the broker said as one
SUPPRESSED_WAKE row, and prints a verdict that wakes no turn. Each ``pre_run.py``
says what is its own (the submit verb, the word for a queued task, and the
refusals it can be given) and calls :func:`start`.

Imported, not stamped: the gateway's own interpreter runs every ``pre_run.py``,
and this package is installed in it.

The broker fills the requester, refuses unless the cron row is live, and queues
at most one task per slot, so a second run in the same slot queues nothing.
"""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Sequence

from shared import broker_socket

#: A submit writes the task before it answers, so it may take longer than a heartbeat.
TIMEOUT_SECONDS = 20


def ask_broker(request: dict) -> dict:
    """One request on the broker's socket; the parsed answer, or raises."""
    path = (
        os.environ.get("SMD_WORKSPACE_BROKER_SOCKET")
        or os.environ.get("SMD_AUDIT_BROKER_SOCKET")
        or ""
    )
    if not path:
        raise RuntimeError("no broker socket in this environment")
    answer = json.loads(
        broker_socket.request(path, request, timeout=TIMEOUT_SECONDS).decode("utf-8")
    )
    if not isinstance(answer, dict):
        raise RuntimeError("the broker's answer is not an object")
    return answer


def record(skill: str, status: str, extra: dict) -> bool:
    """The run's outcome as one SUPPRESSED_WAKE row. True only on ack."""
    metadata = {
        "decision_basis": status,
        "platform": "cron-pre-run",
        "customer": os.environ.get("CUSTOMER_SLUG", ""),
    }
    metadata.update(extra)
    row = {
        "action_type": "SUPPRESSED_WAKE",
        "actor": "agent",
        "actor_role": "agent",
        "skill_name": skill,
        "metadata": json.dumps(metadata, sort_keys=True, separators=(",", ":")),
    }
    try:
        return ask_broker({"action": "suppressed_wake_append", "row": row}).get("ok") is True
    except Exception:  # noqa: BLE001 - a heartbeat failure is reported by the caller, never raised
        return False


def reason_code(reason: str, codes: Sequence[tuple[str, str]]) -> str:
    """A short, content-free label for a refusal: the first ``(words, code)``
    whose words are in the broker's sentence, so the order of ``codes`` matters."""
    text = reason.lower()
    return next((code for words, code in codes if words in text), "refused")


def start(skill: str, *, verb: str, queued: str, refusals: Sequence[tuple[str, str]]) -> int:
    """Submit the scheduled task, record the outcome, print the verdict. Always 0."""
    try:
        answer = ask_broker({"action": verb, "envelope": {"trigger": "scheduled"}})
    except Exception as exc:  # noqa: BLE001 - an unreachable broker is a recorded verdict
        status = "broker_unreachable"
        if not record(skill, status, {"error": type(exc).__name__}):
            sys.stderr.write(
                "[pre_run] " + skill + ": broker unreachable; heartbeat not recorded\n"
            )
        print(json.dumps({"wakeAgent": False, "status": status}, sort_keys=True))
        return 0
    if answer.get("ok") is True and answer.get("accepted") is True:
        status, extra = queued, {"task_id": str(answer.get("task_id") or "")}
    elif answer.get("ok") is True:
        status = reason_code(str(answer.get("reason") or ""), refusals)
        extra = {"task_id": str(answer.get("task_id") or "")} if answer.get("task_id") else {}
    else:
        status, extra = "broker_error", {}
    if not record(skill, status, extra):
        sys.stderr.write("[pre_run] " + skill + ": " + status + "; heartbeat not recorded\n")
    print(json.dumps({"wakeAgent": False, "status": status, **extra}, sort_keys=True))
    return 0
