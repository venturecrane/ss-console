"""The seat tells the firm's workspace what a job is to work from, for any lane: read only, one JSON line.

Each lane binds this once (a ``Reader``), and its command line is the same everywhere:

    python -m jobs.<lane>.plan_by_workspace <job_id> --by workrunner

Root only, on the seat, with the jobs venv's python. It writes nothing anywhere: no ledger row, no daemon
state, no lane state. It answers for a job still waiting (a hold-and-check run reads one before anything
is taken) or one the work runner holds, never one the seat's own route runs or one already ended.

EXIT: 0 and the plan as one JSON line; 2 refused (``{"ok": false, "refused": ..., "code": ...}``: SMD looks);
3 a read of the seat failed for now (``"retry": true``), and the same command again goes on.

A refusal carries a fixed ``code`` (``CODES``), so the workspace ends the job with the reason and never
needs the words: ``bad_by``, ``no_lane``, ``no_job``, ``not_waiting`` (ended, or the seat's own route runs
it), ``no_envelope``, else ``refused`` (the lane's own read said no).
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from . import workspace_take, workspace_write
from .broker_client import BrokerError
from .hand_delivery import Refused

DONE, REFUSED, RETRY = 0, 2, 3
#: Why a plan read is refused, as the workspace's ending names it (``plan_refused:<code>``).
CODES = ("bad_by", "no_lane", "no_job", "not_waiting", "no_envelope", "refused")


class PlanRefused(Refused):
    """A refusal with its fixed reason ``code`` (one of ``CODES``)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def code_of(exc: BaseException) -> str:
    """A refusal's fixed code: its own, else ``refused`` (the lane's read, an OS or broker error)."""
    code = getattr(exc, "code", None)
    return code if code in CODES else "refused"


@dataclass(frozen=True)
class Reader:
    """One lane's plan read: its take binding, and what the lane reads for a job."""

    binding: workspace_take.Binding
    #: ``read(lane, job_id, env)``: what the job is to work from (JSON). Raises ``Refused`` or
    #: ``workspace_write.Transient``; writes nothing.
    read: Callable[[Any, str, dict[str, Any]], dict[str, Any]]


def gate(
    lane: Any, job_id: str, r: Reader, by: str, dry: bool = False, envelope: dict[str, Any] | None = None
) -> dict[str, Any]:
    """The job's envelope, when the job is waiting or the work runner holds it; ``dry`` (the workspace's $0 dry
    sitting, which never takes a job and writes nothing): any job of this lane's ledger, and ``envelope`` the one
    the workspace rebuilt from that job's own ledger row when the seat keeps none (a delivered job's is wiped).
    Refused otherwise."""
    if by != workspace_write.WORKRUNNER:
        raise PlanRefused("bad_by", f"only the work runner reads this way (--by {workspace_write.WORKRUNNER})")
    try:
        workspace_take.row_of(lane, job_id, r.binding)
    except Refused as exc:
        raise PlanRefused("no_job", str(exc)) from None
    try:
        if not dry:  # a dry read is of a past request too: any state, read only
            workspace_write.waiting_or_taken(lane, job_id, r.binding)
    except Refused as exc:
        raise PlanRefused("not_waiting", str(exc)) from None
    env = envelope if dry and envelope else workspace_take.envelope(lane, job_id)
    if not env:
        raise PlanRefused("no_envelope", f"job {job_id} has no envelope on this seat")
    return env


def run(
    lane: Any, job_id: str, r: Reader, *, by: str, dry: bool = False, envelope: dict[str, Any] | None = None
) -> int:
    """One read, one line. See the module's EXIT."""
    try:
        if lane is None:
            raise PlanRefused("no_lane", f"this seat runs no {r.binding.noun} lane")
        env = gate(lane, job_id, r, by, dry, envelope)
        out = r.read(lane, job_id, env)
    except workspace_write.Transient as exc:
        print(json.dumps({"ok": False, "retry": True, "reason": str(exc)}))
        return RETRY
    except (Refused, OSError, ValueError, BrokerError) as exc:
        print(json.dumps({"ok": False, "refused": str(exc), "code": code_of(exc)}))
        return REFUSED
    print(json.dumps({"ok": True, "job_id": job_id, **out}, sort_keys=True, default=str))
    return DONE


def main(argv: list[str] | None, r: Reader, build_lane: Callable[[], Any], prog: str, description: str) -> int:
    """A lane's command line: its daemon environment read, its lane built, one plan printed."""
    ap = argparse.ArgumentParser(prog=prog, description=description)
    ap.add_argument("job_id")
    ap.add_argument("--by", required=True, help=f"'{workspace_write.WORKRUNNER}': the work runner")
    ap.add_argument("--dry", action="store_true", help="a dry sitting's read: any job of the lane, never taken")
    ap.add_argument(
        "--envelope-stdin",
        action="store_true",
        help="with --dry: the envelope a replay rebuilt from the job's own ledger row, one JSON object on stdin "
        "(never a file: the request's words touch no disk on the seat)",
    )
    a = ap.parse_args(argv)
    envelope = None
    if a.envelope_stdin:
        if not a.dry:
            ap.error("--envelope-stdin is a dry read's only")
        try:
            envelope = json.loads(sys.stdin.read())
        except ValueError:
            envelope = None
        if not isinstance(envelope, dict):
            ap.error("--envelope-stdin must be one JSON object")
    workspace_take.daemon_env(r.binding)
    return run(build_lane(), a.job_id, r, by=a.by.strip(), dry=a.dry, envelope=envelope)


__all__ = ["CODES", "DONE", "REFUSED", "RETRY", "PlanRefused", "Reader", "code_of", "gate", "main", "run"]
