"""Broker-owned ledger for litigation status jobs: one fresh status workbook of
the firm's open litigation matters (complaint filed, per-defendant service and
answer, next court date, case status, discovery both ways, each value citing
its document), filed to the firm's own library matter.

A sibling of ``drafting_ledger`` (it imports nothing from the drafting or
demand lanes on purpose, so a change there cannot move this lane's contract).
Its own tables (``litigation_jobs``, ``litigation_spend``) on the same audit db
file, the same broker writer, monotonic states:

    queued    -> running | held | failed
    running   -> held | delivered | failed
    held      -> failed         (also SMD's close: ``close`` below)
    failed    -> running        (a resume, root only, with a reason; never
                                 a job SMD closed)

WHAT EACH ENDING MEANS (the drafting lane's rule, unchanged): ``failed`` is OUR
machinery; it is resumable and the requester is told NOTHING (the reply
binding refuses it; SMD's shortfall alert carries it). ``held`` is a cause in
the firm's files or the request (an attorney with no open matters, a gate that
will not pass on what the files say); it is final and the requester is told.
``delivered`` is the filed workbook.

SMD'S CLOSE (2026-10-14). A held job SMD finished by hand (the deliverable
filed by us, the requester told by us) would otherwise sit ``held`` forever,
and a held job is replyable, so a late completion turn could still answer it.
``close`` moves it ``held -> failed`` once, with ``reason = "closed"`` (the
token work-health reads as decided work), SMD's own sentence in
``close_reason`` and the evidence id in ``close_ref``. ``failed`` is the
ending the reply binding refuses, and a closed job never moves again.

TWO TRIGGERS. ``request``: an administrator's email (the overlay sets the
requester and message ref from the verified inbound). ``scheduled``: the
weekday cron's pre_run (or root), with NO requester in the envelope; the
broker fills the requester from the skill's authored ``scheduled_recipients``
and the message ref as ``scheduled:<Pacific date>``, so the unique index on
``request_ref`` makes one scheduled job per Pacific date.

THE QUEUE FILE (``<queue>/<job_id>.json``) is the runner's input, exactly::

    {"kind": "litigation", "job_id", "trigger", "requester", "message_ref",
     "request_text", "scope", "file_to_matter_id", "file_to_matter_number",
     "folder_name"}

with ``scope`` one of ``{"all": true}``; staff id lists (the broker queues
them only when attorneys AND paralegals are named: the responsible attorney
and a Person Assisting must each match; root may queue one side alone); or
``{"people": {"names": [...], "requester": <email or null>}}``: every matter
the named people (and, for "my cases", the requester, found by email) hold any
staff role on, resolved by the runner against Smokeball's staff list.

THE RUNNER'S REPORT is counts and file metadata only (``REPORT_FIELDS``):
nothing in this ledger names a matter, a party or a date from a file.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from typing import Any

from . import job_intake, job_measures, litigation_handed
from .audit_ledger import _iso_utc, _ulid
from .litigation_scope import SCOPE_ID_KEYS, normalize as normalize_scope, scope_key
from .litigation_report import ACTS, REPORT_KEYS, EnvelopeError, asked_for, counts as _counts, plan as _plan
from .litigation_report import report_keys as _report_keys, writes as _writes
from .lane_ledger import RecentJobs, ReplyOnce, SpendMeter, StateRecord
from .lane_take import guard_release, release_table

STATES = ("queued", "running", "held", "delivered", "failed")
TERMINAL = frozenset({"delivered", "failed"})
#: The audit type each state writes. ``queued`` is the submit, so it writes
#: SUBMITTED (the vocabulary's word for the request edge in every lane).
AUDIT_TYPE = {
    "queued": "LITIGATION_TASK_SUBMITTED",
    "running": "LITIGATION_TASK_RUNNING",
    "held": "LITIGATION_TASK_HELD",
    "delivered": "LITIGATION_TASK_DELIVERED",
    "failed": "LITIGATION_TASK_FAILED",
}
_ALLOWED_NEXT = {
    "queued": {"running", "held", "failed"},
    "running": {"held", "delivered", "failed"},
    "held": {"failed"},
    "delivered": set(),
    "failed": {"running"},
}
#: The release edge (``lane_take.release_table``, 2026-12-12): the firm's workspace gives a job it took back
#: to the lane gate's wait, ``queued`` with its ``lane_unproven: <key>`` note
#: (``jobs.litigation.workspace_job``). Off the table above, and illegal, word for word, for any row the
#: workspace did not take: the old route's running row carries no ``workrunner`` reason.
RELEASE_EDGE = ("running", "queued")
TRIGGERS = ("request", "scheduled")
SKILL_NAME = "litigation-status"
KIND = "litigation"
MAX_REQUEST_TEXT = 20_000
#: The integer counts the runner reports. Counts only: never a matter fact.
COUNT_FIELDS = ("matters_total", "matters_reread", "flags_new")
#: Everything a record may carry besides the state.
REPORT_FIELDS = ("cents", "reason", "stage", "folder_id", "files", "counts", "writes", "plan", *COUNT_FIELDS)


_UUID = re.compile(r"^[0-9a-fA-F-]{32,40}$")
_EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,190}\.[A-Za-z]{2,}$")
_MATTER_NUMBER = re.compile(r"^[A-Za-z0-9 ._-]{1,64}$")
_MESSAGE_ID = re.compile(r"^<?[^\s<>]{3,500}@[^\s<>]{1,250}>?$")
_SCHEDULED_REF = re.compile(r"^scheduled:\d{4}-\d{2}-\d{2}$")
_FOLDER = re.compile(r"^[A-Za-z0-9 ._()-]{1,80}$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")

CREATE_SQL = (
    "CREATE TABLE IF NOT EXISTS litigation_jobs ("
    "id TEXT PRIMARY KEY, "
    "created_at TEXT NOT NULL, "
    "updated_at TEXT NOT NULL, "
    "state TEXT NOT NULL, "
    "trigger TEXT NOT NULL, "
    "requester TEXT NOT NULL, "
    "request_ref TEXT NOT NULL, "
    "scope_key TEXT NOT NULL, "
    "scope_json TEXT NOT NULL, "
    "file_to_matter_id TEXT NOT NULL, "
    "envelope_digest TEXT NOT NULL, "
    "stage TEXT, "
    "cents INTEGER NOT NULL DEFAULT 0, "
    "matters_total INTEGER, "
    "matters_reread INTEGER, "
    "flags_new INTEGER, "
    "reason TEXT, "
    "folder_id TEXT, "
    "delivery_json TEXT, "
    "reply_sent_at TEXT, "
    "attempt INTEGER NOT NULL DEFAULT 1, "
    "reply_key TEXT, "
    "close_reason TEXT, "
    "close_ref TEXT, "
    "report TEXT, "
    "counts_json TEXT, "
    "reassign_json TEXT, "
    "over_allowance_ref TEXT, "
    "folder_name TEXT, "
    "handed INTEGER, "
    "plan_json TEXT, "
    "ask_id TEXT, "
    "ask_until REAL, "
    "answers_ask TEXT, "
    "asked_json TEXT"
    ")"
)
#: Columns added after the table first shipped: (name, type), added on upgrade.
#: ``reassign_json`` (2026-10-24): a staff reassignment's names as the request
#: gave them, so a ``staff_unresolved`` reply can only name one of them
#: (fixed_wording). ``over_allowance_ref`` (2026-10-24): SMD's evidence that a
#: status list past the cycle's included lists was quoted and accepted (root's
#: submit only); the lane's allowance check lets that one job run.
#: ``folder_name`` (2026-11-04): the authored folder the job was submitted to
#: file into, so the delivered reply names the folder the job used, never one
#: re-read from settings that may have changed since (fixed_wording). ``handed`` (2026-12-25): 1 on the row of a
#: list the firm's workspace makes, whose request is its hand-over row's (litigation_handed.py).
#: 2026-12-28, a staff reassignment's yes (litigation_asks.py): ``plan_json`` is the first run's list, ``ask_id`` the
#: act that asks an administrator about it and ``ask_until`` when that act ends; ``answers_ask`` is on the job a yes
#: queued, and names the act it answered. ``asked_json``: the report's own values (its workbooks, or the columns a
#: status list is limited to), ``{}`` when it has none, or the words a reassignment was asked for with; NULL is a row from before they were kept.
ADDED_COLUMNS = (
    ("close_reason", "TEXT"),
    ("close_ref", "TEXT"),
    ("report", "TEXT"),
    ("counts_json", "TEXT"),
    ("reassign_json", "TEXT"),
    ("over_allowance_ref", "TEXT"),
    ("folder_name", "TEXT"),
    ("handed", "INTEGER"),
    ("plan_json", "TEXT"),
    ("ask_id", "TEXT"),
    ("ask_until", "REAL"),
    ("answers_ask", "TEXT"),
    ("asked_json", "TEXT"),
)
# The ALTER TABLE below formats these into DDL (which takes no bound
# parameters); this keeps them plain identifiers and types, so it stays safe.
assert all(re.fullmatch(r"[a-z_]+", n) and re.fullmatch(r"[A-Z]+", k) for n, k in ADDED_COLUMNS)
#: What SMD's close writes as the row's (and the audit row's) reason: a token,
#: never a sentence. ``work_health._CLOSED_REASONS`` reads it as decided work.
CLOSED_REASON = "closed"
#: The evidence a close cites: a crane_verify id or an audit row id (a ULID).
CLOSE_REF = re.compile(r"^(vfy_)?[0-9A-HJKMNP-TV-Z]{26}$")
CREATE_INDEX_SQL = "CREATE INDEX IF NOT EXISTS idx_litigation_jobs_created ON litigation_jobs(created_at)"
#: One live job per request email, and (``scheduled:<date>``) one scheduled job
#: per Pacific date. A FAILED job of a requested run does not hold the email
#: (2026-10-13, A&P): it delivered nothing and the firm was told nothing, so
#: its email asking again is a legitimate fresh request, and before this the
#: only way forward for a request whose run died was a resume of that exact
#: scope. Scheduled refs keep the old rule: the cron's pre_run may tick again
#: the same day, and one scheduled job per date is the point of the ref.
#: The pre-2026-10-13 full index is dropped on upgrade.
DROP_OLD_UNIQUE_REF_SQL = "DROP INDEX IF EXISTS uq_litigation_jobs_request_ref"
CREATE_UNIQUE_REF_SQL = (
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_litigation_jobs_request_ref_live ON litigation_jobs(request_ref) "
    "WHERE NOT (state = 'failed' AND trigger = 'request')"
)
#: One job per yes: an act never queues two moves.
CREATE_UNIQUE_ANSWER_SQL = (
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_litigation_jobs_answers_ask ON litigation_jobs(answers_ask) "
    "WHERE answers_ask IS NOT NULL"
)
#: An unfinished job for the same scope. A move is compared with moves only: a list being made moves nothing.
_TWIN_SQL = (
    "SELECT id FROM litigation_jobs WHERE scope_key=? AND state IN ('queued','running') "
    "AND (NOT ? OR json_extract(reassign_json, '$.approved') IS NOT NULL) ORDER BY created_at DESC LIMIT 1"
)
CREATE_SPEND_SQL = (
    "CREATE TABLE IF NOT EXISTS litigation_spend (job_id TEXT NOT NULL, at TEXT NOT NULL, cents INTEGER NOT NULL)"
)
CREATE_SPEND_INDEX_SQL = "CREATE INDEX IF NOT EXISTS idx_litigation_spend_at ON litigation_spend(at)"
UNFINISHED = ("queued", "running")
#: The reads a reassignment's yes needs (litigation_asks.py).
ASK_READS = {
    "waiting": "SELECT * FROM litigation_jobs WHERE report='reassign' AND state='held' AND ask_id IS NOT NULL "
    "ORDER BY created_at DESC",
    "of_ask": "SELECT * FROM litigation_jobs WHERE report='reassign' AND ask_id=?",
    "asked": "SELECT * FROM litigation_jobs WHERE report='reassign' AND ask_id IS NOT NULL ORDER BY created_at DESC",
    "answering": "SELECT * FROM litigation_jobs WHERE answers_ask=?",
    "since": "SELECT * FROM litigation_jobs WHERE report='reassign' AND created_at > ? ORDER BY created_at DESC",
}
PROJECTION = tuple(
    "created_at updated_at state trigger requester stage cents matters_total matters_reread flags_new reason "
    "folder_id reply_sent_at".split()
)


class SubmitRefused(ValueError):
    """A valid request the ledger will not queue NOW."""

    def __init__(self, message: str, job_id: str | None = None) -> None:
        super().__init__(message)
        self.job_id = job_id


class UnapprovedMove(ValueError):
    """A move from a release that asked for no yes: it never starts."""


def approved(spec: dict[str, Any] | None) -> dict[str, Any] | None:
    """The list a reassignment's yes approved; None on the run that makes the list, and on every other report."""
    return (spec or {}).get("approved")


