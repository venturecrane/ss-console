"""The seat's limits setting, and the ledger of every job that went past a limit.

THE SETTING (Captain, 2026-12-08: "we are lifting all of the limits for now.
track them so we can price/charge for them"). One top-level key in the seat's
customer.yaml::

    limits: proceed

With it, no cost or volume limit stops, holds or refuses a job: the chronology
page allowance, the month's dollar budget, the per-job dollar cap, and the
per-cycle document counts. Every limit a job goes past is written here instead,
per job, so it can be priced and charged. Any other value, an absent key, or
an unreadable file is today's behaviour: every limit binds (fail closed). The
setting never invents a limit: a lane whose budget or allowance is not authored
still refuses, exactly as before.

What it does NOT lift: wall-clock limits, attempt counts, usage-limit handling,
the second agent's rounds, the disk floor, and every correctness check.

THE LEDGER (``limit_crossings``, in the broker's audit database). One row per
(lane, job): the month the job counts in, the job's own pages and cents, and
what it went past: ``pages_over`` (pages beyond the cycle allowance),
``cents_over_cap`` (cost beyond the job's per-job cap), ``cents_over_month``
(the part of the job's cost beyond what remained of the month's budget when it
ran) and ``count_over`` (1 when the job was queued past its lane's per-cycle
document count). A row is written by the runner's report (the
``limits_crossed_record`` verb) and by the queue itself for a count crossing;
a second write for the same job keeps the larger of each figure, so a replay
never adds and a later figure never shrinks an earlier one.

THE READ (one command, on the seat, as root)::

    python3 -m workspace_broker.limit_crossings --month 2026-12

prints each lane's totals for the month and then every job's row, as JSON.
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
from .audit_ledger import _iso_utc
from .broker_context import CUSTOMER_YAML_ENV, BrokerContext
from .job_lanes import JOB_LANES

#: The customer.yaml key, and the one value that lifts the limits.
KEY = "limits"
PROCEED = "proceed"
#: The broker's customer.yaml, as the server reads it (``broker_context.CUSTOMER_YAML_ENV``).
CUSTOMER_ENV = CUSTOMER_YAML_ENV
#: What the queue file of a job queued under the setting carries, so the runner
#: on either route reads the same decision the queue made.
STAMP = {KEY: PROCEED}

#: The figures a crossing row carries, besides its lane, job and month.
FIGURES = ("pages", "cents", "pages_over", "cents_over_cap", "cents_over_month", "count_over")
#: The figures that say a limit was passed (a row with none of them is not written).
OVER = ("pages_over", "cents_over_cap", "cents_over_month", "count_over")
_MONTH = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
_JOB = re.compile(r"^[0-9A-Za-z_.:-]{1,80}$")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS limit_crossings (
    lane TEXT NOT NULL,
    job_id TEXT NOT NULL,
    month TEXT NOT NULL,
    pages INTEGER NOT NULL DEFAULT 0,
    cents INTEGER NOT NULL DEFAULT 0,
    pages_over INTEGER NOT NULL DEFAULT 0,
    cents_over_cap INTEGER NOT NULL DEFAULT 0,
    cents_over_month INTEGER NOT NULL DEFAULT 0,
    count_over INTEGER NOT NULL DEFAULT 0,
    first_at TEXT NOT NULL,
    last_at TEXT NOT NULL,
    PRIMARY KEY (lane, job_id)
)
"""

_UPSERT = """
INSERT INTO limit_crossings (lane, job_id, month, pages, cents, pages_over, cents_over_cap,
    cents_over_month, count_over, first_at, last_at)
VALUES (:lane, :job_id, :month, :pages, :cents, :pages_over, :cents_over_cap, :cents_over_month,
    :count_over, :at, :at)
ON CONFLICT (lane, job_id) DO UPDATE SET
    pages = MAX(pages, excluded.pages),
    cents = MAX(cents, excluded.cents),
    pages_over = MAX(pages_over, excluded.pages_over),
    cents_over_cap = MAX(cents_over_cap, excluded.cents_over_cap),
    cents_over_month = MAX(cents_over_month, excluded.cents_over_month),
    count_over = MAX(count_over, excluded.count_over),
    last_at = excluded.last_at
"""


def customer_yaml() -> Path:
    """The seat's customer.yaml, where the broker reads it."""
    return Path(os.environ.get(CUSTOMER_ENV) or seat_layout.CUSTOMER_YAML)


