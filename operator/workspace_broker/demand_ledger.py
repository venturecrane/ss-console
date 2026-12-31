"""Broker-owned ledger for demand tasks: the gap audit and draft demand a firm
administrator asks the Operator for (docs/specs/operator/demand-drafting-routine.md).

THE CONTRACT the request edge (broker verbs, overlay tool, skill) and the runner
(daemon dispatch, demand stages) both build on. It lives in its own table, not a
``kind`` column on ``medchron_tasks``: every chronology query (the page allowance,
the work-twin debit, the coverage union an UPDATE reads, the console projection)
is written for chronology rows, and a demand row in them would charge demand
work to the page allowance and record a demand's reads as chronology coverage
(review of the plan, 2026-10-06). Same audit db file, same broker writer, same
monotonic states, for the reasons ``medchron_ledger`` gives.

THE ENVELOPE (``validate_envelope``), written to ``<queue>/<task_id>.json``:

    matter            {"id": uuid, "number": str}      the matter the task READS
    file_to           {"id": uuid, "number": str}|null  where it FILES (null: the
                                                        same matter; a rehearsal
                                                        names the library matter)
    requested_by      email                             set by the overlay from the
                                                        turn's verified inbound
                                                        sender, never the model
    request_ref       str                               that inbound message's
                                                        internetMessageId, which the
                                                        completion reply threads to
    request_text      str (<= 20000)                    the request verbatim: the
                                                        sender's brief is the
                                                        drafting instruction
    deliverables      ["gap_audit", "demand"]           what was asked for

THE WAKE (the runner's completion, for the DELIVER turn): ``job_id``, ``kind:
"demand"``, ``outcome`` (delivered | held | failed), ``folder_id``, ``files``
([{name, size}] as read back), ``requested_by``, ``request_ref``, ``reason``.

THE ALLOWANCE is a COUNT of demands per billing cycle (the firm's authored
``demand_allowance_per_cycle``), on the chronology cycle's anchor. A task counts
while it is IN FLIGHT (submitted, running: the slot is reserved, so two
submits cannot both take the last one) and once it recorded cents, whatever it
ended as. HELD is FINAL in the runner (nothing drives held -> failed), so a
held task reserves nothing and does not block its matter: only its paid cents
count, and a new request on the matter is a new task. A task that ended before any paid stage (a premise failure, a cap
estimate over the limit) and paid nothing does not.

SUBMIT IS ATOMIC (review 2026-10-06). ``submit`` re-checks, inside one
``BEGIN IMMEDIATE`` transaction, that the request email has no task yet
(``request_ref`` is UNIQUE), that no demand is unfinished on the matter, and
that the cycle has a demand left, so two concurrent submits cannot both pass.

SPEND is recorded WHEN IT IS WRITTEN: every ``record`` that raises ``cents``
appends the increase to ``demand_spend`` with its own timestamp, and a month's
spend is the sum of the increases inside it (``spend_between``).

THE REPLY is once per (attempt, outcome): ``mark_replied`` is a compare-and-set
on ``reply_key``, so a restart or a second wake can never send a second reply
for the same outcome, while a task that fails, is resumed (``attempt`` + 1) and
ends again gets the one reply its new outcome is owed.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from typing import Any

from . import task_intake, task_measures
from .audit_ledger import _iso_utc, _ulid
from .cycle_window import cycle_window
from .work_kind_ledger import ReplyOnce, SpendMeter, StateRecord, require_cents
from .work_kind_take import guard_release, release_table

STATES = ("submitted", "running", "held", "delivered", "failed")
TERMINAL = frozenset({"delivered", "failed"})
#: A move INTO one of these states with no reason of its own clears the reason
#: an earlier hold or failure left on the row (medchron_ledger, #3097): a
#: resumed task delivered with its failure reason still on the row had the
#: DELIVER turn tell the firm about refusals the filed document never had.
REASON_CLEARING = frozenset({"running", "delivered"})
AUDIT_TYPE = {
    "submitted": "DEMAND_TASK_SUBMITTED",
    "running": "DEMAND_TASK_RUNNING",
    "held": "DEMAND_TASK_HELD",
    "delivered": "DEMAND_TASK_DELIVERED",
    "failed": "DEMAND_TASK_FAILED",
}
_ALLOWED_NEXT = {
    "submitted": {"running", "held", "failed"},
    "running": {"held", "delivered", "failed"},
    "held": {"failed"},
    "delivered": set(),
    # A resume: a person asked for it through the root-only verb, with a reason.
    "failed": {"running"},
}
#: The release edge (``work_kind_take.release_table``, 2026-12-11): the firm's workspace gives a demand it took
#: back to the kind gate's wait, ``submitted`` with its ``task_for_workspace: <key>`` note
#: (``tasks.demand.workspace_task``). Off the table above, and illegal, word for word, for any row the
#: workspace did not take: the old route's running row carries no ``workrunner`` reason.
RELEASE_EDGE = ("running", "submitted")
DELIVERABLES = ("gap_audit", "demand")
ALLOWANCE_KEY = "demand_allowance_per_cycle"
SKILL_NAME = "demand-letter-drafter"
MAX_REQUEST_TEXT = 20_000

_UUID = re.compile(r"^[0-9a-fA-F-]{32,40}$")
_EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,190}\.[A-Za-z]{2,}$")
_MATTER_NUMBER = re.compile(r"^[A-Za-z0-9 ._-]{1,64}$")
_MESSAGE_ID = re.compile(r"^<?[^\s<>]{3,500}@[^\s<>]{1,250}>?$")

CREATE_SQL = (
    "CREATE TABLE IF NOT EXISTS demand_tasks ("
    "id TEXT PRIMARY KEY, "
    "created_at TEXT NOT NULL, "
    "updated_at TEXT NOT NULL, "
    "state TEXT NOT NULL, "
    "matter_id TEXT NOT NULL, "
    "matter_number TEXT NOT NULL, "
    "file_to_matter_id TEXT NOT NULL, "
    "requester TEXT NOT NULL, "
    "request_ref TEXT NOT NULL, "
    "envelope_digest TEXT NOT NULL, "
    "cents INTEGER NOT NULL DEFAULT 0, "
    "reason TEXT, "
    "folder_id TEXT, "
    "delivery_json TEXT, "
    "reply_sent_at TEXT, "
    "attempt INTEGER NOT NULL DEFAULT 1, "
    "reply_key TEXT"
    ")"
)
CREATE_INDEX_SQL = "CREATE INDEX IF NOT EXISTS idx_demand_tasks_created ON demand_tasks(created_at)"
#: One task per request email (the idempotency key).
#: One task per request email, except a person's re-run of a finished task,
#: which carries the same email and names the task it supersedes. The first
#: version of this index keyed on request_ref alone and is dropped on upgrade.
DROP_OLD_UNIQUE_REF_SQL = "DROP INDEX IF EXISTS uq_demand_tasks_request_ref"
CREATE_UNIQUE_REF_SQL = (
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_demand_tasks_request_ref_rerun "
    "ON demand_tasks(request_ref, ifnull(supersedes, ''))"
)
#: Columns added after the first version of the table; each tolerated when present.
ALTERS = (
    "ALTER TABLE demand_tasks ADD COLUMN attempt INTEGER NOT NULL DEFAULT 1",
    "ALTER TABLE demand_tasks ADD COLUMN reply_key TEXT",
    "ALTER TABLE demand_tasks ADD COLUMN supersedes TEXT",
)
CREATE_SPEND_SQL = (
    "CREATE TABLE IF NOT EXISTS demand_spend (task_id TEXT NOT NULL, at TEXT NOT NULL, cents INTEGER NOT NULL)"
)
CREATE_SPEND_INDEX_SQL = "CREATE INDEX IF NOT EXISTS idx_demand_spend_at ON demand_spend(at)"
IN_FLIGHT = ("submitted", "running")
#: A reason's leading code (``<snake_case_code>: ``), cut from the agent's view.
_REASON_CODE = re.compile(r"\A[a-z][a-z0-9_]{0,63}: ")
PROJECTION = (
    "id",
    "created_at",
    "updated_at",
    "state",
    "matter_id",
    "matter_number",
    "file_to_matter_id",
    "requester",
    "cents",
    "reason",
    "folder_id",
    "reply_sent_at",
)


class EnvelopeError(ValueError):
    """A request the ledger will not queue. The message names the field."""


class SubmitRefused(ValueError):
    """A valid request the ledger will not queue NOW (a duplicate, a task
    already on the matter, the cycle's allowance spent). ``job_id`` names the
    task it collided with, when there is one."""

    def __init__(self, message: str, task_id: str | None = None) -> None:
        super().__init__(message)
        self.task_id = task_id


def digest(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _matter(raw: Any, field: str) -> dict[str, str]:
    if not isinstance(raw, dict) or set(raw) != {"id", "number"}:
        raise EnvelopeError(f"{field} must be {{id, number}}")
    mid, number = raw["id"], raw["number"]
    if not (isinstance(mid, str) and _UUID.match(mid)):
        raise EnvelopeError(f"{field}.id must be the matter's id")
    if not (isinstance(number, str) and _MATTER_NUMBER.match(number)):
        raise EnvelopeError(f"{field}.number must be the matter number")
    return {"id": mid, "number": number}


def validate_envelope(req: Any) -> dict[str, Any]:
    """The envelope exactly as the runner will read it, or ``EnvelopeError``."""
    keys = {"matter", "file_to", "requested_by", "request_ref", "request_text", "deliverables"}
    if not isinstance(req, dict) or set(req) != keys:
        raise EnvelopeError(f"a demand envelope carries exactly {sorted(keys)}")
    matter = _matter(req["matter"], "matter")
    file_to = _matter(req["file_to"], "file_to") if req["file_to"] is not None else None
    who = req["requested_by"]
    if not (isinstance(who, str) and _EMAIL.match(who)):
        raise EnvelopeError("requested_by must be the requester's email address")
    ref = req["request_ref"]
    if not (isinstance(ref, str) and _MESSAGE_ID.match(ref)):
        raise EnvelopeError("request_ref must be the request email's internetMessageId")
    text = req["request_text"]
    if not (isinstance(text, str) and text.strip() and len(text) <= MAX_REQUEST_TEXT):
        raise EnvelopeError(f"request_text must be the request verbatim, 1 to {MAX_REQUEST_TEXT} characters")
    wanted = req["deliverables"]
    if not isinstance(wanted, list) or not wanted or any(d not in DELIVERABLES for d in wanted):
        raise EnvelopeError(f"deliverables must be drawn from {list(DELIVERABLES)}")
    return {
        "matter": matter,
        "file_to": file_to,
        "requested_by": who.strip().lower(),
        "request_ref": ref,
        "request_text": text,
        "deliverables": sorted(set(wanted), key=DELIVERABLES.index),
    }


class DemandLedger(StateRecord, ReplyOnce, SpendMeter):
    """The demand kind on the shared ledger (``work_kind_ledger``): its tables, its
    DDL, its cents check and its UPDATE."""

    TASKS = "demand_tasks"
    SPEND = "demand_spend"

    def _create(self, conn: sqlite3.Connection) -> None:
        conn.execute(CREATE_SQL)
        for alter in ALTERS:
            try:
                conn.execute(alter)
            except sqlite3.OperationalError:
                pass  # the column is already there
        conn.execute(CREATE_INDEX_SQL)
        conn.execute(DROP_OLD_UNIQUE_REF_SQL)
        conn.execute(CREATE_UNIQUE_REF_SQL)
        conn.execute(CREATE_SPEND_SQL)
        conn.execute(CREATE_SPEND_INDEX_SQL)

    # -- the cycle's count -------------------------------------------------
    def allowance(
        self,
        allowance: int | None,
        now: str | None = None,
        anchor_day: int | None = None,
        effective_from: str | None = None,
        exclude: str = "",
    ) -> dict[str, Any]:
        """Demands used and remaining this cycle, without ``exclude`` (the task
        asking, so it never counts against its own slot). Unauthored is
        ``authored: False`` with nothing remaining: the fail-closed answer."""
        window = cycle_window(now or _iso_utc(), anchor_day, effective_from)
        conn = self._connect()
        try:
            used = self._used(conn, window.start, window.end, exclude)
        finally:
            conn.close()
        out = {"unit": "demands", "used": used, "cycle": window.label, "cycle_start": window.start}
        if allowance is None:
            return {**out, "allowance": None, "remaining": 0, "authored": False}
        return {**out, "allowance": allowance, "remaining": max(0, allowance - used), "authored": True}

    @staticmethod
    def _used(conn: sqlite3.Connection, start: str, end: str, exclude: str = "") -> int:
        return conn.execute(
            "SELECT COUNT(*) AS n FROM demand_tasks WHERE created_at >= ? AND created_at < ? AND id != ? "
            "AND (state IN ('submitted','running') OR cents > 0)",
            (start, end, exclude),
        ).fetchone()["n"]

    # -- intake ------------------------------------------------------------
    def active_on_matter(self, matter_id: str) -> str | None:
        """An unfinished demand task on this matter, which a second submit would duplicate."""
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT id FROM demand_tasks WHERE matter_id=? AND state NOT IN ('delivered','failed','held') "
                "ORDER BY created_at DESC LIMIT 1",
                (matter_id,),
            ).fetchone()
            return row["id"] if row else None
        finally:
            conn.close()

    def submit(
        self,
        envelope: dict[str, Any],
        *,
        allowance: int | None = None,
        anchor_day: int | None = None,
        effective_from: str | None = None,
        supersedes: str | None = None,
    ) -> str:
        """Row, then queue file, so an envelope on disk always has its row.

        ``supersedes`` makes this a RE-RUN of that finished task: the same email
        may queue again, once per superseded task, with every other check intact.

        The duplicate, the matter and (when ``allowance`` is given) the cycle
        are re-checked inside one ``BEGIN IMMEDIATE``, so concurrent submits
        serialize on the database lock and only one can take a slot.
        ``SubmitRefused`` when one of them says no."""
        env = validate_envelope(envelope)
        task_id = _ulid()
        now = _iso_utc()
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            if supersedes is None:
                dup = conn.execute("SELECT id FROM demand_tasks WHERE request_ref=?", (env["request_ref"],)).fetchone()
            else:
                dup = conn.execute("SELECT id FROM demand_tasks WHERE supersedes=?", (supersedes,)).fetchone()
            if dup is not None and not task_intake.handing():  # routing while handing: the workspace's agent judges
                conn.rollback()
                raise SubmitRefused(f"that request email already queued demand job {dup['id']}", dup["id"])
            twin = conn.execute(
                "SELECT id FROM demand_tasks WHERE matter_id=? AND state NOT IN ('delivered','failed','held') "
                "ORDER BY created_at DESC LIMIT 1",
                (env["matter"]["id"],),
            ).fetchone()
            if twin is not None and not task_intake.handing():
                conn.rollback()
                raise SubmitRefused(f"a demand on this matter is already underway as job {twin['id']}", twin["id"])
            counted: dict[str, int] | None = None
            if allowance is not None:
                window = cycle_window(now, anchor_day, effective_from)
                used = self._used(conn, window.start, window.end)
                # The count as it stood goes on the task's row (task_measures.py); under the
                # seat's ``limits.mode: proceed`` a demand past it is queued all the same.
                counted = {"count_allowance": allowance, "count_used": used}
                if used >= allowance and not task_measures.lifted():
                    conn.rollback()
                    raise SubmitRefused(
                        f"this cycle's demand allowance is spent ({used} of {allowance} in {window.label})"
                    )
            # Every check passed: a firm's request goes to the workspace here, with the matter id its check took.
            task_intake.at_create(conn, {"matter_id": env["matter"]["id"]})
            conn.execute(
                "INSERT INTO demand_tasks (id, created_at, updated_at, state, matter_id, matter_number, "
                "file_to_matter_id, requester, request_ref, envelope_digest, supersedes) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (
                    task_id,
                    now,
                    now,
                    "submitted",
                    env["matter"]["id"],
                    env["matter"]["number"],
                    (env["file_to"] or env["matter"])["id"],
                    env["requested_by"],
                    env["request_ref"],
                    digest(env),
                    supersedes,
                ),
            )
            if counted is not None:
                task_measures.write(conn, "demand", task_id, None, counted)
            conn.commit()
        finally:
            conn.close()
        queued = {**env, "task_id": task_id, "kind": "demand", "submitted_at": now}
        if supersedes:
            queued["supersedes"] = supersedes
        self._write_queue(task_id, queued)
        return task_id

    # -- reads -------------------------------------------------------------
    @staticmethod
    def project(row: dict[str, Any]) -> dict[str, Any]:
        """The row as the agent and console see it: no request text, no ref, and
        no leading reason code. The runner opened each reason with a code
        (``<code>: <sentence>``) for the miss collector; the agent
        writes the firm's held reply from this row, so the code never reaches it
        (review r38 P3). The full row (root's ``demand_task_status``) keeps it."""
        out = {k: row.get(k) for k in PROJECTION}
        reason = out.get("reason")
        if isinstance(reason, str):
            out["reason"] = _REASON_CODE.sub("", reason, count=1)
        delivery = json.loads(row["delivery_json"]) if row.get("delivery_json") else None
        out["files"] = (delivery or {}).get("files")
        return out

    # -- the runner's report -----------------------------------------------
    def _next(self) -> dict[str, Any]:
        """The kind's table of moves plus the release edge (``work_kind_take``)."""
        return release_table(_ALLOWED_NEXT, RELEASE_EDGE)

    def _guard(self, task_id: str, cur: sqlite3.Row, state: str, fields: dict[str, Any]) -> None:
        require_cents(fields)
        guard_release(task_id, cur, state, fields, RELEASE_EDGE)

    def _apply(
        self, conn: sqlite3.Connection, task_id: str, cur: sqlite3.Row, state: str, fields: dict[str, Any], now: str
    ) -> None:
        cents = fields.get("cents")
        resumed = cur["state"] == "failed" and state == "running"
        delivery = fields.get("delivery")
        # One fixed statement: each optional column is written only when
        # its flag is set, so nothing is composed into the SQL text.
        conn.execute(
            "UPDATE demand_tasks SET state=?, updated_at=?, "
            "attempt=attempt + CASE WHEN ? THEN 1 ELSE 0 END, "
            "cents=CASE WHEN ? THEN ? ELSE cents END, "
            "reason=CASE WHEN ? THEN ? ELSE reason END, "
            "folder_id=CASE WHEN ? THEN ? ELSE folder_id END, "
            "delivery_json=CASE WHEN ? THEN ? ELSE delivery_json END "
            "WHERE id=?",
            (
                state,
                now,
                resumed,
                "cents" in fields,
                cents,
                "reason" in fields or (state != cur["state"] and state in REASON_CLEARING),
                str(fields.get("reason") or "")[:500] or None,
                "folder_id" in fields,
                str(fields.get("folder_id") or "") or None,
                isinstance(delivery, dict),
                json.dumps(delivery, sort_keys=True) if isinstance(delivery, dict) else None,
                task_id,
            ),
        )


__all__ = [
    "ALLOWANCE_KEY",
    "AUDIT_TYPE",
    "DELIVERABLES",
    "PROJECTION",
    "RELEASE_EDGE",
    "SKILL_NAME",
    "STATES",
    "TERMINAL",
    "DemandLedger",
    "EnvelopeError",
    "SubmitRefused",
    "validate_envelope",
]
