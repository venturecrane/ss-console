"""What only code knows of the job a hand-over takes over, read on the seat (review of #4649): what the job filed,
its state and reason, its spend and whether it replied (:func:`original`), the firm's caps the hand-over runs
inside (:func:`limits`), and what each hand-over spent (:func:`record_spend`). Split from ``handover_return.py``,
which carries these on the hand-over row and acts on them. Every statement is a literal in a fixed mapping keyed
by its lane's table; a lane not in a mapping runs no SQL. Ids, codes and figures only (Law 15).
"""

from __future__ import annotations

import json
import re
import sqlite3
from typing import Any

from . import handover
from .audit_ledger import _iso_utc

_ULID = re.compile(r"^[0-9A-HJKMNP-TV-Z]{26}$")

#: What each hand-over spent, by the lane of the job it took over (the Captain, 12-14: inside the firm's caps): the
#: workspace reports it on ``handover_deliver`` and ``handover_end``, once per row, and the lane's month left
#: counts it (:func:`limits`, ``job_measures.month``'s ``handover`` lane).
SPEND_SQL = (
    "CREATE TABLE IF NOT EXISTS handover_spend (owed_id TEXT PRIMARY KEY, lane TEXT NOT NULL, cents INTEGER NOT NULL, "
    "at TEXT NOT NULL)"
)


def envelope(raw: Any) -> dict[str, Any]:
    try:
        found = json.loads(raw) if raw else {}
    except ValueError:
        return {}
    return found if isinstance(found, dict) else {}


def record_spend(db_path: str, owed_id: str, cents: Any) -> None:
    """What the hand-over row ``owed_id`` spent, recorded once against the lane of the job it took over. A
    figure that is not a whole number of cents is not recorded (the run's own record keeps it)."""
    if isinstance(cents, bool) or not isinstance(cents, int) or cents < 0:
        return
    from . import smd_owed

    conn = smd_owed._connect(db_path)
    try:
        found = conn.execute("SELECT envelope_json FROM smd_owed WHERE id = ?", (owed_id,)).fetchone()
        lane = str(original(db_path, envelope(found[0] if found else None)).get("lane") or "")
        with conn:
            conn.execute(SPEND_SQL)
            conn.execute(
                "INSERT OR IGNORE INTO handover_spend (owed_id, lane, cents, at) VALUES (?, ?, ?, ?)",
                (owed_id, lane, cents, _iso_utc()),
            )
    finally:
        conn.close()


#: Each lane's jobs table and the one literal statement that reads what code alone knows of a stopped job: its
#: state, its reason, its delivery record, its spend and its ledger's reply mark (``reply_sent_at``, which every
#: lane's ledger keeps and sets at its first send; NULL only for a column the lane's ledger has none of: note has
#: no reason, cents or delivery, negotiation no delivery). Held to each ledger's real columns by
#: ``tests/test_handover_return.py`` ``test_every_lanes_reply_mark_is_read_from_its_ledgers_own_column``.
ORIGINAL_SQL: dict[str, str] = {
    "drafting_jobs": "SELECT state, reason, delivery_json, cents, reply_sent_at FROM drafting_jobs WHERE id = ?",
    "medchron_jobs": "SELECT state, reason, delivery_json, cents, reply_sent_at FROM medchron_jobs WHERE id = ?",
    "demand_jobs": "SELECT state, reason, delivery_json, cents, reply_sent_at FROM demand_jobs WHERE id = ?",
    "litigation_jobs": "SELECT state, reason, delivery_json, cents, reply_sent_at FROM litigation_jobs WHERE id = ?",
    "negotiation_jobs": "SELECT state, reason, NULL, cents, reply_sent_at FROM negotiation_jobs WHERE id = ?",
    "note_jobs": "SELECT state, NULL, NULL, 0, reply_sent_at FROM note_jobs WHERE id = ?",
    "records_jobs": "SELECT state, reason, delivery_json, cents, reply_sent_at FROM records_jobs WHERE job_id = ?",
}
#: The lanes whose reply mark was added after their table first shipped (``medchron_update.ADDED_COLUMNS``,
#: ``records_ledger.ADDED_COLUMNS``, 2026-11-13): a file from before the column, which its ledger has not yet
#: opened, is read by this statement, and its job reads as not replied (as the ledger's own NULL reads).
BEFORE_REPLY_MARK_SQL: dict[str, str] = {
    "medchron_jobs": "SELECT state, reason, delivery_json, cents, NULL FROM medchron_jobs WHERE id = ?",
    "records_jobs": "SELECT state, reason, delivery_json, cents, NULL FROM records_jobs WHERE job_id = ?",
}
_COLUMNS = "SELECT name FROM pragma_table_info(?)"
#: A stopped job's states that end the request without the workspace: delivered, or stopped by a person.
SETTLED_STATES = frozenset({"delivered", "stopped", "declined"})
#: The bound reply a lane's job was answered under (``reply_binding.reply_key``: ``<kind>:<id>:<attempt>:<state>``).
_REPLY_KEY_LIKE = "SELECT 1 FROM bound_replies WHERE binding_key LIKE ? LIMIT 1"


