"""One set of measurements for every task, the limits it ran under, and the seat's limits setting.

The Captain, 2026-12-08: "we are lifting all of the limits for now. track them so we can price/charge for
them." Two halves, one module.

THE SETTING. One key at the top of the seat's customer.yaml::

    limits:
      mode: proceed

With it, no cost or volume limit stops, holds or refuses a task: the chronology page allowance, each kind's
monthly budget, the per-task cost cap and the per-cycle document counts. Any other value, an absent key or
an unreadable file is today's behaviour: every limit binds (fail closed). It never invents a limit: a
budget, cap or allowance that is not authored still refuses. It does not lift wall-clock limits, attempt
counts, usage-limit handling, the second agent's rounds, the disk floor, correctness checks or the seat's
daily cost stop. The broker writes ``limits: proceed`` into the queue file of every task it queues while
the setting is on (``STAMP``), so the runner on either route acts on the same reading the queue made.

THE MEASUREMENTS. Every task of every kind of work already has its row in its kind's tasks table (``<kind>_jobs``),
with its cost (``cents``) and what it filed (``delivery_json``). Two columns are added to each of those
tables (``ensure``, an additive migration every kind ledger runs):

- ``measures_json``: what the task did that the row did not hold: ``{"pages": N}``, the pages it read.
- ``limits_json``: the limits in force when it ran, in cents and pages: ``cap_cents``, ``budget_cents``,
  ``month_cents_used`` (the month's spend before it), ``pages_left`` (the cycle's page allowance left),
  ``count_allowance`` and ``count_used`` (a per-cycle document count).

Both are written for every task, whether or not a limit was passed: by the runner daemon when a task's turn
ends and by the workspace at each sitting's end (root verb ``task_measures_record``), and by the drafting
and demand ledgers when a task is queued (the count as it stood). Nothing records a crossing: the read
derives it, measurement minus limit.

THE READ (on the seat, as root)::

    python3 -m workspace_broker.task_measures --month 2026-12

prints every task of the month (by when it was queued): its kind of work, kind, pages, cents, documents, the limits
it ran under and what it went past; then each kind's totals. Task ids and figures only: no client, matter
or requester.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import sys
from pathlib import Path
from typing import Any, Mapping

from . import seat_config, seat_layout
from .broker_context import CUSTOMER_YAML_ENV, BrokerContext
from .work_kinds import WORK_KINDS

#: The customer.yaml key, its mode, and the one value that lifts the limits.
KEY = "limits"
MODE = "mode"
PROCEED = "proceed"
#: What the queue file of a task queued under the setting carries.
STAMP = {KEY: PROCEED}

MEASURES = ("pages",)
LIMITS = ("cap_cents", "budget_cents", "month_cents_used", "pages_left", "count_allowance", "count_used")
COLUMNS = ("measures_json", "limits_json")
_MONTH = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
_TASK = re.compile(r"^[0-9A-Za-z_.:-]{1,80}$")


def customer_yaml() -> Path:
    """The seat's customer.yaml, where the broker reads it."""
    return Path(os.environ.get(CUSTOMER_YAML_ENV) or seat_layout.CUSTOMER_YAML)


def lifted(path: str | Path | None = None) -> bool:
    """True only when the seat's customer.yaml says ``limits: {mode: proceed}``. An absent or unreadable
    file, an absent key, or any other value: False."""
    try:
        doc = seat_config.load(Path(path) if path is not None else customer_yaml(), encoding="utf-8", on_missing="none")
    except Exception:  # noqa: BLE001 - an unreadable seat config lifts nothing (fail closed)
        return False
    block = doc.get(KEY) if isinstance(doc, dict) else None
    value = block.get(MODE) if isinstance(block, dict) else None
    return isinstance(value, str) and value.strip().lower() == PROCEED


