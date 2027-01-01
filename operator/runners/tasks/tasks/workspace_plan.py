"""The seat tells the firm's workspace what a task is to work from, for any kind: read only, one JSON line.

Each kind of work binds this once (a ``Reader``), and its command line is the same everywhere:

    python -m tasks.<kind>.plan_by_workspace <task_id> --by workrunner

Root only, on the seat, with the tasks venv's python. It writes nothing anywhere: no ledger row, no daemon
state, no kind state. It answers for a task still waiting (a hold-and-check run reads one before anything
is taken) or one the workspace holds, never one the seat's own route runs or one already ended.

EXIT: 0 and the plan as one JSON line; 2 refused (``{"ok": false, "refused": ..., "code": ...}``: SMD looks);
3 a read of the seat failed for now, or its broker did not answer (``"retry": true``), and the same command
again goes on.

A refusal carries a fixed ``code`` and nothing else (no word of the refusal, the request or the matter crosses
to the workspace), so the workspace ends the task with its reason. Every code is in ONE closed registry
(records_contract/plan_refusals.py ``CODES``), which the workspace reads by too: the shared gate's
(``bad_by``, ``no_lane``, ``no_job``, ``not_waiting`` (ended, or the seat's own route runs it),
``no_envelope``), or the kind read's own, given where it is raised (``PlanRefused``: negotiation
``seed_unusable``, ...). An error no read raises on purpose is ``error_broker`` (the broker answered, badly
or with a no), ``error_os`` or
``error_value``, and a bare ``Refused`` that reached here without a code is ``unlabelled``: our fault to label,
never a kind's "no". WHY: every kind read's own refusal ended ``refused`` alike, so a replayed records request
that ended ``plan_refused:refused`` could not be told a correct refusal from our fault (2026-12-14).
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from records_contract import plan_refusals

from . import workspace_take, workspace_write
from .broker_client import BrokerError, BrokerUnanswered
from .hand_delivery import Refused

DONE, REFUSED, RETRY = 0, 2, 3
#: The shared gate's refusals, every kind's alike (in the registry).
SHARED = plan_refusals.SHARED
#: A bare ``Refused`` that reached a plan read's answer with no code: a raise site left unlabelled.
UNLABELLED = plan_refusals.UNLABELLED


class PlanRefused(Refused):
    """A plan read's refusal with its fixed reason ``code``, given where it is raised: one of the registry's
    (records_contract/plan_refusals.py ``CODES``), never one built from data. The message stays on the seat:
    only the code is printed."""

    def __init__(self, code: str, message: str) -> None:
        if code not in plan_refusals.CODES:
            raise TypeError(f"a plan refusal's code must be in records_contract.plan_refusals.CODES: {code!r}")
        super().__init__(message)
        self.code = code


def code_of(exc: BaseException) -> str:
    """A refusal's fixed code, from the registry alone: its own; else ``unlabelled`` (a bare ``Refused``); else
    the kind of an error no read raises on purpose (broker, OS, value)."""
    if isinstance(exc, PlanRefused):
        return plan_refusals.known(exc.code)
    if isinstance(exc, Refused):
        return UNLABELLED
    if isinstance(exc, BrokerError):
        return "error_broker"
    if isinstance(exc, OSError):
        return "error_os"
    if isinstance(exc, ValueError):
        return "error_value"
    return UNLABELLED


def refusal_line(exc: BaseException) -> str:
    """The one line a refused plan read prints: its code alone, never its words (they may carry the request's
    or the matter's, and this line crosses to the workspace)."""
    code = code_of(exc)
    return json.dumps({"ok": False, "refused": code, "code": code})


@dataclass(frozen=True)
class Reader:
    """One kind's plan read: its take binding, and what the kind of work reads for a task."""

    binding: workspace_take.Binding
    #: ``read(lane, job_id, env)``: what the task is to work from (JSON). Raises ``Refused`` or
    #: ``workspace_write.Transient``; writes nothing.
    read: Callable[[Any, str, dict[str, Any]], dict[str, Any]]


def gate(work_kind: Any, task_id: str, r: Reader, by: str, dry: bool = False) -> dict[str, Any]:
    """The task's envelope, when the task is waiting or the workspace holds it; ``dry`` (the workspace's $0 dry
    sitting, which never takes a task and writes nothing): any task of this kind's ledger. Refused otherwise."""
    if by != workspace_write.DOCUMENT_DELIVERABLES:
        raise PlanRefused(
            "bad_by",
            f"only the Document Deliverables System reads this way (--by {workspace_write.DOCUMENT_DELIVERABLES})",
        )
    try:
        workspace_take.row_of(work_kind, task_id, r.binding)
    except Refused as exc:
        raise PlanRefused("no_job", str(exc)) from None
    try:
        if not dry:  # a dry read is of a past request too: any state, read only
            workspace_write.waiting_or_taken(work_kind, task_id, r.binding)
    except Refused as exc:
        raise PlanRefused("not_waiting", str(exc)) from None
    env = workspace_take.envelope(work_kind, task_id)
    if not env:
        raise PlanRefused("no_envelope", f"task {task_id} has no envelope on this seat")
    return env


def run(work_kind: Any, task_id: str, r: Reader, *, by: str, dry: bool = False) -> int:
    """One read, one line. See the module's EXIT."""
    try:
        if work_kind is None:
            raise PlanRefused("no_lane", f"this seat runs no {r.binding.noun} kind of work")
        env = gate(work_kind, task_id, r, by, dry)
        out = r.read(work_kind, task_id, env)
    except (workspace_write.Transient, BrokerUnanswered) as exc:  # a read only, so it is asked again
        # A read that stopped on its own budget says so (``resume`` and what it kept: negotiation plan_budget).
        extra = getattr(exc, "answer", None)
        print(
            json.dumps({**(extra if isinstance(extra, dict) else {}), "ok": False, "retry": True, "reason": str(exc)})
        )
        return RETRY
    except (Refused, OSError, ValueError, BrokerError) as exc:
        print(refusal_line(exc))
        return REFUSED
    print(json.dumps({"ok": True, "task_id": task_id, **out}, sort_keys=True, default=str))
    return DONE


__all__ = [
    "DONE",
    "REFUSED",
    "RETRY",
    "SHARED",
    "UNLABELLED",
    "PlanRefused",
    "Reader",
    "code_of",
    "gate",
    "refusal_line",
    "run",
]
