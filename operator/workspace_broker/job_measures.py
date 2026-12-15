"""One set of measurements for every job, the limits it ran under, and the seat's limits setting.

The Captain, 2026-12-08: "we are lifting all of the limits for now. track them so we can price/charge for
them." Two halves, one module.

THE SETTING. One key at the top of the seat's customer.yaml::

    limits:
      mode: proceed

With it, no cost or volume limit stops, holds or refuses a job: the chronology page allowance, each lane's
monthly budget, the per-job cost cap and the per-cycle document counts. Any other value, an absent key or
an unreadable file is today's behaviour: every limit binds (fail closed). It never invents a limit: a
budget, cap or allowance that is not authored still refuses. It does not lift wall-clock limits, attempt
counts, usage-limit handling, the second agent's rounds, the disk floor, correctness checks or the seat's
daily cost stop. The broker writes ``limits: proceed`` into the queue file of every job it queues while
the setting is on (``STAMP``), so the runner on either route acts on the same reading the queue made.

THE MEASUREMENTS. Every job of every lane already has its row in its lane's jobs table (``<lane>_jobs``),
with its cost (``cents``) and what it filed (``delivery_json``). Two columns are added to each of those
tables (``ensure``, an additive migration every lane ledger runs):

- ``measures_json``: what the job did that the row did not hold: ``{"pages": N}``, the pages it read.
- ``limits_json``: the limits in force when it ran, in cents and pages: ``cap_cents``, ``budget_cents``,
  ``month_cents_used`` (the month's spend before it), ``pages_left`` (the cycle's page allowance left),
  ``count_allowance`` and ``count_used`` (a per-cycle document count).

Both are written for every job, whether or not a limit was passed: by the runner daemon when a job's turn
ends and by the workspace at each sitting's end (root verb ``job_measures_record``), and by the drafting
and demand ledgers when a job is queued (the count as it stood). Nothing records a crossing: the read
derives it, measurement minus limit.

THE READ (on the seat, as root)::

    python3 -m workspace_broker.job_measures --month 2026-12

prints every job of the month (by when it was queued): its lane, kind, pages, cents, documents, the limits
it ran under and what it went past; then each lane's totals. Job ids and figures only: no client, matter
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
from .job_lanes import JOB_LANES

#: The customer.yaml key, its mode, and the one value that lifts the limits.
KEY = "limits"
MODE = "mode"
PROCEED = "proceed"
#: What the queue file of a job queued under the setting carries.
STAMP = {KEY: PROCEED}

MEASURES = ("pages",)
LIMITS = ("cap_cents", "budget_cents", "month_cents_used", "pages_left", "count_allowance", "count_used")
COLUMNS = ("measures_json", "limits_json")
_MONTH = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
_JOB = re.compile(r"^[0-9A-Za-z_.:-]{1,80}$")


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
    """The two columns on a lane's jobs table (additive: a table that has them is left as it is)."""
    have = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
    for column in COLUMNS:
        if column not in have:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} TEXT")


def key_column(conn: sqlite3.Connection, table: str) -> str:
    """The column a lane's jobs table keys its rows by: ``id`` on most lanes, ``job_id`` on records."""
    have = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
    return "id" if "id" in have else "job_id"


def _whole(name: str, value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"job_measures_record: {name} must be a whole number, 0 or more")
    return value


def checked(given: Any, names: tuple[str, ...], what: str) -> dict[str, int] | None:
    """A measures or limits object as written: known names, whole figures; None when not given."""
    if given is None:
        return None
    if not isinstance(given, dict) or not set(given) <= set(names):
        raise ValueError(f"job_measures_record: {what} carries only {list(names)}")
    return {k: _whole(k, v) for k, v in given.items()}


def write(conn: sqlite3.Connection, lane: str, job_id: str, measures: Mapping[str, int] | None,
          limits: Mapping[str, int] | None) -> bool:  # fmt: skip
    """Merge the figures into the job's row (a later figure replaces an earlier one of the same name).
    False when the lane has no such job."""
    table = f"{lane}_jobs"
    ensure(conn, table)
    key = key_column(conn, table)
    read = f"SELECT measures_json, limits_json FROM {table} WHERE {key} = ?"  # noqa: S608 - the table is a job lane's own (JOB_LANES); every value is bound
    row = conn.execute(read, (job_id,)).fetchone()
    if row is None:
        return False
    merged = []
    for old, new in ((row[0], measures), (row[1], limits)):
        base = json.loads(old) if old else {}
        merged.append(json.dumps({**base, **dict(new)}, sort_keys=True) if new else old)
    update = f"UPDATE {table} SET measures_json = ?, limits_json = ? WHERE {key} = ?"  # noqa: S608 - the table is a job lane's own (JOB_LANES); every value is bound
    conn.execute(update, (*merged, job_id))
    return True