def overage(path: str | Path | None = None) -> str | None:
    """What every allowance read tells the Operator about work past the allowance: ``proceed`` on a seat
    whose limits are lifted (it is billed as agreed and never stops or delays a request), else None (the
    limit binds as authored). One reading, so the read and the submit can never disagree."""
    return PROCEED if lifted(path) else None


# -- the columns ---------------------------------------------------------------------------------


def ensure(conn: sqlite3.Connection, table: str) -> None:
    """The two columns on a kind's tasks table (additive: a table that has them is left as it is)."""
    have = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
    for column in COLUMNS:
        if column not in have:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} TEXT")


def key_column(conn: sqlite3.Connection, table: str) -> str:
    """The column a kind's tasks table keys its rows by: ``id`` on most kinds of work, ``task_id`` on records
    (history: no records task is written since 2026-12-25)."""
    have = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
    return "id" if "id" in have else "task_id"


def _whole(name: str, value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"task_measures_record: {name} must be a whole number, 0 or more")
    return value


def checked(given: Any, names: tuple[str, ...], what: str) -> dict[str, int] | None:
    """A measures or limits object as written: known names, whole figures; None when not given."""
    if given is None:
        return None
    if not isinstance(given, dict) or not set(given) <= set(names):
        raise ValueError(f"task_measures_record: {what} carries only {list(names)}")
    return {k: _whole(k, v) for k, v in given.items()}


def write(conn: sqlite3.Connection, work_kind: str, task_id: str, measures: Mapping[str, int] | None,
          limits: Mapping[str, int] | None) -> bool:  # fmt: skip
    """Merge the figures into the task's row (a later figure replaces an earlier one of the same name).
    False when the kind of work has no such task."""
    table = f"{work_kind}_tasks"
    ensure(conn, table)
    key = key_column(conn, table)
    read = f"SELECT measures_json, limits_json FROM {table} WHERE {key} = ?"  # noqa: S608 - the table is a kind's own (WORK_KINDS); every value is bound
    row = conn.execute(read, (task_id,)).fetchone()
    if row is None:
        return False
    merged = []
    for old, new in ((row[0], measures), (row[1], limits)):
        base = json.loads(old) if old else {}
        merged.append(json.dumps({**base, **dict(new)}, sort_keys=True) if new else old)
    update = f"UPDATE {table} SET measures_json = ?, limits_json = ? WHERE {key} = ?"  # noqa: S608 - the table is a kind's own (WORK_KINDS); every value is bound
    conn.execute(update, (*merged, task_id))
    return True


def record_verb(
    broker: BrokerContext, _action: str, request: dict[str, Any], _pid: int, _uid: int | None
) -> dict[str, Any]:
    """``task_measures_record`` (root only: the runner daemon and the workspace route's seat call)."""
    work_kind, task_id = request.get("work_kind"), request.get("task_id")
    if work_kind not in WORK_KINDS:
        raise ValueError(f"task_measures_record: unknown kind of work {work_kind!r}")
    if not isinstance(task_id, str) or not _TASK.match(task_id):
        raise ValueError("task_measures_record: a task id is required")
    measures = checked(request.get("measures"), MEASURES, "measures")
    limits = checked(request.get("limits"), LIMITS, "limits")
    db = broker.audit_db_path
    if not db:
        raise ValueError("task_measures_record: no audit database on this broker")
    conn = sqlite3.connect(db, timeout=30)
    try:
        with conn:
            return {"ok": True, "written": write(conn, str(work_kind), task_id, measures, limits)}
    finally:
        conn.close()


# -- the read ------------------------------------------------------------------------------------


def _documents(row: Mapping[str, Any]) -> int | None:
    """What the task made: the files its delivery filed, or the lines a case review proposed."""
    if row.get("lines_proposed") is not None:
        return int(row["lines_proposed"])
    try:
        delivery = json.loads(row.get("delivery_json") or "null")
    except ValueError:
        return None
    files = delivery.get("files") if isinstance(delivery, dict) else None
    return len(files) if isinstance(files, list) else None


