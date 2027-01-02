"""Broker-owned ledger for the negotiation watch: one scheduled job per weekday
slot that enters new offers on the firm's Negotiation Details tabs, and one
NOTICE per new offer, which is what the firm is emailed about.

A sibling of ``drafting_ledger`` (it imports nothing from that lane, so a
change there cannot move this one's contract). Its own tables on the same audit
db file (``negotiation_tasks``, ``negotiation_notices``, ``negotiation_spend``),
monotonic job states:

    queued    -> running | failed
    running   -> delivered | failed
    running   -> queued         (only a job the firm's workspace took, given back: ``RELEASE_EDGE``)
    failed    -> running        (a resume, root only, with a reason; never a run that gave way: ``GAVE_WAY``)

``failed`` is OUR machinery; the firm is told nothing (the reply binding
refuses it; SMD's shortfall alert carries it). ``delivered`` means the run
finished: every offer it entered or could not enter is a notice row.

ONE TRIGGER. ``scheduled``: the weekday cron's pre_run (or root). The broker
fills the requester from the skill's authored ``scheduled_recipients`` and the
message ref as ``scheduled:<Pacific date>T<hour>``, so the unique index on
``request_ref`` makes one job per cron slot.

NOTICES. ``record(delivered, {"notices": [...]})`` writes one row per notice,
each with its own ULID, and answers with the ids; the runner's lane gives each
its own completion wake. A notice holds the code-composed message (matter
number, the party, the amount and date, and whether it was entered); the reply
binding sends it, once, as one new email to the notice's requester. Re-recording
``delivered`` writes no second set.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from typing import Any

from core.recorder.ids import iso_utc as _iso_utc, ulid as _ulid
from .work_kind_ledger import RecentTasks, SpendMeter, StateRecord, end_time
from .work_kind_take import DOCUMENT_DELIVERABLES_PREFIX, guard_release, release_table

STATES = ("queued", "running", "delivered", "failed")
TERMINAL = frozenset({"delivered", "failed"})
AUDIT_TYPE = {
    "queued": "NEGOTIATION_TASK_SUBMITTED",
    "running": "NEGOTIATION_TASK_RUNNING",
    "delivered": "NEGOTIATION_TASK_DELIVERED",
    "failed": "NEGOTIATION_TASK_FAILED",
}
_ALLOWED_NEXT = {
    "queued": {"running", "failed"},
    "running": {"delivered", "failed"},
    "delivered": set(),
    "failed": {"running"},
}
#: The release edge (``work_kind_take.release_table``): the firm's workspace gives a job it took back to the
#: lane gate's wait, ``queued`` with its ``task_for_workspace: <key>`` note (``tasks.negotiation.workspace_task``).
#: Off the table above, and illegal, word for word, for any row the workspace did not take.
RELEASE_EDGE = ("running", "queued")
#: The reason of a run ended because it was still queued or running when the next slot came (``negotiation_verbs``
#: ``_give_way``): ``gave_way: ...``. Final: no resume, no delivery (``_guard``).
GAVE_WAY = "gave_way"
#: The reason of a run the workspace took that began entering its offers (``tasks.negotiation.enter_apply``
#: writes it before the first row). It never gives way: its own confirm finishes the rows AND their emails,
#: and a later run would find the rows there and email nobody.
ENTERING = "workrunner: entering the offers"
#: The same run once a later slot was refused for it: the seat's own lane reads this, finishes the entry from
#: the saved plan and submits the slot again (``tasks.negotiation_work_kind`` ``_finish``). One attempt a slot.
FINISH = f"{ENTERING}; a later slot waits for it"
SKILL_NAME = "negotiation-watch"
KIND = "negotiation"
COUNT_FIELDS = ("matters_total", "matters_seeded", "docs_read", "docs_failed")
REPORT_FIELDS = ("cents", "reason", "stage", "notices", "wake", *COUNT_FIELDS)
NOTICE_STATUSES = ("entered", "not_entered")
MAX_NOTICES = 200
MAX_NOTICE_TEXT = 1000

_EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,190}\.[A-Za-z]{2,}$")
_SLOT_REF = re.compile(r"^scheduled:\d{4}-\d{2}-\d{2}T\d{2}$")
_GUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
_WORD = re.compile(r"^[a-z]{3,40}$")
_DOMAIN = re.compile(r"^(?=.{3,253}$)[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$")
_SEED = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
_MATTER_ID = re.compile(r"^[A-Za-z0-9_-]{1,80}$")

CREATE_TASKS_SQL = (
    "CREATE TABLE IF NOT EXISTS negotiation_tasks ("
    "id TEXT PRIMARY KEY, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, state TEXT NOT NULL, "
    "trigger TEXT NOT NULL, requester TEXT NOT NULL, request_ref TEXT NOT NULL, envelope_digest TEXT NOT NULL, "
    "stage TEXT, cents INTEGER NOT NULL DEFAULT 0, matters_total INTEGER, matters_seeded INTEGER, "
    "docs_read INTEGER, docs_failed INTEGER, notices_count INTEGER, reason TEXT, "
    "attempt INTEGER NOT NULL DEFAULT 1, reply_sent_at TEXT, reply_key TEXT)"
)
CREATE_NOTICES_SQL = (
    "CREATE TABLE IF NOT EXISTS negotiation_notices ("
    "id TEXT PRIMARY KEY, task_id TEXT NOT NULL, created_at TEXT NOT NULL, requester TEXT NOT NULL, "
    "matter_id TEXT NOT NULL, matter_number TEXT NOT NULL, status TEXT NOT NULL, text TEXT NOT NULL, "
    "reply_sent_at TEXT, reply_key TEXT, wake_failed INTEGER NOT NULL DEFAULT 0)"
)
#: A notice as its readers know it (and as ``project`` sends it on).
_NOTICE = (
    "id, task_id AS task_id, created_at, requester, matter_id, matter_number, status, text, reply_sent_at, reply_key, "
    "wake_failed"
)
CREATE_SQLS = (
    CREATE_TASKS_SQL,
    "CREATE INDEX IF NOT EXISTS idx_negotiation_tasks_created ON negotiation_tasks(created_at)",
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_negotiation_tasks_request_ref ON negotiation_tasks(request_ref)",
    CREATE_NOTICES_SQL,
    "CREATE INDEX IF NOT EXISTS idx_negotiation_notices_job ON negotiation_notices(task_id)",
    "CREATE TABLE IF NOT EXISTS negotiation_spend (task_id TEXT NOT NULL, at TEXT NOT NULL, cents INTEGER NOT NULL)",
    "CREATE INDEX IF NOT EXISTS idx_negotiation_spend_at ON negotiation_spend(at)",
)
PROJECTION = (
    "created_at",
    "updated_at",
    "state",
    "trigger",
    "stage",
    "cents",
    *COUNT_FIELDS,
    "notices_count",
    "reason",
    "reply_sent_at",
)


class EnvelopeError(ValueError):
    """A request the ledger will not queue. The message names the field."""


class SubmitRefused(ValueError):
    """A valid request the ledger will not queue NOW."""

    def __init__(self, message: str, task_id: str | None = None) -> None:
        super().__init__(message)
        self.task_id = task_id


def digest(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _usd(req: dict[str, Any], key: str) -> float:
    v = req[key]
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v <= 0:
        raise EnvelopeError(f"{key} must be a positive number")
    return float(v)


#: Keys a run may carry beyond the fixed set. ``firm_domains`` (2026-12-08): the firm's own mail domains,
#: the whole-domain grants of its organization roster, which the seat's workspace route decides whose
#: message makes an offer by (``negotiation_intake.firm_domains``). The broker's submit always sets it;
#: the old route reads nothing from it.
OPTIONAL_KEYS = frozenset({"firm_domains", "firm_names"})


def _firm_keys(req: dict[str, Any]) -> dict[str, Any]:
    if "firm_domains" not in req and "firm_names" not in req:
        return {}
    domains = req.get("firm_domains", [])
    if not (isinstance(domains, list) and all(isinstance(d, str) and _DOMAIN.match(d) for d in domains)):
        raise EnvelopeError("firm_domains must be the firm's mail domains, lowercase")
    out: dict[str, Any] = {"firm_domains": sorted(set(domains))}
    if "firm_names" in req:
        names = req["firm_names"]
        ok = isinstance(names, list) and all(
            isinstance(n, str) and len(n.split()) >= 2 and len(n) <= 120 for n in names
        )
        if not ok:
            raise EnvelopeError("firm_names must be the firm's names, each two words or more")
        out["firm_names"] = list(names)
    return out


def validate_envelope(req: Any) -> dict[str, Any]:
    """The RESOLVED envelope (the broker's, after the requester and the
    authored settings are filled in), normalized, or ``EnvelopeError``."""
    keys = {
        "trigger",
        "requester",
        "message_ref",
        "request_text",
        "matter_statuses",
        "negotiation_design",
        "firm_words",
        "seed_saved_before",
        "per_job_cap_usd",
        "monthly_budget_usd",
    }
    if not isinstance(req, dict) or set(req) - OPTIONAL_KEYS != keys:
        raise EnvelopeError(
            f"a negotiation envelope carries exactly {sorted(keys)}, and may carry {sorted(OPTIONAL_KEYS)}"
        )
    if req["trigger"] != "scheduled":
        raise EnvelopeError('trigger must be "scheduled"')
    who = req["requester"]
    if not (isinstance(who, str) and _EMAIL.match(who)):
        raise EnvelopeError("requester must be the scheduled recipient's email address")
    if not (isinstance(req["message_ref"], str) and _SLOT_REF.match(req["message_ref"])):
        raise EnvelopeError("message_ref must be scheduled:<YYYY-MM-DD>T<HH>")
    text = req["request_text"]
    if not (isinstance(text, str) and 0 < len(text.strip()) <= 200):
        raise EnvelopeError("request_text must be the scheduled run's label")
    statuses = req["matter_statuses"]
    if not (isinstance(statuses, list) and statuses and all(isinstance(s, str) and s.strip() for s in statuses)):
        raise EnvelopeError("matter_statuses must be a list of Smokeball statuses")
    design = str(req["negotiation_design"] or "").strip().lower()
    if design and not _GUID.match(design):
        raise EnvelopeError("negotiation_design must be a layout design guid, or empty")
    seed = req["seed_saved_before"]
    if not (seed == "" or (isinstance(seed, str) and _SEED.match(seed))):
        raise EnvelopeError("seed_saved_before must be YYYY-MM-DDTHH:MM:SSZ, or empty")
    words = req["firm_words"]
    if not (isinstance(words, list) and all(isinstance(w, str) and _WORD.match(w) for w in words)):
        raise EnvelopeError("firm_words must be lowercase words")
    return {
        "trigger": "scheduled",
        "requester": who.strip().lower(),
        "message_ref": req["message_ref"],
        "request_text": text.strip(),
        "matter_statuses": [s.strip() for s in statuses],
        "negotiation_design": design,
        "firm_words": list(words),
        **_firm_keys(req),
        "seed_saved_before": seed,
        "per_job_cap_usd": _usd(req, "per_job_cap_usd"),
        "monthly_budget_usd": _usd(req, "monthly_budget_usd"),
    }


def queue_record(env: dict[str, Any], task_id: str) -> dict[str, Any]:
    return {"kind": KIND, "task_id": task_id, **env}


def _notices(raw: Any) -> list[dict[str, str]]:
    if not isinstance(raw, list) or len(raw) > MAX_NOTICES:
        raise ValueError(f"notices must be a list of at most {MAX_NOTICES}")
    out = []
    for n in raw:
        if not isinstance(n, dict):
            raise ValueError("each notice must be an object")
        mid, number = str(n.get("matter_id") or ""), str(n.get("matter_number") or "")
        status, text = n.get("status"), n.get("text")
        if not _MATTER_ID.match(mid) or len(number) > 64 or status not in NOTICE_STATUSES:
            raise ValueError("each notice names its matter id, matter number and status")
        if not (isinstance(text, str) and text.strip() and len(text) <= MAX_NOTICE_TEXT):
            raise ValueError(f"each notice carries its message, 1 to {MAX_NOTICE_TEXT} characters")
        out.append({"matter_id": mid, "matter_number": number, "status": status, "text": text.strip()})
    return out


def _check_fields(state: str, fields: dict[str, Any]) -> None:
    if state not in STATES:
        raise ValueError(f"unknown state {state!r}")
    unknown = set(fields) - set(REPORT_FIELDS)
    if unknown:
        raise ValueError(f"negotiation_task_record carries only {list(REPORT_FIELDS)}; got {sorted(unknown)}")
    for key in ("cents", *COUNT_FIELDS):
        value = fields.get(key)
        if key in fields and (not isinstance(value, int) or isinstance(value, bool) or value < 0):
            raise ValueError(f"{key} must be a non-negative int")


def _insert_notices(
    conn: sqlite3.Connection, task_id: str, now: str, requester: str, notices: list[dict[str, str]]
) -> list[str]:
    """One row per notice, inside the caller's write transaction; their ids."""
    ids = []
    for n in notices:
        nid = _ulid()
        conn.execute(
            "INSERT INTO negotiation_notices (id, task_id, created_at, requester, matter_id, matter_number, "
            "status, text) VALUES (?,?,?,?,?,?,?,?)",
            (nid, task_id, now, requester, n["matter_id"], n["matter_number"], n["status"], n["text"]),
        )
        ids.append(nid)
    return ids


