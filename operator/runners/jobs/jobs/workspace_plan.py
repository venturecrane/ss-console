"""The seat tells the firm's workspace what a job is to work from, for any lane: read only, one JSON line.

Each lane binds this once (a ``Reader``), and its command line is the same everywhere:

    python -m jobs.<lane>.plan_by_workspace <job_id> --by workrunner

Root only, on the seat, with the jobs venv's python. It writes nothing anywhere: no ledger row, no daemon
state, no lane state. It answers for a job still waiting (a hold-and-check run reads one before anything
is taken) or one the work runner holds, never one the seat's own route runs or one already ended.

EXIT: 0 and the plan as one JSON line; 2 refused (``{"ok": false, "refused": ..., "code": ...}``: SMD looks);
3 a read of the seat failed for now (``"retry": true``), and the same command again goes on.

A refusal carries a fixed ``code`` and nothing else (no word of the refusal, the request or the matter crosses
to the workspace), so the workspace ends the job with its reason: the shared gate's ``SHARED`` (``bad_by``,
``no_lane``, ``no_job``, ``not_waiting`` (ended, or the seat's own route runs it), ``no_envelope``), or the
lane read's own code, given where it is raised (``PlanRefused``: records ``listing_incomplete``, ...). An
error no read raises on purpose is ``error_<class>`` (``error_oserror``, ``error_brokererror``), and a bare
``Refused`` that reached here without a code is ``unlabelled``: our fault to label, never a lane's "no".
WHY: every lane read's own refusal ended ``refused`` alike, so a replayed records request that ended
``plan_refused:refused`` could not be told a correct refusal from our fault (2026-12-14).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from . import workspace_take, workspace_write
from .broker_client import BrokerError
from .hand_delivery import Refused

DONE, REFUSED, RETRY = 0, 2, 3
#: A refusal's code, as the workspace's ending names it (``plan_refused:<code>``): snake_case from a letter,
#: at most 32 characters, so ``plan_refused_<code>`` fits the ledger's 48-character could-not code
#: (workspace_take ``_CODE``). The workspace reads it by the same shape (workrunner_adapters/seat_take.py).
CODE = re.compile(r"\A[a-z][a-z0-9_]{0,31}\Z")
#: The shared gate's refusals, every lane's alike.
SHARED = ("bad_by", "no_lane", "no_job", "not_waiting", "no_envelope")
#: A bare ``Refused`` that reached a plan read's answer with no code: a raise site left unlabelled.
UNLABELLED = "unlabelled"


class PlanRefused(Refused):
    """A plan read's refusal with its fixed reason ``code`` (``CODE``), given where it is raised. The message
    stays on the seat: only the code is printed."""

    def __init__(self, code: str, message: str) -> None:
        if not CODE.match(code):
            raise TypeError(f"a plan refusal's code must be snake_case, at most 32 characters: {code!r}")
        super().__init__(message)
        self.code = code


def code_of(exc: BaseException) -> str:
    """A refusal's fixed code: its own; else ``unlabelled`` (a bare ``Refused``); else ``error_<class>`` (an
    OS, value or broker error no read raises on purpose)."""
    code = getattr(exc, "code", None)
    if isinstance(code, str) and CODE.match(code):
        return code
    if isinstance(exc, Refused):
        return UNLABELLED
    return ("error_" + re.sub(r"[^a-z0-9]+", "", type(exc).__name__.lower()))[:32]


def refusal_line(exc: BaseException) -> str:
    """The one line a refused plan read prints: its code alone, never its words (they may carry the request's
    or the matter's, and this line crosses to the workspace)."""
    code = code_of(exc)
    return json.dumps({"ok": False, "refused": code, "code": code})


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
        print(refusal_line(exc))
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


__all__ = [
    "CODE",
    "DONE",
    "REFUSED",
    "RETRY",
    "SHARED",
    "UNLABELLED",
    "PlanRefused",
    "Reader",
    "code_of",
    "gate",
    "main",
    "refusal_line",
    "run",
]