def lifted(path: str | Path | None = None) -> bool:
    """True only when the seat's customer.yaml says ``limits: proceed``. An
    absent or unreadable file, an absent key, or any other value: False."""
    try:
        doc = seat_config.load(Path(path) if path is not None else customer_yaml(), encoding="utf-8", on_missing="none")
    except Exception:  # noqa: BLE001 - an unreadable seat config lifts nothing (fail closed)
        return False
    value = doc.get(KEY) if isinstance(doc, dict) else None
    return isinstance(value, str) and value.strip().lower() == PROCEED


def checked(lane: Any, job_id: Any, month: Any, figures: Mapping[str, Any]) -> dict[str, Any]:
    """One crossing as it is written: a known lane, a job id, a ``YYYY-MM``
    month, and whole non-negative figures. ValueError otherwise."""
    if lane not in JOB_LANES:
        raise ValueError(f"limits_crossed_record: unknown lane {lane!r}")
    if not isinstance(job_id, str) or not _JOB.match(job_id):
        raise ValueError("limits_crossed_record: a job id is required")
    if not isinstance(month, str) or not _MONTH.match(month):
        raise ValueError("limits_crossed_record: month must be YYYY-MM")
    row: dict[str, Any] = {"lane": lane, "job_id": job_id, "month": month}
    for name in FIGURES:
        value = figures.get(name, 0)
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError(f"limits_crossed_record: {name} must be a whole number, 0 or more")
        row[name] = value
    return row


def counted(lane: str, job_id: str, at: str) -> dict[str, Any]:
    """The crossing of a job queued past its lane's per-cycle document count."""
    return checked(lane, job_id, at[:7], {"count_over": 1})


def write(conn: sqlite3.Connection, row: Mapping[str, Any], at: str) -> bool:
    """Write one checked crossing (keeping the larger of each figure); False,
    and nothing written, when it passed no limit."""
    if not any(int(row[name]) > 0 for name in OVER):
        return False
    conn.execute(_SCHEMA)
    conn.execute(_UPSERT, {**row, "at": at})
    return True


def record(db_path: str, lane: Any, job_id: Any, month: Any, figures: Mapping[str, Any], at: str) -> bool:
    """Check and write one crossing in its own transaction."""
    row = checked(lane, job_id, month, figures)
    conn = sqlite3.connect(db_path, timeout=30)
    try:
        with conn:
            return write(conn, row, at)
    finally:
        conn.close()


def record_verb(
    broker: BrokerContext, _action: str, request: dict[str, Any], _pid: int, _uid: int | None
) -> dict[str, Any]:
    """``limits_crossed_record`` (root only: the runner daemon and the
    workspace route's seat call). ``month`` is the month the job counts in, as
    its limits stood; absent, the month of this write."""
    db = broker.audit_db_path
    if not db:
        raise ValueError("limits_crossed_record: no audit database on this broker")
    at = _iso_utc()
    written = record(db, request.get("lane"), request.get("job_id"), request.get("month") or at[:7], request, at)
    return {"ok": True, "written": written}


def month(conn: sqlite3.Connection, which: str) -> dict[str, Any]:
    """The month's totals per lane and every job's row, oldest first."""
    if not _MONTH.match(which):
        raise ValueError("month must be YYYY-MM")
    conn.row_factory = sqlite3.Row
    made = conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'limit_crossings'").fetchone()
    found = "SELECT * FROM limit_crossings WHERE month = ? ORDER BY first_at, lane, job_id"
    rows = [dict(r) for r in conn.execute(found, (which,))] if made else []
    totals: dict[str, dict[str, int]] = {}
    for r in rows:
        lane = totals.setdefault(r["lane"], {"jobs": 0, **{name: 0 for name in FIGURES}})
        lane["jobs"] += 1
        for name in FIGURES:
            lane[name] += int(r[name])
    return {"month": which, "totals": totals, "jobs": rows}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="python3 -m workspace_broker.limit_crossings", description="A month's limit crossings."
    )
    ap.add_argument("--month", required=True, help="YYYY-MM")
    ap.add_argument("--db", default=seat_layout.AUDIT_DB, help="the broker's audit database")
    args = ap.parse_args(argv)
    try:
        conn = sqlite3.connect(f"file:{args.db}?mode=ro", uri=True)
    except sqlite3.OperationalError as exc:
        print(f"limit_crossings: {args.db}: {exc}", file=sys.stderr)
        return 1
    try:
        print(json.dumps(month(conn, args.month), indent=1, sort_keys=True))
    except sqlite3.OperationalError as exc:
        print(f"limit_crossings: {exc}", file=sys.stderr)
        return 1
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