def _pair(fields: dict[str, Any], key: str) -> tuple[bool, Any]:
    return key in fields, fields.get(key)


def subject(row: dict[str, Any]) -> str:
    """The fixed subject of a notice's one email (the broker's, never the model's): its first line's own kind."""
    number = re.sub(r"[^A-Za-z0-9 ._-]", "", str(row.get("matter_number") or ""))[:64] or "a matter"
    what = "Acceptance" if str(row.get("text") or "").startswith("Acceptance ") else "New offer"
    return f"{what}, matter {number}"


class NegotiationLedger(StateRecord, RecentTasks, SpendMeter):
    """The negotiation lane on the shared ledger (``work_kind_ledger``): its tables,
    its DDL, its notices and its UPDATE. Its reply mark is its own (a job's or
    a notice's, by id)."""

    TASKS = "negotiation_tasks"
    SPEND = "negotiation_spend"

    def _next(self) -> dict[str, Any]:
        """The lane's table of moves plus the release edge (``work_kind_take``)."""
        return release_table(_ALLOWED_NEXT, RELEASE_EDGE)

    def _guard(self, task_id: str, cur: sqlite3.Row, state: str, fields: dict[str, Any]) -> None:
        """The release edge's rule, and a slot's giving way (:data:`GAVE_WAY`): only a run nobody took, or one
        the workspace took and has not begun entering, gives way, and one that gave way never moves again, so nothing it still
        sends enters an offer beside the slot that replaced it."""
        guard_release(task_id, cur, state, fields, RELEASE_EDGE)
        reason = str(cur["reason"] or "")
        if cur["state"] == "failed" and reason.startswith(GAVE_WAY) and (state != "failed" or "reason" in fields):
            raise ValueError(f"negotiation task {task_id} gave way to a later slot; it never moves again")
        if fields.get("reason") == FINISH and not (cur["state"] == "running" and reason.startswith(ENTERING)):
            raise ValueError(
                f"negotiation task {task_id} has no entry to finish: {cur['state']}, {reason or 'no reason'}"
            )
        if state == "failed" and str(fields.get("reason") or "").startswith(GAVE_WAY):
            taken = (
                cur["state"] == "running"
                and reason.startswith(DOCUMENT_DELIVERABLES_PREFIX)
                and not reason.startswith(ENTERING)
            )
            if cur["state"] != "queued" and not taken:
                raise ValueError(
                    f"negotiation task {task_id} does not give way: {cur['state']}, {reason or 'no reason'}"
                )

    def _create(self, conn: sqlite3.Connection) -> None:
        for sql in CREATE_SQLS:
            conn.execute(sql)

    def unfinished(self) -> str | None:
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT id FROM negotiation_tasks WHERE state IN ('queued','running') ORDER BY created_at DESC LIMIT 1"
            ).fetchone()
            return row["id"] if row else None
        finally:
            conn.close()

    def open_before(self, slot: str) -> list[tuple[str, str]]:
        """The runs of other slots not ended, each with its state: what a new slot asks to give way."""
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT id, state FROM negotiation_tasks WHERE state IN ('queued', 'running') AND request_ref != ?",
                (slot,),
            )
            return [(r["id"], r["state"]) for r in rows]
        finally:
            conn.close()

    def submit(self, envelope: dict[str, Any]) -> str:
        """Row, then queue file. The duplicate-slot and one-at-a-time checks run
        inside one write transaction."""
        env = validate_envelope(envelope)
        task_id = _ulid()
        now = _iso_utc()
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            dup = conn.execute("SELECT id FROM negotiation_tasks WHERE request_ref=?", (env["message_ref"],)).fetchone()
            if dup is not None:
                conn.rollback()
                raise SubmitRefused(f"this slot's scheduled run already queued negotiation task {dup['id']}", dup["id"])
            twin = conn.execute(
                "SELECT id FROM negotiation_tasks WHERE state IN ('queued','running') ORDER BY created_at DESC LIMIT 1"
            ).fetchone()
            if twin is not None:
                conn.rollback()
                raise SubmitRefused(f"negotiation task {twin['id']} is already underway", twin["id"])
            conn.execute(
                "INSERT INTO negotiation_tasks (id, created_at, updated_at, state, trigger, requester, request_ref, "
                "envelope_digest) VALUES (?,?,?,?,?,?,?,?)",
                (task_id, now, now, "queued", env["trigger"], env["requester"], env["message_ref"], digest(env)),
            )
            conn.commit()
        finally:
            conn.close()
        self._write_queue(task_id, queue_record(env, task_id))
        return task_id

    def read_task(self, task_id: str) -> dict[str, Any] | None:
        return super().read(task_id)

    def read_notice(self, notice_id: str) -> dict[str, Any] | None:
        conn = self._connect()
        try:
            row = conn.execute(f"SELECT {_NOTICE} FROM negotiation_notices WHERE id=?", (notice_id,)).fetchone()  # noqa: S608 - this file's own columns
            return dict(row) if row else None
        finally:
            conn.close()

    def read(self, ident: str) -> dict[str, Any] | None:
        """A job row, or a notice in the job-row shape the reply binding reads
        (``notice`` true, ``state`` delivered, ``trigger`` scheduled)."""
        task = self.read_task(ident)
        if task is not None:
            return {**task, "notice": False}
        n = self.read_notice(ident)
        if n is None:
            return None
        return {
            **n,
            "notice": True,
            "state": "delivered",
            "trigger": "scheduled",
            "request_ref": f"notice:{n['id']}",
            "attempt": 1,
        }

    def notices_of(self, task_id: str) -> list[dict[str, Any]]:
        conn = self._connect()
        try:
            sql = f"SELECT {_NOTICE} FROM negotiation_notices WHERE task_id=? ORDER BY rowid"  # noqa: S608 - this file's own columns
            return [dict(r) for r in conn.execute(sql, (task_id,))]
        finally:
            conn.close()

    @staticmethod
    def project(row: dict[str, Any]) -> dict[str, Any]:
        """A job's counts, or a notice's message: what the completion turn sends."""
        if row.get("notice"):
            return {
                "task_id": row.get("id"),
                "kind": "notice",
                "state": "delivered",
                "matter_number": row.get("matter_number"),
                "status": row.get("status"),
                "message": row.get("text"),
                "subject": subject(row),
                "reply_sent_at": row.get("reply_sent_at"),
            }
        return {"task_id": row.get("id"), "kind": "job", **{k: row.get(k) for k in PROJECTION}}

    def _record_wake(self, ident: str, wake: Any) -> dict[str, Any]:
        """A lost wake (the daemon's five failures), noted on a notice or a job."""
        conn = self._connect()
        try:
            conn.execute("UPDATE negotiation_notices SET wake_failed=1 WHERE id=?", (ident,))
            conn.commit()
        finally:
            conn.close()
        row = self.read(ident)
        if row is None:
            raise ValueError(f"no such task or notice {ident}")
        return {**row, "prev_state": row["state"], "notice_ids": [], "wake": wake}

    def _check(self, state: str, fields: dict[str, Any]) -> dict[str, Any]:
        """The fields, with ``notices`` checked and reduced."""
        _check_fields(state, fields)
        return {**fields, "notices": _notices(fields["notices"])} if "notices" in fields else fields

    def _early(self, task_id: str, state: str, fields: dict[str, Any]) -> dict[str, Any] | None:
        """A lost wake for an id that names no job (a notice's)."""
        if set(fields) == {"wake"} and self.read_task(task_id) is None:
            return self._record_wake(task_id, fields["wake"])
        return None

    def _apply(
        self, conn: sqlite3.Connection, task_id: str, cur: sqlite3.Row, state: str, fields: dict[str, Any], now: str
    ) -> list[str]:
        """The notices a first delivery issues, then the row. Returns their ids."""
        first_delivery = state == "delivered" and cur["state"] != "delivered"
        notices = fields.get("notices") or []
        ids = _insert_notices(conn, task_id, now, cur["requester"], notices) if first_delivery else []
        conn.execute(
            "UPDATE negotiation_tasks SET state=?, updated_at=?, "
            "attempt=attempt + CASE WHEN ? THEN 1 ELSE 0 END, "
            "cents=CASE WHEN ? THEN ? ELSE cents END, "
            "matters_total=CASE WHEN ? THEN ? ELSE matters_total END, "
            "matters_seeded=CASE WHEN ? THEN ? ELSE matters_seeded END, "
            "docs_read=CASE WHEN ? THEN ? ELSE docs_read END, "
            "docs_failed=CASE WHEN ? THEN ? ELSE docs_failed END, "
            "reason=CASE WHEN ? THEN ? ELSE reason END, "
            "stage=CASE WHEN ? THEN ? ELSE stage END, "
            "notices_count=CASE WHEN ? THEN ? ELSE notices_count END "
            "WHERE id=?",
            (
                state,
                end_time(cur, state, now),
                cur["state"] == "failed" and state == "running",
                *_pair(fields, "cents"),
                *_pair(fields, "matters_total"),
                *_pair(fields, "matters_seeded"),
                *_pair(fields, "docs_read"),
                *_pair(fields, "docs_failed"),
                "reason" in fields,
                str(fields.get("reason") or "")[:500] or None,
                "stage" in fields,
                str(fields.get("stage") or "")[:40] or None,
                first_delivery,
                len(ids),
                task_id,
            ),
        )
        return ids

    def _result(self, row: dict[str, Any], cur: sqlite3.Row, state: str, extra: Any) -> dict[str, Any]:
        """The row after (``notice`` false, ``prev_state``), and ``notice_ids``
        for a delivery: the ones it issued, or (a re-record) the job's."""
        ids: list[str] = extra
        out = {**row, "notice": False, "prev_state": cur["state"]}
        out["notice_ids"] = (
            ids if ids else [n["id"] for n in self.notices_of(row["id"])] if state == "delivered" else []
        )
        return out

    def mark_replied(self, ident: str, key: str = "reply") -> bool:
        """True exactly once per (notice or job, key)."""
        args = (_iso_utc(), key, ident, key)
        conn = self._connect()
        try:
            if self.read_task(ident) is not None:
                cur = conn.execute(
                    "UPDATE negotiation_tasks SET reply_sent_at=?, reply_key=? WHERE id=? AND (reply_key IS NULL "
                    "OR reply_key != ?) AND NOT (reply_key IS NULL AND reply_sent_at IS NOT NULL)",
                    args,
                )
            else:
                cur = conn.execute(
                    "UPDATE negotiation_notices SET reply_sent_at=?, reply_key=? WHERE id=? AND (reply_key IS NULL "
                    "OR reply_key != ?) AND NOT (reply_key IS NULL AND reply_sent_at IS NOT NULL)",
                    args,
                )
            conn.commit()
            return cur.rowcount == 1
        finally:
            conn.close()

    def unmark_replied(self, ident: str, key: str) -> None:
        conn = self._connect()
        try:
            for sql in (
                "UPDATE negotiation_tasks SET reply_sent_at=NULL, reply_key=NULL WHERE id=? AND reply_key=?",
                "UPDATE negotiation_notices SET reply_sent_at=NULL, reply_key=NULL WHERE id=? AND reply_key=?",
            ):
                conn.execute(sql, (ident, key))
            conn.commit()
        finally:
            conn.close()


__all__ = [
    "AUDIT_TYPE",
    "COUNT_FIELDS",
    "ENTERING",
    "FINISH",
    "GAVE_WAY",
    "KIND",
    "RELEASE_EDGE",
    "SKILL_NAME",
    "STATES",
    "EnvelopeError",
    "NegotiationLedger",
    "SubmitRefused",
    "queue_record",
    "subject",
    "validate_envelope",
]