def over(task: Mapping[str, Any]) -> dict[str, int]:
    """What a task went past, derived: each measurement minus the limit it ran under (0 when within, or
    when the limit is not on record)."""
    lim, cents, pages = task["limits"], int(task["cents"] or 0), task["pages"]
    out = {"pages_over": 0, "cents_over_cap": 0, "cents_over_month": 0, "count_over": 0}
    if pages is not None and lim.get("pages_left") is not None:
        out["pages_over"] = max(0, int(pages) - max(int(lim["pages_left"]), 0))
    if lim.get("cap_cents") is not None:
        out["cents_over_cap"] = max(0, cents - int(lim["cap_cents"]))
    if lim.get("budget_cents") is not None:
        left = max(int(lim["budget_cents"]) - int(lim.get("month_cents_used") or 0), 0)
        out["cents_over_month"] = max(0, min(cents, cents - left))
    if lim.get("count_allowance") is not None and lim.get("count_used") is not None:
        out["count_over"] = int(int(lim["count_used"]) >= int(lim["count_allowance"]))
    return out


def _work_kind_tasks(conn: sqlite3.Connection, work_kind: str, which: str) -> list[dict[str, Any]]:
    table = f"{work_kind}_tasks"
    cols = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
    if not cols or not set(COLUMNS) <= cols:
        return []
    out, key = [], key_column(conn, table)
    found = f"SELECT * FROM {table} WHERE substr(created_at, 1, 7) = ? ORDER BY created_at"  # noqa: S608 - the table is a kind's own (WORK_KINDS); every value is bound
    for r in conn.execute(found, (which,)):
        row = dict(r)
        measures = json.loads(row["measures_json"] or "{}")
        pages = row.get("pages") if work_kind == "medchron" and row.get("pages") else measures.get("pages")
        task = {
            "work_kind": work_kind,
            "task_id": row[key],
            "kind": row.get("document_class") or work_kind,
            "state": row.get("state"),
            "queued": row.get("created_at"),
            "cents": int(row.get("cents") or 0),
            "pages": pages,
            "documents": _documents(row),
            "limits": json.loads(row["limits_json"] or "{}"),
        }
        task["over"] = over(task)
        out.append(task)
    return out


def month(conn: sqlite3.Connection, which: str) -> dict[str, Any]:
    """Every task queued in the month, each kind's, and each kind's totals."""
    if not _MONTH.match(which):
        raise ValueError("month must be YYYY-MM")
    conn.row_factory = sqlite3.Row
    tasks = [j for work_kind in WORK_KINDS for j in _work_kind_tasks(conn, work_kind, which)]
    totals: dict[str, dict[str, int]] = {}
    for j in tasks:
        t = totals.setdefault(
            j["work_kind"], {"jobs": 0, "cents": 0, "pages": 0, "documents": 0, **dict.fromkeys(j["over"], 0)}
        )
        t["jobs"] += 1
        t["cents"] += j["cents"]
        t["pages"] += int(j["pages"] or 0)
        t["documents"] += int(j["documents"] or 0)
        for k, v in j["over"].items():
            t[k] += v
    return {"month": which, "totals": totals, "jobs": tasks}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="python3 -m workspace_broker.task_measures", description="A month's tasks, measured."
    )
    ap.add_argument("--month", required=True, help="YYYY-MM")
    ap.add_argument("--db", default=seat_layout.AUDIT_DB, help="the broker's audit database")
    args = ap.parse_args(argv)
    try:
        conn = sqlite3.connect(f"file:{args.db}?mode=ro", uri=True)
    except sqlite3.OperationalError as exc:
        print(f"task_measures: {args.db}: {exc}", file=sys.stderr)
        return 1
    try:
        print(json.dumps(month(conn, args.month), indent=1, sort_keys=True))
    except sqlite3.OperationalError as exc:
        print(f"task_measures: {exc}", file=sys.stderr)
        return 1
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
