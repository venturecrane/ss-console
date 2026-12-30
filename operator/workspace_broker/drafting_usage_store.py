"""Where a firm's drafting costs are kept on its seat: three tables in the audit database, and nothing else.

``drafting_usage_requests`` holds one row a request, ``drafting_usage_runs`` one a paid run of it, and
``drafting_usage_events`` one for each opening amount, approval and email of a billing cycle. What the figures mean is
``drafting_usage``'s alone.

The workspace sends each request whole, as often as it changes, and its files are deleted 30 days after delivery. So a
payload is laid over what is held (:func:`keep`): a run is one row however often it comes, and what the seat already
knows of it (its cost, its step, its split by model, the counts) is never lost to a later payload that knows less.
What kind of work a request is, its thread and whether it is still open are read from the seat's own row, never from
the payload.
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Iterable, Mapping
from contextlib import closing
from datetime import date
from pathlib import Path
from typing import Any

from . import drafting_usage as rules
from . import handover, smd_owed
from .cycle_window import Window

CREATE_SQL = (
    "CREATE TABLE IF NOT EXISTS drafting_usage_requests ("
    "request_id TEXT PRIMARY KEY, work_kinds TEXT NOT NULL, begun_at TEXT NOT NULL, "
    "delivered INTEGER NOT NULL DEFAULT 0, form TEXT NOT NULL DEFAULT '', document_type TEXT NOT NULL, "
    "change TEXT NOT NULL DEFAULT '', files INTEGER, duplicates INTEGER, pages INTEGER, scanned_pages INTEGER, "
    "waived_by TEXT NOT NULL DEFAULT '', waived_why TEXT NOT NULL DEFAULT '', waived_at TEXT, "
    "reported_at TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS drafting_usage_runs ("
    "request_id TEXT NOT NULL, run TEXT NOT NULL, step TEXT NOT NULL, usd REAL NOT NULL, basis TEXT NOT NULL, "
    "models TEXT NOT NULL, at TEXT NOT NULL, resumes TEXT NOT NULL DEFAULT '', work_kind TEXT NOT NULL DEFAULT '', "
    "PRIMARY KEY (request_id, run))",
    "CREATE TABLE IF NOT EXISTS drafting_usage_events ("
    "n INTEGER PRIMARY KEY, cycle_start TEXT NOT NULL, what TEXT NOT NULL, usd REAL NOT NULL, at TEXT NOT NULL, "
    "who TEXT NOT NULL DEFAULT '', words TEXT NOT NULL DEFAULT '', through TEXT NOT NULL DEFAULT '', "
    "email_id TEXT NOT NULL DEFAULT '', conversation_id TEXT NOT NULL DEFAULT '', asked_usd REAL)",
    # One approval an email, and one email of a kind for each amount in force in a cycle.
    "CREATE UNIQUE INDEX IF NOT EXISTS drafting_usage_one_approval ON drafting_usage_events (email_id) "
    "WHERE what = 'approval'",
    "CREATE UNIQUE INDEX IF NOT EXISTS drafting_usage_one_email ON drafting_usage_events (cycle_start, what, usd) "
    "WHERE what IN ('cap_email', 'warning_email')",
)
OPENING, APPROVAL = "opening", "approval"
DELIVERED_WHY = "handover_delivered"  # handover_settle.closed_why

_ID = re.compile(r"[0-9A-HJKMNP-TV-Z]{26}")
_RUN = re.compile(r"[a-z][a-z0-9_]{0,30}-\d{1,6}")
_STEP = re.compile(r"[a-z][a-z0-9 ]{0,60}")
_MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ._:@/\[\]-]{0,80}")
_AT = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?Z")
_CHANGES = frozenset({"correction", rules.NEW_CHANGE, "unclear"})


class PayloadInvalid(ValueError):
    """A request's payload is not of the shape the reporter sends."""


def connect(db_path: str | Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path), timeout=5.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute(smd_owed.CREATE_SQL)
    handover.ensure(conn)
    for statement in CREATE_SQL:
        conn.execute(statement)
    return conn


# ---- what the workspace reports ----------------------------------------------------------------------------


