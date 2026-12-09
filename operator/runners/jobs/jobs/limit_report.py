"""What a job queued under the seat's ``limits: proceed`` went past, recorded.

The broker writes ``limits: proceed`` into the queue file of every job it
queues while the seat's customer.yaml says so (``workspace_broker.limit_crossings``).
This module is the daemon's half, the same for every lane:

* :func:`child_env`: such a job's child runs with ``JOBS_LIMITS=proceed``, so
  its limits are lifted (``limits.Limits.lifted``), and with
  ``JOBS_LIMITS_FILE`` naming where it keeps them as they stood (``limits.keep``).
* :func:`send`: when the job's turn ends, its final spend (``spend.recorded_cents``,
  the figure its ledger row records) is priced against those limits and every
  limit it went past is recorded with the broker's ``limits_crossed_record``:
  pages over the allowance, cents over the per-job cap, cents over what was
  left of the month's budget. The broker keeps the larger of each figure, so a
  resumed job's later ending never adds twice.

A job queued without the stamp is untouched: no variable, no file, no record.
"""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Any

from . import limits as limits_mod, seat_layout, spend

logger = logging.getLogger("jobs.daemon")

#: The queue file's key and value (``workspace_broker.limit_crossings.STAMP``).
STAMP_KEY = "limits"
#: The file a lifted job keeps its limits in, in its job dir.
KEPT = "limits-stood.json"


def lifted(job_dir: Path) -> bool:
    """True when the job's queue file (its ``envelope.json``) carries the seat's ``limits: proceed``."""
    try:
        env = json.loads((job_dir / "envelope.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(env, dict) and env.get(STAMP_KEY) == limits_mod.LIFT


def child_env(job_dir: Path) -> dict[str, str]:
    """The child's variables for a lifted job; {} for any other."""
    if not lifted(job_dir):
        return {}
    return {limits_mod.LIFT_ENV: limits_mod.LIFT, limits_mod.FILE_ENV: str(job_dir / KEPT)}


def overs(stood: dict[str, Any], cents: int) -> dict[str, int]:
    """What a job that spent ``cents`` went past, against its limits as they stood."""
    pages = int(stood.get("pages") or 0)
    left = stood.get("pages_left")
    month_left = int(stood.get("budget_cents") or 0) - int(stood.get("month_cents_used") or 0)
    return {
        "pages": pages,
        "cents": cents,
        "pages_over": max(0, pages - int(left)) if left is not None else 0,
        "cents_over_cap": max(0, cents - int(stood.get("cap_cents") or 0)),
        "cents_over_month": max(0, min(cents, cents - max(month_left, 0))),
    }


def _record(daemon: Any, request: dict[str, Any]) -> dict[str, Any] | None:
    broker = getattr(daemon.broker, "client", daemon.broker)
    try:
        return broker._request(request)
    except Exception as exc:  # noqa: BLE001 - the ending stands; the crossing is logged for SMD
        logger.error("%s job %s: limits crossed not recorded (%s): %s", daemon.LANE, request["job_id"], request, exc)
        return None


def _month(daemon: Any) -> str:
    return time.strftime("%Y-%m", time.localtime(daemon.clock()))


def counted(daemon: Any, job_id: str) -> dict[str, Any] | None:
    """Record a lifted job let past its lane's per-cycle count (the litigation list allowance)."""
    request = {"action": "limits_crossed_record", "lane": daemon.LANE, "job_id": job_id, "month": _month(daemon)}
    return _record(daemon, {**request, "count_over": 1})


def send(daemon: Any, job_id: str, job_dir: Path) -> dict[str, Any] | None:
    """Record what this lifted job went past; None when it is not lifted or
    kept no limits (it made no paid call). A broker that cannot be reached is
    logged, never raised: the job's own ending is already recorded."""
    if not lifted(job_dir):
        return None
    try:
        stood = json.loads((job_dir / KEPT).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    cents = spend.recorded_cents(job_dir, daemon.LANE, 0)
    month = str(stood.get("month") or _month(daemon))
    request = {"action": "limits_crossed_record", "lane": daemon.LANE, "job_id": job_id, "month": month}
    return _record(daemon, {**request, **overs(stood, cents)})


def main(argv: list[str] | None = None) -> int:
    """``python -m jobs.limit_report <lane> <job> --month YYYY-MM --figures '<json>'``, as root on the seat:
    the workspace route's record of what a job under ``limits: proceed`` went past. Prints the broker's
    answer; exit 0 recorded, 2 refused, 3 the broker could not be reached."""
    import argparse

    from .broker_client import BrokerClient, BrokerError

    ap = argparse.ArgumentParser(prog="python -m jobs.limit_report", description="Record a job's limits crossed.")
    ap.add_argument("lane")
    ap.add_argument("job_id")
    ap.add_argument("--month", required=True)
    ap.add_argument("--figures", required=True, help="JSON: pages, cents, pages_over, cents_over_cap, cents_over_month")
    a = ap.parse_args(argv)
    try:
        got = json.loads(a.figures)
    except ValueError:
        got = None
    if not isinstance(got, dict):
        print(json.dumps({"ok": False, "error": "refused", "why": "figures is not a JSON object"}))
        return 2
    keys = ("pages", "cents", "pages_over", "cents_over_cap", "cents_over_month")
    request = {"action": "limits_crossed_record", "lane": a.lane, "job_id": a.job_id, "month": a.month}
    request.update({k: got[k] for k in keys if k in got})
    try:
        print(json.dumps(BrokerClient(seat_layout.BROKER_SOCKET)._request(request)))
    except BrokerError as exc:
        refused = "refused" in str(exc)
        print(json.dumps({"ok": False, "error": "refused" if refused else "partway", "why": str(exc)}))
        return 2 if refused else 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
