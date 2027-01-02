"""The daemon's half of every task's measurements and limits (``workspace_broker/task_measures.py``).

For every task of every kind of work, whatever its ending:

* :func:`child_env`: the child keeps the limits it runs under, as they stood, in ``TASKS_LIMITS_FILE``
  (``limits.keep``), with the pages a chronology's page check counted. A task whose queue file carries the
  seat's ``limits: proceed`` (the broker's stamp under ``limits.mode: proceed``) also runs with
  ``TASKS_LIMITS=proceed``: its limits are lifted.
* :func:`send`: when its turn ends, the task's measurements (the pages it read: the chronology's count, else
  its page store's reads) and its limits go on its row with the broker's ``task_measures_record``. The
  task's cost is already on its row (``cents``), and what it filed (``delivery_json``).

Nothing here decides a crossing: the broker's read derives it, measurement minus limit.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from records_contract import both_names

from . import limits as limits_mod, seat_layout
from document_deliverables.matter_file.papers import store as page_store_mod

logger = logging.getLogger("tasks.daemon")

#: The queue file's key and value (``workspace_broker.task_measures.STAMP``).
STAMP_KEY = "limits"
#: The file a task keeps its limits in, in its task dir.
KEPT = "limits-stood.json"
#: What the broker takes as limits (``workspace_broker.task_measures.LIMITS``).
LIMIT_NAMES = ("cap_cents", "budget_cents", "month_cents_used", "pages_left", "count_allowance", "count_used")


def lifted(task_dir: Path) -> bool:
    """True when the task's queue file (its ``envelope.json``) carries the seat's ``limits: proceed``."""
    try:
        env = both_names.read_json(task_dir / "envelope.json")
    except (OSError, ValueError):
        return False
    return lifts(env)


def lifts(env: Any) -> bool:
    """True when an envelope itself carries the seat's ``limits: proceed``."""
    return isinstance(env, dict) and env.get(STAMP_KEY) == limits_mod.LIFT


def child_env(task_dir: Path) -> dict[str, str]:
    """The child's variables: where it keeps its limits, and, for a lifted task, the lift."""
    out = {limits_mod.FILE_ENV: str(task_dir / KEPT)}
    if lifted(task_dir):
        out[limits_mod.LIFT_ENV] = limits_mod.LIFT
    return out


def _kept(task_dir: Path) -> dict[str, Any]:
    try:
        got = json.loads((task_dir / KEPT).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return got if isinstance(got, dict) else {}


def measured(task_dir: Path) -> tuple[dict[str, int], dict[str, int]]:
    """(the task's measurements, the limits it ran under), each {} when nothing was kept."""
    kept = _kept(task_dir)
    limits = {k: int(kept[k]) for k in LIMIT_NAMES if isinstance(kept.get(k), int)}
    measures: dict[str, int] = {}
    if isinstance(kept.get("pages"), int):
        measures["pages"] = int(kept["pages"])
    else:
        store = page_store_mod.read_record(task_dir)
        if store is not None:
            measures["pages"] = int(store.get("hits") or 0) + int(store.get("misses") or 0)
    return measures, limits


def _record(daemon: Any, request: dict[str, Any]) -> dict[str, Any] | None:
    broker = getattr(daemon.broker, "client", daemon.broker)
    try:
        return broker._request(request)
    except Exception as exc:  # noqa: BLE001 - the ending stands; the figures are logged for SMD
        logger.error(
            "%s task %s: measurements not recorded (%s): %s", daemon.WORK_KIND, request["task_id"], request, exc
        )
        return None


def send(daemon: Any, task_id: str, task_dir: Path) -> dict[str, Any] | None:
    """Put the task's measurements and limits on its row; None when it kept neither."""
    measures, limits = measured(task_dir)
    if not measures and not limits:
        return None
    request: dict[str, Any] = {"action": "task_measures_record", "work_kind": daemon.WORK_KIND, "task_id": task_id}
    request |= {k: v for k, v in (("measures", measures), ("limits", limits)) if v}
    return _record(daemon, request)


def counted(daemon: Any, task_id: str, allowance: int, used: int) -> dict[str, Any] | None:
    """A per-cycle count as it stood for this task (the litigation status lists), on its row."""
    limits = {"count_allowance": int(allowance), "count_used": int(used)}
    return _record(
        daemon, {"action": "task_measures_record", "work_kind": daemon.WORK_KIND, "task_id": task_id, "limits": limits}
    )


def main(argv: list[str] | None = None) -> int:
    """``python -m tasks.task_measures <kind> <task> [--measures JSON] [--limits JSON]``, as root on the seat:
    the workspace route's record of a task's measurements and limits. Prints the broker's answer; exit 0
    recorded, 2 refused, 3 the broker could not be reached."""
    import argparse

    from document_deliverables.seat.wire.broker_client import BrokerClient, BrokerError

    ap = argparse.ArgumentParser(prog="python -m tasks.task_measures", description="Record a task's measurements.")
    ap.add_argument("work_kind")
    ap.add_argument("task_id")
    ap.add_argument("--measures", default="", help="JSON: pages")
    ap.add_argument("--limits", default="", help="JSON: " + ", ".join(LIMIT_NAMES))
    a = ap.parse_args(argv)
    request: dict[str, Any] = {"action": "task_measures_record", "work_kind": a.work_kind, "task_id": a.task_id}
    for name in ("measures", "limits"):
        text = getattr(a, name)
        if not text:
            continue
        try:
            request[name] = json.loads(text)
        except ValueError:
            print(json.dumps({"ok": False, "error": "refused", "why": f"{name} is not JSON"}))
            return 2
    try:
        print(json.dumps(BrokerClient(seat_layout.BROKER_SOCKET)._request(request)))
    except BrokerError as exc:
        refused = "refused" in str(exc)
        print(json.dumps({"ok": False, "error": "refused" if refused else "partway", "why": str(exc)}))
        return 2 if refused else 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