def record_verb(
    broker: BrokerContext, _action: str, request: dict[str, Any], _pid: int, _uid: int | None
) -> dict[str, Any]:
    """``job_measures_record`` (root only: the runner daemon and the workspace route's seat call)."""
    lane, job_id = request.get("lane"), request.get("job_id")
    if lane not in JOB_LANES:
        raise ValueError(f"job_measures_record: unknown lane {lane!r}")
    if not isinstance(job_id, str) or not _JOB.match(job_id):
        raise ValueError("job_measures_record: a job id is required")
    measures = checked(request.get("measures"), MEASURES, "measures")
    limits = checked(request.get("limits"), LIMITS, "limits")
    db = broker.audit_db_path
    if not db:
        raise ValueError("job_measures_record: no audit database on this broker")
    conn = sqlite3.connect(db, timeout=30)
    try:
        with conn:
            return {"ok": True, "written": write(conn, str(lane), job_id, measures, limits)}
    finally:
        conn.close()


# -- the read ------------------------------------------------------------------------------------


def _documents(row: Mapping[str, Any]) -> int | None:
    """What the job made: the files its delivery filed, or the lines a case review proposed."""
    if row.get("lines_proposed") is not None:
        return int(row["lines_proposed"])
    try:
        delivery = json.loads(row.get("delivery_json") or "null")
    except ValueError:
        return None
    files = delivery.get("files") if isinstance(delivery, dict) else None
    return len(files) if isinstance(files, list) else None


def over(job: Mapping[str, Any]) -> dict[str, int]:
    """What a job went past, derived: each measurement minus the limit it ran under (0 when within, or
    when the limit is not on record)."""
    lim, cents, pages = job["limits"], int(job["cents"] or 0), job["pages"]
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


def _lane_jobs(conn: sqlite3.Connection, lane: str, which: str) -> list[dict[str, Any]]:
    table = f"{lane}_jobs"
    cols = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
    if not cols or not set(COLUMNS) <= cols:
        return []
    out, key = [], key_column(conn, table)
    found = f"SELECT * FROM {table} WHERE substr(created_at, 1, 7) = ? ORDER BY created_at"  # noqa: S608 - the table is a job lane's own (JOB_LANES); every value is bound
    for r in conn.execute(found, (which,)):
        row = dict(r)
        measures = json.loads(row["measures_json"] or "{}")
        pages = row.get("pages") if lane == "medchron" and row.get("pages") else measures.get("pages")
        job = {
            "lane": lane,
            "job_id": row[key],
            "kind": row.get("document_class") or lane,
            "state": row.get("state"),
            "queued": row.get("created_at"),
            "cents": int(row.get("cents") or 0),
            "pages": pages,
            "documents": _documents(row),
            "limits": json.loads(row["limits_json"] or "{}"),
        }
        job["over"] = over(job)
        out.append(job)
    return out


#: The hand-overs' spend (workspace_broker/handover_return.py ``handover_spend``): its own lane in the month's read,
#: each row named by the lane of the job it took over.
HANDOVER_LANE = "handover"
_HANDOVER_ROWS = "SELECT owed_id, lane, cents, at FROM handover_spend WHERE substr(at, 1, 7) = ? ORDER BY at"
_HANDOVER_BETWEEN = "SELECT COALESCE(SUM(cents), 0) FROM handover_spend WHERE lane = ? AND at >= ? AND at < ?"
#: Each metered lane's dated spend, one literal statement per spend table (its ledger's ``SPEND`` table, held to it by
#: ``tests/test_handover_return.py``): the cents written in ``[start, end)``, without one job's.
LANE_SPEND_SQL: dict[str, str] = {
    "drafting_spend": "SELECT COALESCE(SUM(cents), 0) FROM drafting_spend WHERE at >= ? AND at < ? AND job_id != ?",
    "demand_spend": "SELECT COALESCE(SUM(cents), 0) FROM demand_spend WHERE at >= ? AND at < ? AND job_id != ?",
    "litigation_spend": "SELECT COALESCE(SUM(cents), 0) FROM litigation_spend WHERE at >= ? AND at < ? AND job_id != ?",
    "negotiation_spend": "SELECT COALESCE(SUM(cents), 0) FROM negotiation_spend WHERE at >= ? AND at < ? AND job_id != ?",
    "records_spend": "SELECT COALESCE(SUM(cents), 0) FROM records_spend WHERE at >= ? AND at < ? AND job_id != ?",
}


def pacific_month(which: str) -> tuple[str, str]:
    """``[start, end)`` of the Pacific calendar month ``which`` (``YYYY-MM``) as UTC stamps in the ledgers' form:
    the window every metered lane's monthly budget is read on (``litigation_verbs.month_window``)."""
    from datetime import datetime, timedelta, timezone
    from zoneinfo import ZoneInfo

    if not _MONTH.match(which):
        raise ValueError("month must be YYYY-MM")
    pacific = ZoneInfo("America/Los_Angeles")
    start = datetime(int(which[:4]), int(which[5:]), 1, tzinfo=pacific)
    nxt = (start + timedelta(days=32)).replace(day=1)
    nxt = datetime(nxt.year, nxt.month, 1, tzinfo=pacific)

    def utc(dt: datetime) -> str:
        return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")

    return utc(start), utc(nxt)


