"""The firm's workspace takes a waiting demand from the seat, and gives it back.

    python -m tasks.demand.workspace_task take <job_id> --by workrunner
    python -m tasks.demand.workspace_task progress <job_id> <marker> --by workrunner [--cents N]
    python -m tasks.demand.workspace_task release <job_id> --by workrunner
    python -m tasks.demand.workspace_task end <job_id> could-not <reason_code> --by workrunner [--cents N]
    python -m tasks.demand.workspace_task inputs <job_id> --by workrunner           (read only)

and the delivery: ``python -m tasks.demand.deliver_by_smd <job_id> --filed <id>:<role> ... --by workrunner
--notify``, which requires the take and closes it (``workspace_delivery.py``).

Root only, on the seat, with the jobs venv's python. Each prints one JSON line and exits 0 (done), 4
(already so: an idempotent repeat, nothing written), 2 (refused, nothing written) or 3 (a write failed
partway; the same command again finishes it).

The take, progress, release and end are every lane's (``tasks.workspace_take``); this module binds them to
the demand lane:

* the WAITING ROW is ``submitted``, and the release edge ``running -> submitted`` is the ledger's
  ``RELEASE_EDGE`` (``workspace_broker/demand_ledger.py``), admitted only off a ``workrunner`` reason. A demand
  the seat's own route claimed, ran, held, delivered or SMD filed by hand is never ``submitted`` again, so it
  is never taken (``workspace_take.take`` takes only a waiting job whose envelope is still queued);
* the ledger keeps no stage column: a stage note rides its audit row only (``demand_take.py``);
* spend is dated as each increase is written (``demand_spend``), so no record carries ``debit_now``;
* a release keeps the attempts and the cost.

``inputs`` is what the workspace lays the demand out from, read on the seat where the lane's own settings
live, and never written: the matter record as the lane reads it (``facts.read``), the firm's demand settings
and the files they pin (``demand-firm.yaml``, sent whole so the workspace loads them with the lane's own
loader), the attorney roster, and the job's LIMITS: the cap is the firm's authored ``budget.per_job_cap_usd``
plus what SMD approved past it for this job (``cost_approval``), exactly as the seat's route caps it
(``run.DemandRun``); the month is ``monthly_budget_usd`` against the month's demand spend with this job left
out. A change to the cap is one line of the firm's ``demand-firm.yaml``; no figure is written in code.

WHY (2026-12-11). Demands and chronologies move to the firm's workspace (the Captain's standing grant); the
demand lane had no workspace intake, so a demand whose lane proof was revoked for the workspace would wait
with nobody to take it.
"""

from __future__ import annotations

import base64
import sys
from pathlib import Path
from typing import Any, Callable

from .. import daemon as daemon_mod, demand_work_kind, hand_notify, seat_config
from .. import workspace_take as wt
from ..hand_delivery import Refused
from ..workspace_take import ALREADY, DONE, PARTWAY, PREFIX, REFUSED, STATE, Already

#: The broker's waiting state for a demand (``demand_ledger.STATES``).
WAITING = "submitted"
#: The longest stage note a demand's progress row carries (the workspace's marker).
MARKER_MAX = 60
#: The most bytes of the firm's settings and pinned files ``inputs`` sends: more is refused, never cut.
INPUTS_MOST = 16 * 1024 * 1024

BINDING = wt.Binding(
    noun="demand",
    waiting=WAITING,
    marker_max=MARKER_MAX,
    debit_now=False,
    keep_fields=("attempts", "cents"),
    env=(
        daemon_mod.SOCKET_ENV,
        seat_config.SLUG_VAR,
        daemon_mod.RUN_DIR_ENV,
        demand_work_kind.QUEUE_ENV,
        demand_work_kind.INPUTS_ENV,
        *hand_notify.ENV_NAMES,
    ),
)


def build() -> Any:
    """The demand lane as the seat runs it, or None when the seat runs none."""
    return demand_work_kind.build_work_kind(daemon_mod.build())


def take(d: Any, task_id: str, *, by: str) -> dict[str, Any]:
    return wt.take(d, task_id, by=by, b=BINDING)


def progress(d: Any, task_id: str, *, by: str, marker: str, cents: int | None = None) -> dict[str, Any]:
    return wt.progress(d, task_id, by=by, marker=marker, b=BINDING, cents=cents)


def release(d: Any, task_id: str, *, by: str) -> dict[str, Any]:
    return wt.release(d, task_id, by=by, b=BINDING)


def end(d: Any, task_id: str, *, by: str, code: str, cents: int | None = None) -> dict[str, Any]:
    return wt.end(d, task_id, by=by, code=code, b=BINDING, cents=cents)