def keep(
    db_path: str | Path, requests: Iterable[Mapping[str, Any]], *, library_kinds: Iterable[str], at: str
) -> dict[str, list[str]]:
    """Each request of one report laid over what is held, all in one transaction. The ids ``kept``; ``unknown``, no
    request of this seat; ``refused``, not of the shape. One that is refused never stops the others."""
    out: dict[str, list[str]] = {"kept": [], "unknown": [], "refused": []}
    library_kinds = frozenset(library_kinds)
    with closing(connect(db_path)) as conn, conn:
        for payload in requests:
            rid = str(payload.get("request") or "") if isinstance(payload, Mapping) else ""
            try:
                runs = _checked(payload)
            except PayloadInvalid:
                out["refused"].append(rid[:26])
                continue
            owed = conn.execute("SELECT * FROM smd_owed WHERE id = ?", (rid,)).fetchone()
            if owed is None:
                out["unknown"].append(rid)
                continue
            _keep_request(conn, payload, owed, library_kinds, at)
            for run in runs:
                _keep_run(conn, rid, run)
            out["kept"].append(rid)
    return out


def _checked(payload: Any) -> list[dict[str, Any]]:
    """The payload's runs, the whole of it being of the shape."""
    if not isinstance(payload, Mapping) or not _ID.fullmatch(str(payload.get("request") or "")):
        raise PayloadInvalid("request")
    runs, counts, kinds = payload.get("runs"), payload.get("counts"), payload.get("kinds")
    if not isinstance(runs, list) or not isinstance(counts, dict) or not isinstance(kinds, list):
        raise PayloadInvalid("runs, counts, kinds")
    if any(n is not None and (type(n) is not int or n < 0) for n in counts.values()):
        raise PayloadInvalid("counts")
    if not _AT.fullmatch(str(payload.get("begun_at") or "")):
        raise PayloadInvalid("begun_at")
    for run in runs:
        if not isinstance(run, dict) or not all(
            pattern.fullmatch(str(run.get(key) or "")) for key, pattern in (("run", _RUN), ("step", _STEP), ("at", _AT))
        ):
            raise PayloadInvalid("run")
        models = run.get("models")
        if run.get("basis") not in (rules.REPORTED, rules.METERED, rules.LIMIT) or not rules.is_usd(run.get("usd")):
            raise PayloadInvalid("cost")
        if not isinstance(models, dict) or not all(_MODEL.fullmatch(m) and rules.is_usd(u) for m, u in models.items()):
            raise PayloadInvalid("models")
    return runs


def _keep_request(
    conn: sqlite3.Connection, payload: Mapping[str, Any], owed: sqlite3.Row, library_kinds: frozenset[str], at: str
) -> None:
    """The request's row. Its begun stamp is the first one written, and never moves."""
    work_kinds = sorted({str(t["lane"]) for t in handover.tasks_of(json.loads(owed["envelope_json"] or "{}"))} - {""})
    made = rules.document_type(payload["kinds"], str(owed["document_class"] or ""), work_kinds, library_kinds)
    change = str(payload.get("change") or "")
    counts = [payload["counts"].get(name) for name in rules.COUNTS]
    row = (
        str(owed["id"]),
        json.dumps(work_kinds),
        str(owed["claimed_at"] or "") or payload["begun_at"],
        int(bool(payload.get("delivered"))),
        str(payload.get("form") or "")[:40],
        made,
        change if change in _CHANGES else "",
        *counts,
        at,
    )
    conn.execute(
        "INSERT INTO drafting_usage_requests (request_id, work_kinds, begun_at, delivered, form, document_type, change, "
        "files, duplicates, pages, scanned_pages, reported_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?) "
        "ON CONFLICT (request_id) DO UPDATE SET work_kinds = excluded.work_kinds, "
        "delivered = MAX(delivered, excluded.delivered), "
        "form = CASE excluded.form WHEN '' THEN form ELSE excluded.form END, "
        "document_type = CASE excluded.document_type WHEN 'other document' THEN document_type "
        "ELSE excluded.document_type END, "
        "change = CASE excluded.change WHEN '' THEN change ELSE excluded.change END, "
        "files = COALESCE(excluded.files, files), duplicates = COALESCE(excluded.duplicates, duplicates), "
        "pages = COALESCE(excluded.pages, pages), scanned_pages = COALESCE(excluded.scanned_pages, scanned_pages), "
        "reported_at = excluded.reported_at",
        row,
    )