def pacific_label(now: str) -> str:
    """The Pacific calendar month (``YYYY-MM``) an ISO-8601 UTC stamp falls in: the month every metered lane's
    budget reads at that instant (``demand_verbs``/``drafting_verbs`` ``_month_spend``, ``litigation_verbs.month_window``)."""
    from datetime import datetime, timezone
    from zoneinfo import ZoneInfo

    at = datetime.fromisoformat(now.replace("Z", "+00:00"))
    at = at if at.tzinfo else at.replace(tzinfo=timezone.utc)
    return at.astimezone(ZoneInfo("America/Los_Angeles")).strftime("%Y-%m")


def handover_cents(conn: sqlite3.Connection, lane: str, start: str, end: str) -> int:
    """What the hand-overs of ``lane``'s jobs spent in ``[start, end)`` (``handover_spend``, dated when the
    workspace reported it): the ONE read of hand-over spend every lane's monthly budget counts (review of #4649:
    each lane's own budget had left it out). 0 on a seat where no hand-over has recorded spend yet."""
    try:
        return int(conn.execute(_HANDOVER_BETWEEN, (lane, start, end)).fetchone()[0])
    except sqlite3.OperationalError:
        return 0  # no handover_spend table yet


def month_spend(conn: sqlite3.Connection, lane: str, start: str, end: str, exclude: str = "") -> int:
    """THE ONE READER of a metered lane's month spend: the cents its own jobs wrote in ``[start, end)``
    (without ``exclude``'s) and what the hand-overs of its jobs spent in the same window. Every lane's monthly
    budget check reads it (``lane_ledger.SpendMeter.spend_between``), and so does the hand-over's own budget
    (``handover_facts.limits``). A lane with no dated spend table counts its hand-overs alone."""
    statement = LANE_SPEND_SQL.get(f"{lane}_spend")  # a key into the fixed mapping, never into SQL
    own = 0
    if statement is not None:
        try:
            own = int(conn.execute(statement, (start, end, exclude)).fetchone()[0])
        except sqlite3.OperationalError:
            own = 0  # the lane's spend table is not made yet on this seat
    return own + handover_cents(conn, lane, start, end)


def _handover_jobs(conn: sqlite3.Connection, which: str) -> list[dict[str, Any]]:
    try:
        rows = conn.execute(_HANDOVER_ROWS, (which,)).fetchall()
    except sqlite3.OperationalError:
        return []  # no hand-over has recorded its spend on this seat yet
    return [
        {"lane": HANDOVER_LANE, "job_id": r[0], "kind": f"handover:{r[1]}", "state": "", "queued": r[3],
         "cents": int(r[2] or 0), "pages": None, "documents": None, "limits": {},
         "over": over({"limits": {}, "cents": int(r[2] or 0), "pages": None})}
        for r in rows
    ]  # fmt: skip


def month(conn: sqlite3.Connection, which: str) -> dict[str, Any]:
    """Every job queued in the month, each lane's and the hand-overs', and each lane's totals."""
    if not _MONTH.match(which):
        raise ValueError("month must be YYYY-MM")
    conn.row_factory = sqlite3.Row
    jobs = [j for lane in JOB_LANES for j in _lane_jobs(conn, lane, which)] + _handover_jobs(conn, which)
    totals: dict[str, dict[str, int]] = {}
    for j in jobs:
        t = totals.setdefault(
            j["lane"], {"jobs": 0, "cents": 0, "pages": 0, "documents": 0, **dict.fromkeys(j["over"], 0)}
        )
        t["jobs"] += 1
        t["cents"] += j["cents"]
        t["pages"] += int(j["pages"] or 0)
        t["documents"] += int(j["documents"] or 0)
        for k, v in j["over"].items():
            t[k] += v
    return {"month": which, "totals": totals, "jobs": jobs}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="python3 -m workspace_broker.job_measures", description="A month's jobs, measured."
    )
    ap.add_argument("--month", required=True, help="YYYY-MM")
    ap.add_argument("--db", default=seat_layout.AUDIT_DB, help="the broker's audit database")
    args = ap.parse_args(argv)
    try:
        conn = sqlite3.connect(f"file:{args.db}?mode=ro", uri=True)
    except sqlite3.OperationalError as exc:
        print(f"job_measures: {args.db}: {exc}", file=sys.stderr)
        return 1
    try:
        print(json.dumps(month(conn, args.month), indent=1, sort_keys=True))
    except sqlite3.OperationalError as exc:
        print(f"job_measures: {exc}", file=sys.stderr)
        return 1
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
