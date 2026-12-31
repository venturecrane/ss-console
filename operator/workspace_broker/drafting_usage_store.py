"""Where a firm's drafting costs are kept on its seat: three tables in the audit database, and nothing else.

``drafting_usage_requests`` holds one row a request, ``drafting_usage_runs`` one a paid run of it, and
``drafting_usage_events`` one for each opening amount, approval and email of a billing cycle. What the figures mean is
``drafting_usage``'s alone.

The workspace sends each request whole, as often as it changes, and some of its files go at delivery. So a payload is
laid over what is held (:func:`keep`), and a later one that knows less loses nothing. What kind of work a request is,
its thread and whether it is still open are read from the seat's own row, never from the payload.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable, Mapping
from contextlib import closing
from pathlib import Path
from typing import Any

from records_contract import both_names

from . import drafting_usage as rules
from . import handover, handover_return, smd_owed
from .cycle_window import Window

CREATE_SQL = (
    "CREATE TABLE IF NOT EXISTS drafting_usage_requests ("
    "request_id TEXT PRIMARY KEY, begun_at TEXT NOT NULL, delivered INTEGER NOT NULL, form TEXT NOT NULL, "
    "document_type TEXT NOT NULL, change TEXT NOT NULL, files INTEGER, duplicates INTEGER, pages INTEGER, "
    "scanned_pages INTEGER, reported_at TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS drafting_usage_runs ("
    "request_id TEXT NOT NULL, run TEXT NOT NULL, step TEXT NOT NULL, usd REAL NOT NULL, basis TEXT NOT NULL, "
    "models TEXT NOT NULL, at TEXT NOT NULL, resumes TEXT NOT NULL, work_kind TEXT NOT NULL, "
    "first_of_unit TEXT NOT NULL, PRIMARY KEY (request_id, run))",
    "CREATE TABLE IF NOT EXISTS drafting_usage_events ("
    "n INTEGER PRIMARY KEY, cycle_start TEXT NOT NULL, what TEXT NOT NULL, usd REAL NOT NULL, at TEXT NOT NULL, "
    "who TEXT NOT NULL DEFAULT '', words TEXT NOT NULL DEFAULT '', through TEXT NOT NULL DEFAULT '', "
    "email_id TEXT NOT NULL DEFAULT '', conversation_id TEXT NOT NULL DEFAULT '', asked_usd REAL)",
    # One approval and one reply an email, and one email of a kind for each amount in force in a cycle.
    "CREATE UNIQUE INDEX IF NOT EXISTS drafting_usage_one_an_email ON drafting_usage_events (what, email_id) "
    "WHERE email_id != ''",
    "CREATE UNIQUE INDEX IF NOT EXISTS drafting_usage_one_email ON drafting_usage_events (cycle_start, what, usd) "
    "WHERE what IN ('cap_email', 'warning_email')",
)
#: ``reply``: the one answer about cost an email gets (``drafting_usage_verbs``).
OPENING, APPROVAL, REPLY = "opening", "approval", "reply"
DELIVERED_WHY = "handover_delivered"  # handover_settle.closed_why


def connect(db_path: str | Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path), timeout=5.0)
    conn.row_factory = sqlite3.Row
    conn.execute(smd_owed.CREATE_SQL)
    handover.ensure(conn)
    conn.execute(handover_return.CREATE_SQL)
    for statement in CREATE_SQL:
        conn.execute(statement)
    return conn


def work_kinds(owed: sqlite3.Row) -> frozenset[str]:
    """The kinds of work a request holds, as the seat's own row has them."""
    tasks = handover.tasks_of(both_names.read_text(owed["envelope_json"]))
    return frozenset(str(t["lane"]) for t in tasks) - {""}


# ---- what the workspace reports ----------------------------------------------------------------------------


def keep(
    db_path: str | Path, requests: Iterable[Mapping[str, Any]], *, library_kinds: Iterable[str], at: str
) -> dict[str, list[str]]:
    """Each request of one report laid over what is held, all in one transaction. The ids ``kept``, and ``unknown``,
    no request of this seat."""
    out: dict[str, list[str]] = {"kept": [], "unknown": []}
    library_kinds = frozenset(library_kinds)
    with closing(connect(db_path)) as conn, conn:
        for payload in requests:
            rid = str(payload["request"])
            owed = conn.execute("SELECT * FROM smd_owed WHERE id = ?", (rid,)).fetchone()
            if owed is not None:
                _keep_request(conn, payload, owed, library_kinds, at)
                for run in payload["runs"]:
                    _keep_run(conn, rid, run)
            out["unknown" if owed is None else "kept"].append(rid)
    return out