def _keep_run(conn: sqlite3.Connection, request_id: str, run: Mapping[str, Any]) -> None:
    usd, basis, step, models = float(run["usd"]), str(run["basis"]), str(run["step"]), dict(run["models"])
    held = conn.execute(
        "SELECT * FROM drafting_usage_runs WHERE request_id = ? AND run = ?", (request_id, run["run"])
    ).fetchone()
    if held is not None:
        if basis == rules.LIMIT and held["basis"] != rules.LIMIT:  # its real cost was read before its files went
            usd, basis, models = held["usd"], held["basis"], json.loads(held["models"])
        elif set(models) <= {rules.NOT_RECORDED} and (split := json.loads(held["models"])):
            whole = sum(split.values())
            models = {m: u * usd / whole for m, u in split.items()} if whole else models
        step = held["step"] if step == rules.NOT_RECORDED else step
    conn.execute(
        "INSERT OR REPLACE INTO drafting_usage_runs (request_id, run, step, usd, basis, models, at, resumes, "
        "work_kind) VALUES (?,?,?,?,?,?,?,?,?)",
        (
            request_id,
            run["run"],
            step,
            usd,
            basis,
            json.dumps(models, sort_keys=True),
            run["at"],
            str(run.get("resumes") or "")[:40],
            str(run.get("work_kind") or "")[:40],
        ),
    )


# ---- what a cycle holds ------------------------------------------------------------------------------------


def requests_of(conn: sqlite3.Connection, window: Window) -> list[rules.Request]:
    """Every request begun in the cycle, and every one the workspace has taken in it and not yet reported."""
    rows = conn.execute(
        "SELECT r.*, o.id AS owed_id, o.closed_at, o.conversation_id FROM drafting_usage_requests r "
        "LEFT JOIN smd_owed o ON o.id = r.request_id WHERE r.begun_at >= ? AND r.begun_at < ? ORDER BY r.request_id",
        (window.start, window.end),
    ).fetchall()
    unreported = conn.execute(
        "SELECT id, envelope_json, claimed_at FROM smd_owed WHERE closed_at IS NULL AND taker = ? "
        "AND claimed_at >= ? AND claimed_at < ? AND id NOT IN (SELECT request_id FROM drafting_usage_requests)",
        (handover.TAKER_WORKSPACE, window.start, window.end),
    ).fetchall()
    out = [_request(conn, r) for r in rows]
    for r in unreported:
        work_kinds = {str(t["lane"]) for t in handover.tasks_of(json.loads(r["envelope_json"] or "{}"))}
        out.append(rules.Request(r["id"], frozenset(work_kinds - {""}), r["claimed_at"], delivered=False, open=True))
    return out


def _request(conn: sqlite3.Connection, r: sqlite3.Row) -> rules.Request:
    runs = conn.execute("SELECT * FROM drafting_usage_runs WHERE request_id = ?", (r["request_id"],)).fetchall()
    return rules.Request(
        id=r["request_id"],
        work_kinds=frozenset(json.loads(r["work_kinds"])),
        begun_at=r["begun_at"],
        delivered=bool(r["delivered"]),
        open=not r["delivered"] and r["owed_id"] is not None and r["closed_at"] is None,
        form=r["form"],
        document_type=r["document_type"],
        follows_delivery=follows_delivery(conn, r["request_id"], r["conversation_id"] or "", r["begun_at"]),
        change=r["change"],
        waived_by=r["waived_by"],
        counts={name: r[name] for name in rules.COUNTS},
        runs=tuple(
            rules.Run(
                x["run"],
                x["step"],
                x["usd"],
                x["basis"],
                json.loads(x["models"]),
                x["at"],
                x["resumes"],
                x["work_kind"],
            )
            for x in runs
        ),
    )


def follows_delivery(conn: sqlite3.Connection, request_id: str, conversation_id: str, before: str) -> bool:
    """Whether the Operator had delivered in the request's thread before it began."""
    if not conversation_id:
        return False
    row = conn.execute(
        "SELECT 1 FROM smd_owed WHERE conversation_id = ? AND id != ? AND closed_why = ? AND closed_at < ?",
        (conversation_id, request_id, DELIVERED_WHY, before),
    ).fetchone()
    return row is not None