def original(db_path: str, env: dict[str, Any]) -> dict[str, Any]:
    """What only code knows of the job a hand-over row names, read from its lane's ledger: ``lane``, ``state``,
    ``code`` (its reason by the one parser, ``handover.code_of``), ``files`` (each filed file its delivery record
    names by id, whatever state the job is in), ``cents`` (its own spend) and ``replied`` (its ledger's reply mark,
    or a bound reply taken under its key). ``{}`` when the row names no job or no ledger holds it; an unreadable
    ledger answers ``{"unreadable": True}``, which nothing reads as "nothing filed"."""
    job = str(env.get("job_id") or "")  # the stopped job itself, never the delivery a change revises
    if not _ULID.match(job):
        return {}
    conn = sqlite3.connect(db_path, timeout=5.0)
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for table, statement in ORIGINAL_SQL.items():
            if table not in tables:
                continue
            if table in BEFORE_REPLY_MARK_SQL and "reply_sent_at" not in {
                r[0] for r in conn.execute(_COLUMNS, (table,))
            }:
                statement = BEFORE_REPLY_MARK_SQL[table]
            row = conn.execute(statement, (job,)).fetchone()
            if row is None:
                continue
            lane = table.removesuffix("_jobs")
            delivery = json.loads(row[2]) if row[2] else {}
            files = [
                {k: f[k] for k in ("file_id", "name", "role", "folder_id", "sha256") if f.get(k) is not None}
                for f in (delivery.get("files") if isinstance(delivery, dict) else None) or []
                if isinstance(f, dict) and f.get("file_id") and f.get("name")
            ]
            replied = bool(row[4])
            if not replied and "bound_replies" in tables:
                replied = conn.execute(_REPLY_KEY_LIKE, (f"{lane}_job:{job}:%",)).fetchone() is not None
            return {
                "lane": lane,
                "job_id": job,
                "state": str(row[0] or ""),
                "code": handover.code_of(str(row[1] or "")),
                "files": files,
                "cents": int(row[3] or 0),
                "replied": replied,
            }
    except (sqlite3.Error, ValueError, TypeError, AttributeError):
        return {"unreadable": True}
    finally:
        conn.close()
    return {}


def settled(found: dict[str, Any]) -> bool:
    """Whether a stopped job's request is already over without the workspace (delivered, or stopped, discarded or
    declined by a person), whatever ending its claim gave; an unreadable ledger counts as over (fails closed)."""
    if found.get("unreadable"):
        return True
    return str(found.get("state") or "") in SETTLED_STATES or not handover.hands_over(str(found.get("code") or ""))