def _keep_request(
    conn: sqlite3.Connection, payload: Mapping[str, Any], owed: sqlite3.Row, library_kinds: frozenset[str], at: str
) -> None:
    """The request's row. Its begun stamp is the first one written, and never moves."""
    listed = str(owed["document_class"] or "")
    made = rules.document_type(payload["kinds"], listed, work_kinds(owed), library_kinds)
    begun, counts = owed["claimed_at"] or payload["begun_at"], [payload["counts"].get(name) for name in rules.COUNTS]
    conn.execute(
        "INSERT INTO drafting_usage_requests (request_id, begun_at, delivered, form, document_type, change, "
        "files, duplicates, pages, scanned_pages, reported_at) VALUES (?,?,?,?,?,?,?,?,?,?,?) "
        "ON CONFLICT (request_id) DO UPDATE SET delivered = MAX(delivered, excluded.delivered), "
        "form = COALESCE(NULLIF(excluded.form, ''), form), change = COALESCE(NULLIF(excluded.change, ''), change), "
        "document_type = COALESCE(NULLIF(excluded.document_type, 'other document'), document_type), "
        "files = COALESCE(excluded.files, files), duplicates = COALESCE(excluded.duplicates, duplicates), "
        "pages = COALESCE(excluded.pages, pages), scanned_pages = COALESCE(excluded.scanned_pages, scanned_pages), "
        "reported_at = excluded.reported_at",
        (owed["id"], begun, payload["delivered"], payload["form"], made, payload["change"], *counts, at),
    )


def _keep_run(conn: sqlite3.Connection, request_id: str, run: Mapping[str, Any]) -> None:
    conn.execute(
        "INSERT OR REPLACE INTO drafting_usage_runs (request_id, run, step, usd, basis, models, at, resumes, "
        "work_kind, first_of_unit) VALUES (?,?,?,?,?,?,?,?,?,?)",
        (request_id, run["run"], run["step"], run["usd"], run["basis"], json.dumps(run["models"]), run["at"],
         run["resumes"], run["work_kind"], run["of"]),
    )  # fmt: skip


# ---- what a cycle holds ------------------------------------------------------------------------------------


def _requests(conn: sqlite3.Connection, window: Window, settings: rules.Settings) -> list[rules.Request]:
    """Every request begun in the cycle, one the workspace has not yet reported included."""
    rows = conn.execute(
        "SELECT o.*, r.*, COALESCE(r.begun_at, o.claimed_at) AS begun FROM smd_owed o "
        "LEFT JOIN drafting_usage_requests r ON r.request_id = o.id WHERE begun >= ? AND begun < ? ORDER BY o.id",
        (window.start, window.end),
    ).fetchall()
    out = []
    for r in rows:
        earlier = delivered_before(conn, r["id"], r["conversation_id"], r["begun"], settings.work_kinds)
        runs = conn.execute(
            "SELECT run AS name, step, usd, basis, models, at, resumes, work_kind, first_of_unit AS of FROM drafting_usage_runs "
            "WHERE request_id = ?",
            (r["id"],),
        ).fetchall()
        out.append(
            rules.Request(
                id=r["id"],
                work_kinds=work_kinds(r),
                delivered=bool(r["delivered"]),
                open=not r["delivered"]
                and (r["closed_at"] is None or both_names.heard(r["closed_why"] or "") == DELIVERED_WHY),
                form=r["form"] or "",
                document_type=r["document_type"] or rules.OTHER_DOCUMENT,
                follows_delivery=bool(earlier),
                change=r["change"] or "",
                counts={name: r[name] for name in rules.COUNTS},
                runs=tuple(rules.Run(**{**dict(x), "models": json.loads(x["models"])}) for x in runs),
            )
        )
    return out