def events(conn: sqlite3.Connection, window: Window) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM drafting_usage_events WHERE cycle_start = ? ORDER BY n", (window.start,)
    ).fetchall()


def cycle_totals(
    db_path: str | Path, window: Window, settings: rules.Settings
) -> tuple[rules.Totals, dict[str, Any] | None]:
    """The cycle's figures, and its opening amount as it was entered (None when none was)."""
    with closing(connect(db_path)) as conn:
        held, requests = events(conn, window), requests_of(conn, window)
    opening = next((e for e in reversed(held) if e["what"] == OPENING), None)
    approved = [e["usd"] for e in held if e["what"] == APPROVAL]
    t = rules.totals(requests, settings, opening=opening["usd"] if opening else None, approved=approved)
    label = {k: opening[k] for k in ("usd", "through", "who", "at")} | {"why": opening["words"]} if opening else None
    return t, label


# ---- what a person enters ----------------------------------------------------------------------------------


def _said(who: str, why: str) -> None:
    if not who.strip() or not why.strip():
        raise ValueError("say who decided it (--who) and why (--why)")


def enter_opening(
    db_path: str | Path, window: Window, usd: float, *, through: date | None, who: str, why: str, at: str
) -> None:
    """The cycle's opening amount: what was spent in it before its costs were recorded. The newest one entered
    stands, and the ones before it stay on record."""
    _said(who, why)
    if not rules.is_usd(usd):
        raise ValueError("the opening amount is not an amount")
    if through is None or not window.start[:10] <= through.isoformat() < window.end[:10]:
        raise ValueError("--through must be a day of the cycle")
    with closing(connect(db_path)) as conn, conn:
        conn.execute(
            "INSERT INTO drafting_usage_events (cycle_start, what, usd, at, who, words, through) VALUES (?,?,?,?,?,?,?)",
            (window.start, OPENING, usd, at, who.strip(), why.strip(), through.isoformat()),
        )


def waive(db_path: str | Path, request_id: str, *, who: str, why: str, at: str) -> None:
    """Nothing of the request is billed. The first waiver stands."""
    _said(who, why)
    with closing(connect(db_path)) as conn, conn:
        if not conn.execute("SELECT 1 FROM drafting_usage_requests WHERE request_id = ?", (request_id,)).fetchone():
            raise ValueError("no such request has been reported")
        conn.execute(
            "UPDATE drafting_usage_requests SET waived_by = ?, waived_why = ?, waived_at = ? "
            "WHERE request_id = ? AND waived_by = ''",
            (who.strip(), why.strip(), at, request_id),
        )


# ---- what the broker records -------------------------------------------------------------------------------


def record_approval(
    db_path: str | Path, window: Window, usd: float, *, who: str, email_id: str, words: str, at: str
) -> bool:
    """One approval of the cycle; False when this email's is on record already."""
    if not email_id:
        raise ValueError("an approval is kept by the email it came in")
    with closing(connect(db_path)) as conn, conn:
        done = conn.execute(
            "INSERT OR IGNORE INTO drafting_usage_events (cycle_start, what, usd, at, who, email_id, words) "
            "VALUES (?,?,?,?,?,?,?)",
            (window.start, APPROVAL, usd, at, who, email_id, words),
        )
        return done.rowcount == 1


def claim_email(
    db_path: str | Path, window: Window, what: str, in_force: float, asked_usd: float | None, *, at: str
) -> bool:
    """Taken just before an email is sent, with the amount it asks for; False when it was taken before, and then it is
    never sent again."""
    if what not in (rules.CAP_EMAIL, rules.WARNING_EMAIL):
        raise ValueError(what)
    with closing(connect(db_path)) as conn, conn:
        done = conn.execute(
            "INSERT OR IGNORE INTO drafting_usage_events (cycle_start, what, usd, asked_usd, at) VALUES (?,?,?,?,?)",
            (window.start, what, in_force, asked_usd, at),
        )
        return done.rowcount == 1