def digest(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def validate_envelope(req: Any) -> dict[str, Any]:
    """The RESOLVED envelope (the broker's, after requester fill-in and
    attorney resolution), normalized, or ``EnvelopeError``."""
    keys = {
        "trigger",
        "requester",
        "message_ref",
        "request_text",
        "scope",
        "file_to_matter_id",
        "file_to_matter_number",
        "folder_name",
    }
    if not isinstance(req, dict) or set(req) - REPORT_KEYS != keys:
        raise EnvelopeError(f"a litigation envelope carries exactly {sorted(keys)}, plus a report's own keys")
    extra = _report_keys(req)
    trigger = req["trigger"]
    if trigger not in TRIGGERS:
        raise EnvelopeError(f"trigger must be one of {list(TRIGGERS)}")
    who = req["requester"]
    if not (isinstance(who, str) and _EMAIL.match(who)):
        raise EnvelopeError("requester must be the requester's email address")
    ref = req["message_ref"]
    pattern = _SCHEDULED_REF if trigger == "scheduled" else _MESSAGE_ID
    if not (isinstance(ref, str) and pattern.match(ref)):
        raise EnvelopeError(
            "message_ref must be scheduled:<YYYY-MM-DD>"
            if trigger == "scheduled"
            else "message_ref must be the request email's internetMessageId"
        )
    text = req["request_text"]
    if not (isinstance(text, str) and text.strip() and len(text) <= MAX_REQUEST_TEXT):
        raise EnvelopeError(f"request_text must be the request verbatim, 1 to {MAX_REQUEST_TEXT} characters")
    mid, number = req["file_to_matter_id"], req["file_to_matter_number"]
    if not (isinstance(mid, str) and _UUID.match(mid)):
        raise EnvelopeError("file_to_matter_id must be the library matter's id")
    if not (isinstance(number, str) and _MATTER_NUMBER.match(number)):
        raise EnvelopeError("file_to_matter_number must be the library matter number")
    folder = req["folder_name"]
    if not (isinstance(folder, str) and _FOLDER.match(folder.strip())):
        raise EnvelopeError("folder_name must be the authored folder name")
    return {
        "trigger": trigger,
        "requester": who.strip().lower(),
        "message_ref": ref,
        "request_text": text,
        "scope": normalize_scope(req["scope"]),
        "file_to_matter_id": mid.strip().lower(),
        "file_to_matter_number": number,
        "folder_name": folder.strip(),
        **extra,
    }


def _key(env: dict[str, Any]) -> str:
    return scope_key({**env["scope"], **({"report": env["report"]} if env.get("report") else {})})


def queue_record(env: dict[str, Any], job_id: str) -> dict[str, Any]:
    """The runner's job file, from a validated envelope. Exactly these keys."""
    return {"kind": KIND, "job_id": job_id, **env}


def _files(raw: Any) -> list[dict[str, Any]]:
    """The runner's files list, reduced to the metadata the ledger keeps."""
    if not isinstance(raw, list):
        raise ValueError("files must be a list")
    out = []
    for f in raw[:20]:
        if not isinstance(f, dict):
            raise ValueError("each file must be an object")
        size = f.get("size")
        sha = str(f.get("sha256") or "")
        if not isinstance(size, int) or isinstance(size, bool) or size < 0 or not _SHA256.match(sha):
            raise ValueError("each file carries an integer size and a sha256")
        out.append(
            {
                "role": str(f.get("role") or "")[:40],
                "name": str(f.get("name") or "")[:200],
                "size": size,
                "sha256": sha,
                "file_id": str(f.get("file_id") or "")[:80],
            }
        )
    return out


def _checked(state: str, fields: dict[str, Any]) -> tuple[list[dict[str, Any]] | None, dict[str, int] | None]:
    """A record's fields checked: (files, counts), each None when absent."""
    if state not in STATES:
        raise ValueError(f"unknown state {state!r}")
    unknown = set(fields) - set(REPORT_FIELDS)
    if unknown:
        raise ValueError(f"litigation_job_record carries only {list(REPORT_FIELDS)}; got {sorted(unknown)}")
    for key in ("cents", *COUNT_FIELDS):
        value = fields.get(key)
        if key in fields and (not isinstance(value, int) or isinstance(value, bool) or value < 0):
            raise ValueError(f"{key} must be a non-negative int")
    if "plan" in fields and (state not in ("held", "delivered") or not _plan(fields["plan"])):
        raise ValueError("plan is a staff reassignment's list, once its first run ends")
    if "writes" in fields:  # a reassignment's writes: checked here, carried by the audit row only
        _writes(fields["writes"])
    files = _files(fields["files"]) if "files" in fields else None
    return files, (_counts(fields["counts"]) if "counts" in fields else None)


class LitigationLedger(StateRecord, ReplyOnce, RecentJobs, SpendMeter):
    """The litigation lane on the shared ledger (``lane_ledger``): its tables,
    its DDL, its report check, SMD's close and its UPDATE."""

    JOBS = "litigation_jobs"
    SPEND = "litigation_spend"

    def _create(self, conn: sqlite3.Connection) -> None:
        for sql in (
            CREATE_SQL,
            CREATE_INDEX_SQL,
            DROP_OLD_UNIQUE_REF_SQL,
            CREATE_UNIQUE_REF_SQL,
            CREATE_SPEND_SQL,
            CREATE_SPEND_INDEX_SQL,
        ):
            conn.execute(sql)
        have = {r["name"] for r in conn.execute("PRAGMA table_info(litigation_jobs)")}
        for name, kind in ADDED_COLUMNS:
            if name not in have:
                # name and kind come from ADDED_COLUMNS only (asserted plain identifiers at
                # import); DDL takes no bound parameters.
                # nosemgrep: python.lang.security.audit.formatted-sql-query.formatted-sql-query, python.sqlalchemy.security.sqlalchemy-execute-raw-query.sqlalchemy-execute-raw-query
                conn.execute(f"ALTER TABLE litigation_jobs ADD COLUMN {name} {kind}")
        conn.execute(CREATE_UNIQUE_ANSWER_SQL)

    def delivered_lists(self, start: str, end: str, exclude: str = "") -> int:
        """Status lists that reached delivery (filed) among jobs created in
        [start, end), without ``exclude``: the count the cycle's list allowance
        is metered on (2026-10-24). Held and failed jobs never count (a failed
        job resumed to delivery counts once, then), and neither does a
        deadlines report or a staff reassignment: the allowance is for status
        lists. A rehearsal has no row here at all. Keyed on ``created_at``,
        the instant every other lane's cycle count keys on, so the cycle a list
        belongs to is fixed when it is asked for. A list the firm's workspace is making holds its place from
        its first build until its request ends, so two lists are never both under; one whose last build stopped
        holds none."""
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT COUNT(*) AS n FROM litigation_jobs WHERE created_at >= ? AND created_at < ? AND id != ? "
                "AND COALESCE(report, 'status') = 'status' AND (state = 'delivered' OR "
                "(state = 'running' AND handed = 1 AND COALESCE(stage, '') != ?))",
                (start, end, exclude, litigation_handed.STOPPED),
            ).fetchone()
            return int(row["n"])
        finally:
            conn.close()

    def live_for_ref(self, ref: str, exclude: str) -> str | None:
        """Another job holding this request email (anything but a failed
        requested run), so a resume of a failed one cannot collide with a
        fresh submission the same email made since."""
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT id FROM litigation_jobs WHERE request_ref=? AND id != ? "
                "AND NOT (state = 'failed' AND trigger = 'request') LIMIT 1",
                (ref, exclude),
            ).fetchone()
            return row["id"] if row else None
        finally:
            conn.close()

    def unfinished_for_scope(self, key: str, move: bool = False) -> str | None:
        conn = self._connect()
        try:
            row = conn.execute(_TWIN_SQL, (key, move)).fetchone()
            return row["id"] if row else None
        finally:
            conn.close()

    def submit(
        self,
        envelope: dict[str, Any],
        *,
        over_allowance_ref: str | None = None,
        answers_ask: str | None = None,
        kept: dict[str, str] | None = None,
    ) -> str:
        """Row, then queue file, so a job file on disk always has its row. The
        duplicate-ref and same-scope checks run inside one write transaction.
        ``over_allowance_ref`` (root only, checked by the verb) rides the row,
        never the queue file, as do ``answers_ask``, the act a reassignment's yes answered, and ``kept``, the words one
        was asked for with and the list it changes."""
        env = validate_envelope(envelope)
        if over_allowance_ref is not None and not CLOSE_REF.match(str(over_allowance_ref)):
            raise EnvelopeError("over_allowance_ref must be a crane_verify id (vfy_<ULID>) or an audit row id (ULID)")
        key = _key(env)
        job_id = _ulid()
        now = _iso_utc()
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            dup = conn.execute(
                "SELECT id FROM litigation_jobs WHERE request_ref=? "
                "AND NOT (state = 'failed' AND trigger = 'request') ORDER BY created_at DESC LIMIT 1",
                (env["message_ref"],),
            ).fetchone()
            if dup is not None:
                conn.rollback()
                what = "today's scheduled run" if env["trigger"] == "scheduled" else "that request email"
                raise SubmitRefused(f"{what} already queued litigation job {dup['id']}", dup["id"])
            if env.get("report") not in ACTS:
                stamp = job_measures.STAMP if job_measures.lifted() else {}
                job_intake.at_create(conn, {"matter_id": env["file_to_matter_id"]}, {**env, **stamp})
            twin = conn.execute(_TWIN_SQL, (key, approved(env.get("reassign")) is not None)).fetchone()
            if twin is not None:
                conn.rollback()
                what = {"deadlines": "a deadlines report", "reassign": "a staff reassignment"}.get(
                    str(env.get("report")), "a status list"
                )
                raise SubmitRefused(f"{what} for the same scope is already underway as job {twin['id']}", twin["id"])
            self._insert(
                conn, job_id, now, env, over_allowance_ref=over_allowance_ref, answers_ask=answers_ask, kept=kept
            )
            conn.commit()
        finally:
            conn.close()
        try:
            self._write_queue(job_id, queue_record(env, job_id))
        except OSError as exc:
            self._never_queued(job_id, exc)
            raise
        return job_id

    def _never_queued(self, job_id: str, exc: OSError) -> None:
        """No job file was written, so nothing will ever run this row: it ends here, holding neither its scope nor the
        yes it answered."""
        conn = self._connect()
        try:
            conn.execute(
                "UPDATE litigation_jobs SET state='failed', updated_at=?, reason=?, answers_ask=NULL WHERE id=?",
                (_iso_utc(), f"unexpected: the job file could not be written ({type(exc).__name__})", job_id),
            )
            conn.commit()
        finally:
            conn.close()

    @staticmethod
    def _insert(
        conn: sqlite3.Connection,
        job_id: str,
        created: str,
        env: dict[str, Any],
        *,
        over_allowance_ref: str | None = None,
        handed: bool = False,
        answers_ask: str | None = None,
        kept: dict[str, str] | None = None,
    ) -> None:
        """The job's row from its validated envelope: ``queued``, or ``running`` when the workspace makes it."""
        conn.execute(
            "INSERT INTO litigation_jobs (id, created_at, updated_at, state, trigger, requester, request_ref, "
            "scope_key, scope_json, file_to_matter_id, envelope_digest, report, reassign_json, "
            "over_allowance_ref, folder_name, handed, answers_ask, asked_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                job_id,
                created,
                created,
                "running" if handed else "queued",
                env["trigger"],
                env["requester"],
                litigation_handed.ref(job_id) if handed else env["message_ref"],
                litigation_handed.ref(job_id) if handed else _key(env),
                json.dumps(env["scope"], sort_keys=True),
                env["file_to_matter_id"],
                digest(env),
                env.get("report") or "status",
                json.dumps(env["reassign"], sort_keys=True) if env.get("reassign") else None,
                over_allowance_ref,
                env["folder_name"],
                1 if handed else None,
                answers_ask,
                json.dumps(kept or asked_for(env), sort_keys=True),
            ),
        )

    def _early(self, job_id: str, state: str, fields: dict[str, Any]) -> dict[str, Any] | None:
        """The first record of a list the firm's workspace builds opens its row (litigation_handed.py)."""
        if state == "running" and self.read(job_id) is None:
            conn = self._connect()
            try:
                conn.execute("BEGIN IMMEDIATE")
                asked = litigation_handed.asked(conn, job_id)
                if asked is not None:
                    self._insert(conn, job_id, asked[0], validate_envelope(asked[1]), handed=True)
                conn.commit()
            finally:
                conn.close()
        return None

    def _move(self, cur: sqlite3.Row, state: str, fields: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        return litigation_handed.note(cur, state, fields)

    @staticmethod
    def project(row: dict[str, Any]) -> dict[str, Any]:
        """The row as the agent sees it: counts and the workbook's metadata, no
        request text, no message ref, no scope."""
        out: dict[str, Any] = {"job_id": row.get("id"), **{k: row.get(k) for k in PROJECTION}}
        out["report"] = row.get("report") or "status"
        out["counts"] = json.loads(row["counts_json"]) if row.get("counts_json") else {}
        delivery = json.loads(row["delivery_json"]) if row.get("delivery_json") else {}
        files = delivery.get("files") if isinstance(delivery, dict) else None
        workbook = next((f for f in files or [] if isinstance(f, dict) and f.get("role") == "workbook"), None)
        out["file"] = (
            {"name": workbook.get("name"), "size": workbook.get("size"), "sha256": workbook.get("sha256")}
            if workbook
            else None
        )
        out["files"] = [
            {"role": f.get("role"), "name": f.get("name"), "size": f.get("size")}
            for f in files or []
            if isinstance(f, dict)
        ]
        return out

    def _check(self, state: str, fields: dict[str, Any]) -> dict[str, Any]:
        """The fields with ``files`` and ``counts`` reduced to what the ledger keeps."""
        files, counts = _checked(state, fields)
        out = dict(fields)
        if "files" in fields:
            out["files"] = files
        if "counts" in fields:
            out["counts"] = counts
        return out

    def _next(self) -> dict[str, Any]:
        """The lane's table of moves plus the release edge (``lane_take``)."""
        return release_table(_ALLOWED_NEXT, RELEASE_EDGE)

    def _guard(self, job_id: str, cur: sqlite3.Row, state: str, fields: dict[str, Any]) -> None:
        self._closed_guard(job_id, cur, state)
        guard_release(job_id, cur, state, fields, RELEASE_EDGE)
        if state == "running" and cur["report"] == "reassign" and "approved" not in json.loads(cur["reassign_json"]):
            raise UnapprovedMove(f"job {job_id} was queued before a move waited for a yes; nobody was shown its list")

    def _apply(
        self, conn: sqlite3.Connection, job_id: str, cur: sqlite3.Row, state: str, fields: dict[str, Any], now: str
    ) -> None:
        files, counts = fields.get("files"), fields.get("counts")

        def text(key: str, limit: int) -> str | None:
            return str(fields.get(key) or "")[:limit] or None

        conn.execute(
            "UPDATE litigation_jobs SET state=?, updated_at=?, "
            "attempt=attempt + CASE WHEN ? THEN 1 ELSE 0 END, "
            "cents=CASE WHEN ? THEN ? ELSE cents END, "
            "matters_total=CASE WHEN ? THEN ? ELSE matters_total END, "
            "matters_reread=CASE WHEN ? THEN ? ELSE matters_reread END, "
            "flags_new=CASE WHEN ? THEN ? ELSE flags_new END, "
            "reason=CASE WHEN ? THEN ? ELSE reason END, "
            "stage=CASE WHEN ? THEN ? ELSE stage END, "
            "folder_id=CASE WHEN ? THEN ? ELSE folder_id END, "
            "delivery_json=CASE WHEN ? THEN ? ELSE delivery_json END, "
            "counts_json=CASE WHEN ? THEN ? ELSE counts_json END, "
            "plan_json=COALESCE(?, plan_json) "
            "WHERE id=?",
            (
                state,
                now,
                cur["state"] == "failed" and state == "running",
                "cents" in fields,
                fields.get("cents"),
                "matters_total" in fields,
                fields.get("matters_total"),
                "matters_reread" in fields,
                fields.get("matters_reread"),
                "flags_new" in fields,
                fields.get("flags_new"),
                "reason" in fields,
                text("reason", 500),
                "stage" in fields,
                text("stage", 40),
                "folder_id" in fields,
                text("folder_id", 120),
                files is not None,
                json.dumps({"files": files}, sort_keys=True) if files is not None else None,
                counts is not None,
                json.dumps(counts, sort_keys=True) if counts is not None else None,
                json.dumps(_plan(fields["plan"]), sort_keys=True) if "plan" in fields else None,
                job_id,
            ),
        )

    def asked(self, job_id: str, act_id: str | None, until: float | None) -> None:
        """The act that asks an administrator about a held list, on its row."""
        conn = self._connect()
        try:
            conn.execute(
                "UPDATE litigation_jobs SET ask_id=?, ask_until=?, updated_at=? WHERE id=? AND state='held'",
                (act_id, until, _iso_utc(), job_id),
            )
            conn.commit()
        finally:
            conn.close()

    def reassignments(self, where: str, *params: Any) -> list[dict[str, Any]]:
        """The staff reassignments one of ``ASK_READS`` selects, newest first."""
        conn = self._connect()
        try:
            rows = conn.execute(ASK_READS[where], params).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def close(self, job_id: str, reason: str, source_ref: str) -> dict[str, Any]:
        """SMD's close: ``held -> failed`` exactly once, in one write
        transaction (a second close, or a close of any other state, raises).
        Returns the row after, with ``prev_state``."""
        reason = str(reason or "").strip()
        if not reason:
            raise ValueError("a close requires a reason: what SMD did, and how the requester was told")
        if not CLOSE_REF.match(str(source_ref or "")):
            raise ValueError("a close requires source_ref: a crane_verify id (vfy_<ULID>) or an audit row id (ULID)")
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            cur = conn.execute("SELECT state FROM litigation_jobs WHERE id=?", (job_id,)).fetchone()
            if cur is None:
                conn.rollback()
                raise ValueError(f"no such job {job_id}")
            if cur["state"] != "held":
                conn.rollback()
                raise ValueError(f"job {job_id} is {cur['state']}; only a held job is closed by SMD")
            conn.execute(
                "UPDATE litigation_jobs SET state='failed', updated_at=?, reason=?, close_reason=?, close_ref=? "
                "WHERE id=? AND state='held'",
                (_iso_utc(), CLOSED_REASON, reason[:500], source_ref, job_id),
            )
            conn.commit()
            row = dict(conn.execute("SELECT * FROM litigation_jobs WHERE id=?", (job_id,)).fetchone())
            row["prev_state"] = cur["state"]
            return row
        finally:
            conn.close()


__all__ = [
    "AUDIT_TYPE",
    "CLOSED_REASON",
    "CLOSE_REF",
    "COUNT_FIELDS",
    "KIND",
    "PROJECTION",
    "REPORT_FIELDS",
    "SKILL_NAME",
    "RELEASE_EDGE",
    "STATES",
    "TERMINAL",
    "TRIGGERS",
    "EnvelopeError",
    "LitigationLedger",
    "SCOPE_ID_KEYS",
    "SubmitRefused",
    "UnapprovedMove",
    "approved",
    "queue_record",
    "scope_key",
    "validate_envelope",
]