def delivered_before(
    conn: sqlite3.Connection, request_id: str, conversation_id: str, before: str, kinds: frozenset[str]
) -> list[dict[str, str]]:
    """The documents the Operator had delivered in the request's thread before it began, for work of these ``kinds``.
    An answer or a records reply is none: what is asked after one is no change to a document."""
    earlier = conn.execute(
        "SELECT o.envelope_json, d.files_json, d.delivered_at FROM smd_owed o JOIN handover_deliveries d "
        "ON d.owed_id = o.id WHERE o.conversation_id = ? AND o.conversation_id != '' AND o.id != ? "
        "AND d.delivered_at < ? ORDER BY d.delivered_at",
        (conversation_id, request_id, before),
    ).fetchall()
    return [
        {"file_id": str(f["file_id"]), "name": str(f.get("name") or ""), "delivered_at": row["delivered_at"]}
        for row in earlier
        if work_kinds(row) & kinds
        for f in json.loads(row["files_json"])
    ]


def cycle_totals(
    db_path: str | Path, window: Window, settings: rules.Settings
) -> tuple[rules.Totals, dict[str, Any] | None]:
    """The cycle's figures, and its opening amount as it was entered (None when none was)."""
    with closing(connect(db_path)) as conn:
        requests = _requests(conn, window, settings)
    held = events(db_path, window)
    opening = next((e for e in reversed(held) if e["what"] == OPENING), None)
    approved = [e["usd"] for e in held if e["what"] == APPROVAL]
    entered = {"opening": opening["usd"], "through": opening["through"]} if opening else {}
    t = rules.totals(requests, settings, approved=approved, **entered)
    label = {k: opening[k] for k in ("usd", "through", "who", "at")} | {"why": opening["words"]} if opening else None
    return t, label


def last_report(db_path: str | Path, window: Window) -> str:
    """When the workspace last reported a cost of this cycle, "" when it has not."""
    with closing(connect(db_path)) as conn:
        newest = conn.execute(
            "SELECT MAX(reported_at) FROM drafting_usage_requests WHERE begun_at >= ? AND begun_at < ?",
            (window.start, window.end),
        ).fetchone()
    return newest[0] or ""


def waiting(db_path: str | Path) -> int:
    """How many requests wait for the firm's yes."""
    with closing(connect(db_path)) as conn:
        return conn.execute("SELECT COUNT(*) FROM smd_owed WHERE hold_at != '' AND closed_at IS NULL").fetchone()[0]


# ---- a cycle's events --------------------------------------------------------------------------------------


def events(db_path: str | Path, window: Window) -> list[sqlite3.Row]:
    with closing(connect(db_path)) as conn:
        return conn.execute(
            "SELECT * FROM drafting_usage_events WHERE cycle_start = ? ORDER BY n", (window.start,)
        ).fetchall()


def record(
    db_path: str | Path,
    window: Window,
    what: str,
    usd: float,
    *,
    at: str,
    who: str = "",
    words: str = "",
    through: str = "",
    email_id: str = "",
    asked_usd: float | None = None,
) -> bool:
    """One event of the cycle, kept; False when this email's, or this amount's, is on record already."""
    with closing(connect(db_path)) as conn, conn:
        done = conn.execute(
            "INSERT OR IGNORE INTO drafting_usage_events (cycle_start, what, usd, at, who, words, through, email_id, "
            "asked_usd) VALUES (?,?,?,?,?,?,?,?,?)",
            (window.start, what, usd, at, who, words, through, email_id, asked_usd),
        )
        return done.rowcount == 1


def settle_email(db_path: str | Path, window: Window, what: str, in_force: float, conversation_id: str | None) -> None:
    """What became of an email of this cycle: the thread it is in, or None for one that did not go, whose record is
    given back so that it can be sent."""
    email = (window.start, what, in_force)
    with closing(connect(db_path)) as conn, conn:
        if conversation_id is None:
            conn.execute("DELETE FROM drafting_usage_events WHERE cycle_start = ? AND what = ? AND usd = ?", email)
            return
        conn.execute(
            "UPDATE drafting_usage_events SET conversation_id = ? WHERE cycle_start = ? AND what = ? AND usd = ?",
            (conversation_id, *email),
        )


def of_another_cycle(db_path: str | Path, window: Window, conversation_id: str) -> bool:
    """Whether the thread is that of another cycle's email, so that what is written in it is about that cycle."""
    with closing(connect(db_path)) as conn:
        cycles = conn.execute(
            "SELECT cycle_start FROM drafting_usage_events WHERE conversation_id = ? AND conversation_id != ''",
            (conversation_id,),
        ).fetchall()
    return bool(cycles) and window.start not in {c["cycle_start"] for c in cycles}