def _files_of(root: Path) -> dict[str, str]:
    """Every regular file under ``root``, by its path relative to it, base64; refused past INPUTS_MOST."""
    out, total = {}, 0
    for p in sorted(root.rglob("*")) if root.is_dir() else []:
        if not p.is_file():
            continue
        data = p.read_bytes()
        total += len(data)
        if total > INPUTS_MOST:
            raise Refused(f"the demand settings under {root} are larger than {INPUTS_MOST} bytes; nothing was sent")
        out[p.relative_to(root).as_posix()] = base64.b64encode(data).decode("ascii")
    return out


def limits(d: Any, task_id: str, firm: Any) -> dict[str, Any]:
    """The job's cap and the month's budget, as the seat's route reads them (``run.DemandRun``)."""
    from . import cost_approval

    b = firm.data["budget"]
    cents_used, remaining = d.broker.month_state(task_id)
    return {
        "cap_usd": float(b["per_job_cap_usd"]) + cost_approval.approved_usd(d.task_dir(task_id)),
        "monthly_budget_usd": float(b["monthly_budget_usd"]),
        "month_cents_used": int(cents_used),
        "allowance_remaining": int(remaining),
    }


def inputs(d: Any, task_id: str, *, seat_factory: Callable[[], Any] | None = None, dry: bool = False) -> dict[str, Any]:
    """What the workspace lays a waiting or taken demand out from (``dry``: any demand the ledger holds, for the
    workspace's $0 dry sitting, which never takes one). Read only. Raises Refused."""
    from operator_connector_sdk.library import roster as roster_mod

    from . import facts as facts_mod, firm as firm_mod

    # Refused one way, as every seat reader of the workspace's is: a fixed code (workspace_plan ``CODES``).
    from ..workspace_plan import PlanRefused

    try:
        row = wt.row_of(d, task_id, BINDING)
    except Refused as exc:
        raise PlanRefused("no_job", str(exc)) from None
    ours = row.get("state") == "running" and str(row.get("reason") or "").startswith(PREFIX)
    if row.get("state") != WAITING and not ours and not dry:
        raise PlanRefused(
            "not_waiting", f"job {task_id} is {row.get('state')}; only a waiting demand or the workspace's take is read"
        )
    env = wt.envelope(d, task_id)
    matter_id = str((env.get("matter") or {}).get("id") or "")
    if not matter_id and dry:
        # A delivered demand's envelope is wiped with its job dir; its ledger row still names the matter. A dry
        # read only (a past request replayed at $0): a real take still reads the envelope alone.
        matter_id = str(row.get("matter_id") or "")
    if not matter_id:
        raise PlanRefused("no_envelope", f"job {task_id} has no envelope naming its matter")
    try:
        firm = firm_mod.load(d.inputs_dir)
    except firm_mod.DemandConfigError as exc:
        raise PlanRefused("demand_inputs_unusable", f"the firm's demand settings are not usable: {exc}") from exc
    root = firm_mod.resolve_dir(d.inputs_dir)
    if seat_factory is None:
        from ..seat import open_seat

        seat = open_seat(str(d.customer_slug or ""))  # the lane's own seat, as its run opens it
    else:
        seat = seat_factory()
    roster_file = roster_mod.roster_dir() / roster_mod.FILE_NAME
    return {
        "ok": True,
        "task_id": task_id,
        "facts": facts_mod.read(seat, matter_id),
        "firm": _files_of(Path(root)),
        "roster": roster_file.read_text(encoding="utf-8") if roster_file.is_file() else None,
        "limits": limits(d, task_id, firm),
    }


def run(d: Any, act: Callable[[Any], Any]) -> int:
    return wt.run(d, act, BINDING)


def main(argv: list[str] | None = None) -> int:
    ap, verbs = wt.parser("tasks.demand.workspace_task", (__doc__ or "").split("\n\n")[0], ("inputs",))
    verbs["inputs"].add_argument("--dry", action="store_true", help="a dry sitting's read: any demand, never taken")
    a = ap.parse_args(argv)
    # A dry read is the firm's workspace's only (the work runner), as every take is.
    dry = bool(getattr(a, "dry", False)) and a.by.strip() == PREFIX
    acts = {**wt.acts(a, BINDING), "inputs": lambda d: inputs(d, a.task_id, dry=dry)}
    wt.daemon_env(BINDING)
    return run(build(), acts[a.verb])


__all__ = [
    "ALREADY",
    "Already",
    "BINDING",
    "DONE",
    "INPUTS_MOST",
    "MARKER_MAX",
    "PARTWAY",
    "PREFIX",
    "REFUSED",
    "Refused",
    "STATE",
    "WAITING",
    "build",
    "end",
    "inputs",
    "limits",
    "main",
    "progress",
    "release",
    "take",
]


if __name__ == "__main__":
    sys.exit(main())