def limits(
    db_path: str,
    env: dict[str, Any],
    facts: dict[str, Any] | None = None,
    now: str | None = None,
    customer_path: str | None = None,
) -> dict[str, Any]:
    """The firm's caps the hand-over runs inside (the Captain, 12-14), for the stopped job's own lane, read where
    the lanes record them (``job_measures``): the per-job cap less what the stopped job itself spent, and the
    lane's budget the job ran under (its ``limits_json``, written by its lane's own reader) less the lane's spend
    in the same window its own budget check reads, hand-overs included (:func:`spent`). In dollars:
    ``per_job_cap_usd`` and ``month_left_usd``, each only when the lane has it on record. ``lifted`` is the
    seat's own setting (``job_measures.lifted``, customer.yaml ``limits: {mode: proceed}``): with it on, no
    lane's cap binds a job of the firm's, and the hand-over follows the same setting. ``{}`` when the row names
    no job or its lane keeps no record; an unreadable record answers ``{"unreadable": True}``, which the
    workspace reads as nothing left (never a spend on a guess)."""
    from . import job_measures

    job = str(env.get("revise_of") or env.get("job_id") or "")
    if not _ULID.match(job):
        return {}
    at = now or _iso_utc()
    conn = sqlite3.connect(db_path, timeout=5.0)
    conn.row_factory = sqlite3.Row
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for lane in job_measures.JOB_LANES:
            found = recorded_limits(conn, tables, lane, job)
            if found is None:
                continue
            used = spent(conn, db_path, lane, at, customer_path)
            own = int((facts or {}).get("cents") or 0)  # the stopped job already spent this much of its cap
            out: dict[str, Any] = {"lane": lane, "lifted": job_measures.lifted()}
            if found.get("cap_cents") is not None:
                out["per_job_cap_usd"] = max(int(found["cap_cents"]) - own, 0) / 100
            if found.get("budget_cents") is not None:
                out["month_left_usd"] = max(int(found["budget_cents"]) - used, 0) / 100
            return out
    except (sqlite3.Error, ValueError, TypeError):
        return {"unreadable": True}  # AnchorInvalid, an authored cycle that cannot be read, is a ValueError
    finally:
        conn.close()
    return {}


def spent(conn: sqlite3.Connection, db_path: str, lane: str, now: str, customer_path: str | None = None) -> int:
    """The lane's spend in the window its own budget check reads at ``now``, hand-overs included, by the lane's own
    reader: the chronology lane's debits over its billing cycle (``MedchronLedger.debits`` on
    ``cycle_window(now, *cycle_from_customer_yaml(...))``, the figure ``MedchronLedger.allowance`` states), and
    every metered lane's month spend over the Pacific calendar month (``job_measures.month_spend``, which
    ``lane_ledger.SpendMeter.spend_between`` reads). No date arithmetic of its own."""
    from . import job_measures

    if lane == "medchron":
        from .cycle_window import cycle_window
        from .medchron_ledger import MedchronLedger, cycle_from_customer_yaml

        anchor, effective_from = cycle_from_customer_yaml(customer_path) if customer_path else (None, None)
        return int(MedchronLedger(db_path).debits(cycle_window(now, anchor, effective_from))["cents"])
    start, end = job_measures.pacific_month(job_measures.pacific_label(now))
    return job_measures.month_spend(conn, lane, start, end)


#: Each lane's jobs table and the one literal statement that reads a job's recorded limits from it, keyed by the
#: table's own key column (``job_measures.key_column``: ``job_id`` on records, ``id`` elsewhere). The only SQL
#: :func:`recorded_limits` runs; a lane whose table is not here is refused before any SQL.
LIMITS_SQL: dict[str, str] = {
    "medchron_jobs": "SELECT limits_json FROM medchron_jobs WHERE id = ?",
    "demand_jobs": "SELECT limits_json FROM demand_jobs WHERE id = ?",
    "drafting_jobs": "SELECT limits_json FROM drafting_jobs WHERE id = ?",
    "litigation_jobs": "SELECT limits_json FROM litigation_jobs WHERE id = ?",
    "negotiation_jobs": "SELECT limits_json FROM negotiation_jobs WHERE id = ?",
    "note_jobs": "SELECT limits_json FROM note_jobs WHERE id = ?",
    "records_jobs": "SELECT limits_json FROM records_jobs WHERE job_id = ?",
}


def recorded_limits(conn: sqlite3.Connection, tables: set[str], lane: str, job: str) -> dict[str, Any] | None:
    """The limits the lane's reader recorded for ``job`` (its ``limits_json``), or None when the lane is not in
    :data:`LIMITS_SQL` (refused before any SQL), keeps no such table or no record yet (a table made before the
    column), or does not hold the job."""
    table = f"{lane}_jobs"  # a key into the fixed mapping, never into SQL
    statement = LIMITS_SQL.get(table)
    if statement is None or table not in tables:
        return None
    try:
        found = conn.execute(statement, (job,)).fetchone()
    except sqlite3.OperationalError:
        return None  # the lane's table from before the limits column: nothing on record
    return json.loads(found[0] or "{}") if found is not None else None


__all__ = [
    "BEFORE_REPLY_MARK_SQL",
    "LIMITS_SQL",
    "ORIGINAL_SQL",
    "SPEND_SQL",
    "envelope",
    "limits",
    "original",
    "record_spend",
    "recorded_limits",
    "settled",
    "spent",
]
