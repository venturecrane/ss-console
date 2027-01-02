"""Broker-owned ledger for drafting tasks: a litigation document (mediation brief,
propounded discovery, discovery responses, memo, deposition outline) a firm
administrator asks the Operator to draft, in the firm's authored house style.

A parallel copy of ``demand_ledger`` (the demand kind is live and owned
separately; this file imports nothing from it on purpose, so a change there
cannot move this kind's contract). Its own tables (``drafting_tasks``,
``drafting_spend``) on the same audit db file, the same broker writer, the
same monotonic states:

    submitted -> running | held | failed
    running   -> held | delivered | failed
    held      -> failed
    failed    -> running        (a resume, root only, with a reason)

WHAT EACH ENDING MEANS (carried from the demand kind, ss#3085 / ss#3087):
``failed`` is OUR machinery (truncation, an incomplete audit, a gate on our
own output, a render fault). It is resumable through ``drafting_task_resume``
and the requester is told NOTHING (the reply binding refuses it; SMD's
shortfall alert carries it). ``held`` is a cause in the FILE or the REQUEST
(the record lacks what the document needs, the request names no matter). It
is final and the requester is told why. ``delivered`` is the filed document.

THE SUBMIT ENVELOPE (``validate_envelope``), the verb payload:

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
    request_text      str (<= 20000)                    the request verbatim
    document_class    one of DOCUMENT_CLASSES
    cap_cents         int > 0, optional, ROOT ONLY      SMD's cost cap for this one
                                                        task, in cents. It can only
                                                        LOWER the firm's per-task
                                                        cap: the runner refuses the
                                                        task before any paid call
                                                        when it is above it (the
                                                        firm file is the runner's,
                                                        root:tasks 0640, unreadable
                                                        here). Absent: the firm's
                                                        cap alone (2026-11-24, a
                                                        $35 cap SMD could enforce
                                                        only by watching).

THE QUEUE FILE (``<queue>/<task_id>.json``), the runner's input, is the FLAT
shape the runner is built to (``queue_record``)::

    {"kind": "drafting", "job_id", "matter_id", "matter_number",
     "document_class", "requester", "message_ref", "request_text",
     "file_to_matter_id" | null, "file_to_matter_number" | null,
     "cap_cents"?: int}                    (only when the envelope set one)

THE ALLOWANCE is a COUNT of drafts per billing cycle (the firm's authored
``drafting_allowance_per_cycle``), on the chronology cycle's anchor, counted
exactly as demand counts: in flight (submitted, running) reserves a slot; a
finished task counts once it recorded cents. A row's cents never fall: a
later record of less (a resumed task that died without a verdict) keeps the
spend already recorded, so the row still counts and a re-record is not billed
twice.

SUBMIT IS ATOMIC: inside one ``BEGIN IMMEDIATE`` it re-checks that this
request email has not already queued this class, that no draft of the same
class is unfinished on the matter, and that the cycle has a draft left.

THE REPLY is once per (attempt, outcome), a compare-and-set on ``reply_key``.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from typing import Any

from records_contract import both_names

from core.recorder.ids import iso_utc as _iso_utc, ulid as _ulid
from . import task_intake, task_measures
from . import drafting_attachments, drafting_new_ask, drafting_progress, drafting_waiting
from .cycle_window import cycle_window
from .work_kind_ledger import RecentTasks, ReplyOnce, SpendMeter, StateRecord, require_cents

STATES = ("submitted", "running", "held", "delivered", "failed")
TERMINAL = frozenset({"delivered", "failed"})
#: A move INTO one of these states with no reason of its own clears the reason
#: an earlier hold or failure left on the row (medchron_ledger, #3097): a
#: resumed task delivered with its failure reason still on the row had the
#: DELIVER turn tell the firm about refusals the filed document never had.
REASON_CLEARING = frozenset({"running", "delivered"})
AUDIT_TYPE = {
    "submitted": "DRAFTING_TASK_SUBMITTED",
    "running": "DRAFTING_TASK_RUNNING",
    "held": "DRAFTING_TASK_HELD",
    "delivered": "DRAFTING_TASK_DELIVERED",
    "failed": "DRAFTING_TASK_FAILED",
}
_ALLOWED_NEXT = {
    "submitted": {"running", "held", "failed"},
    "running": {"held", "delivered", "failed"},
    "held": {"failed"},
    "delivered": set(),
    "failed": {"running"},
}
#: The document classes the kind of work can draft. A seat switches each on in the
#: skill's ``enabled_classes`` setting; one not listed there is refused.
DOCUMENT_CLASSES = (
    "mediation_brief",
    "discovery_set",
    "discovery_response",
    "memo",
    "depo_outline",
    "pleadings_chart",
    "osc_response",
)
#: How a refusal names a class to the requester.
CLASS_LABEL = {
    "mediation_brief": "a mediation brief",
    "discovery_set": "propounded discovery",
    "discovery_response": "discovery responses",
    "memo": "a memo",
    "depo_outline": "a deposition outline",
    "pleadings_chart": "a pleadings chart",
    "osc_response": "a response to an Order to Show Cause",
}
ALLOWANCE_KEY = "drafting_allowance_per_cycle"
CLASSES_KEY = "enabled_classes"
SKILL_NAME = "document-drafter"
MAX_REQUEST_TEXT = 20_000
#: The envelope's optional per-task cost cap, in cents (``validate_envelope``).
CAP_KEY = "cap_cents"

_UUID = re.compile(r"^[0-9a-fA-F-]{32,40}$")
_EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,190}\.[A-Za-z]{2,}$")
_MATTER_NUMBER = re.compile(r"^[A-Za-z0-9 ._-]{1,64}$")
_MESSAGE_ID = re.compile(r"^<?[^\s<>]{3,500}@[^\s<>]{1,250}>?$")
_ULID = re.compile(r"^[0-9A-HJKMNP-TV-Z]{26}$")
#: Revise mode (2026-11-04): a task that revises a delivered brief in place
#: names that task here. Added to an existing table by ``ensure_schema``.
REVISE_COLUMN = "revise_of"
ADD_REVISE_SQL = "ALTER TABLE drafting_tasks ADD COLUMN revise_of TEXT"

CREATE_SQL = (
    "CREATE TABLE IF NOT EXISTS drafting_tasks ("
    "id TEXT PRIMARY KEY, "
    "created_at TEXT NOT NULL, "
    "updated_at TEXT NOT NULL, "
    "state TEXT NOT NULL, "
    "matter_id TEXT NOT NULL, "
    "matter_number TEXT NOT NULL, "
    "file_to_matter_id TEXT NOT NULL, "
    "document_class TEXT NOT NULL, "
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
CREATE_INDEX_SQL = "CREATE INDEX IF NOT EXISTS idx_drafting_tasks_created ON drafting_tasks(created_at)"
#: One live task per (request email, class): one email may ask for two
#: documents. A FAILED task does not hold the email (2026-10-13, the litigation
#: kind's twin rule): it filed nothing and the firm was told nothing, so the
#: same email asked again is a legitimate fresh request. The pre-2026-10-13
#: full index is dropped on upgrade.
DROP_OLD_UNIQUE_REF_SQL = "DROP INDEX IF EXISTS uq_drafting_tasks_request_ref_class"
CREATE_UNIQUE_REF_SQL = (
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_drafting_tasks_request_ref_class_live "
    "ON drafting_tasks(request_ref, document_class) WHERE state != 'failed'"
)
CREATE_SPEND_SQL = (
    "CREATE TABLE IF NOT EXISTS drafting_spend (task_id TEXT NOT NULL, at TEXT NOT NULL, cents INTEGER NOT NULL)"
)
CREATE_SPEND_INDEX_SQL = "CREATE INDEX IF NOT EXISTS idx_drafting_spend_at ON drafting_spend(at)"
IN_FLIGHT = ("submitted", "running")
PROJECTION = (
    "id",
    "created_at",
    "updated_at",
    "state",
    "matter_id",
    "matter_number",
    "file_to_matter_id",
    "document_class",
    "requester",
    "cents",
    "reason",
    "folder_id",
    "reply_sent_at",
)


class EnvelopeError(ValueError):
    """A request the ledger will not queue. The message names the field."""


class SubmitRefused(ValueError):
    """A valid request the ledger will not queue NOW. ``job_id`` names the task
    it collided with, when there is one."""

    def __init__(
        self, message: str, task_id: str | None = None, *, underway: bool = False, partly_filed: bool = False
    ) -> None:
        super().__init__(message)
        self.task_id = task_id
        #: The collision is a draft still running on the matter, not this same email.
        self.underway = underway
        #: The collision is this email's own revision, failed after it filed some
        #: new versions: a fresh task would make the same changes again.
        self.partly_filed = partly_filed


def uploads_started(delivery_json: str | None) -> bool:
    """A failed revision's report says it had sent a new version of a filed
    file (the kind's ``uploads_started``, read from the task's ``versions.json``)."""
    try:
        report = json.loads(delivery_json) if delivery_json else {}
    except ValueError:
        return False
    return isinstance(report, dict) and report.get("uploads_started") is True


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


def validate_envelope(req: Any, *, unlisted: bool = False) -> dict[str, Any]:
    """The submit envelope, normalized, or ``EnvelopeError``. ``unlisted``: a ``document_class`` of "" (an ask
    naming none of the listed documents) is admitted; the broker passes it only for an ask it hands to the
    firm's workspace, and the ledger only while handing (:func:`task_intake.handing`), so no seat task is ever
    written without a class."""
    keys = {"matter", "file_to", "requested_by", "request_ref", "request_text", "document_class"}
    # The sentence is the model's to correct its call by; cap_cents, root's own,
    # is left out of it (the frozen verb goldens hold its wording).
    if not isinstance(req, dict) or not keys <= set(req) <= keys | {"attachments", "revise_of", CAP_KEY}:
        raise EnvelopeError(
            f"a drafting envelope carries exactly {sorted(keys)}, and optionally attachments (and, from root, revise_of)"
        )
    cap = req.get(CAP_KEY)
    if CAP_KEY in req and not (isinstance(cap, int) and not isinstance(cap, bool) and cap > 0):
        raise EnvelopeError(f"{CAP_KEY} must be a whole number of cents above zero when present")
    if "revise_of" in req and not (isinstance(req["revise_of"], str) and _ULID.match(req["revise_of"])):
        raise EnvelopeError("revise_of must be the delivered drafting task's id")
    try:
        attachments = drafting_attachments.validate(req["attachments"]) if req.get("attachments") else []
    except drafting_attachments.AttachmentError as exc:
        raise EnvelopeError(str(exc)) from None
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
    klass = req["document_class"]
    if klass not in DOCUMENT_CLASSES and not (unlisted and klass == ""):
        raise EnvelopeError(f"document_class must be one of {list(DOCUMENT_CLASSES)}")
    out = {
        "matter": matter,
        "file_to": file_to,
        "requested_by": who.strip().lower(),
        "request_ref": ref,
        "request_text": text,
        "document_class": klass,
    }
    if attachments:  # absent unless the request email carried Word documents
        out["attachments"] = attachments
    if CAP_KEY in req:  # absent unless SMD capped this one task
        out[CAP_KEY] = cap
    return out


def queue_record(env: dict[str, Any], task_id: str, revise: dict[str, Any] | None = None) -> dict[str, Any]:
    """The runner's task file, from a validated envelope. Exactly these keys,
    plus ``revise`` (the broker's resolution of the brief to revise) when the
    task revises a delivered brief."""
    file_to = env["file_to"]
    extra: dict[str, Any] = {"attachments": env["attachments"]} if env.get("attachments") else {}
    if CAP_KEY in env:
        extra[CAP_KEY] = env[CAP_KEY]
    if revise is not None:
        extra["revise"] = revise
    return {
        **extra,
        "kind": "drafting",
        "task_id": task_id,
        "matter_id": env["matter"]["id"],
        "matter_number": env["matter"]["number"],
        "document_class": env["document_class"],
        "requester": env["requested_by"],
        "message_ref": env["request_ref"],
        "request_text": env["request_text"],
        "file_to_matter_id": file_to["id"] if file_to else None,
        "file_to_matter_number": file_to["number"] if file_to else None,
    }


#: The delivery report's lists the DELIVER turn names. The runner may send each
#: inside ``delivery`` or as a top-level field of the record; either lands in
#: the stored delivery, so the projection has one place to read them from.
REPORT_LISTS = ("markers", "caption_discrepancies", "caption_corrections", "additions_not_covered")


def incoming_delivery(fields: dict[str, Any]) -> dict[str, Any] | None:
    """``fields["delivery"]`` with any top-level report list folded in, or None
    when the record carries neither."""
    raw = fields.get("delivery")
    delivery = dict(raw) if isinstance(raw, dict) else {}
    for key in REPORT_LISTS:
        if isinstance(fields.get(key), list):
            delivery[key] = fields[key]
    return delivery if (isinstance(raw, dict) or delivery) else None


def merged_delivery(stored_json: str | None, fields: dict[str, Any]) -> dict[str, Any] | None:
    """The stored delivery report with this record's report merged over it
    (incoming keys win), or None when the record carries no report. A note
    that brings only the markers never erases the files already stored."""
    incoming = incoming_delivery(fields)
    if incoming is None:
        return None
    try:
        stored = json.loads(stored_json) if stored_json else {}
    except ValueError:
        stored = {}
    return {**(stored if isinstance(stored, dict) else {}), **incoming}


#: The newest read-back by id of a drafting task's filed files (the daemon's ``DELIVERY_PROVEN`` audit row): read
#: by ``proven_files``.
PROVEN_SQL = (
    "SELECT metadata FROM audit_log WHERE action_type='DELIVERY_PROVEN' "  # noqa: S608 - the names are the contract's own
    f"AND {both_names.sql('work_kind')}='drafting' AND {both_names.sql('task_id')}=? "
    "ORDER BY rowid DESC LIMIT 1"
)


def pair_proven(files: Any, proven: Any) -> list[dict[str, Any]] | None:
    """A delivery report's files (names and roles) paired, in manifest order, with their read-back by id (ids and
    hashes), each pair agreeing on size: {role, file_id, name, size, sha256} each. None when they cannot be
    paired (never a guess)."""
    if not isinstance(files, list) or not isinstance(proven, list) or len(proven) != len(files) or not files:
        return None
    out = []
    for f, p in zip(files, proven):
        if not (isinstance(f, dict) and isinstance(p, dict)) or int(f.get("size") or -1) != int(p.get("size") or -2):
            return None
        if not (p.get("file_id") and re.fullmatch(r"[0-9a-f]{64}", str(p.get("sha256") or ""))):
            return None
        out.append(
            {
                "role": str(f.get("role") or ""),
                "file_id": str(p["file_id"]),
                "name": str(f.get("name") or ""),
                "size": int(p["size"]),
                "sha256": str(p["sha256"]),
            }
        )
    return out


class DraftingLedger(StateRecord, ReplyOnce, RecentTasks, SpendMeter):
    """The drafting kind on the shared ledger (``work_kind_ledger``): its tables,
    its DDL, its cents check and its UPDATE."""

    TASKS = "drafting_tasks"
    SPEND = "drafting_spend"

    def _create(self, conn: sqlite3.Connection) -> None:
        conn.execute(CREATE_SQL)
        conn.execute(CREATE_INDEX_SQL)
        conn.execute(DROP_OLD_UNIQUE_REF_SQL)
        conn.execute(CREATE_UNIQUE_REF_SQL)
        conn.execute(CREATE_SPEND_SQL)
        conn.execute(CREATE_SPEND_INDEX_SQL)
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(drafting_tasks)")}
        if REVISE_COLUMN not in cols:
            conn.execute(ADD_REVISE_SQL)
        drafting_progress.ensure(conn)  # the progress note's columns (2026-11-24)
        drafting_new_ask.ensure(conn)  # the request's words, to tell a new ask from a change
        drafting_waiting.ensure(conn)  # a change kept waiting for a draft still running (2026-12-02)

    # -- the cycle's count -------------------------------------------------
    def allowance(
        self,
        allowance: int | None,
        now: str | None = None,
        anchor_day: int | None = None,
        effective_from: str | None = None,
        exclude: str = "",
    ) -> dict[str, Any]:
        """Drafts used and remaining this cycle, without ``exclude``.
        Unauthored is ``authored: False`` with nothing remaining."""
        window = cycle_window(now or _iso_utc(), anchor_day, effective_from)
        conn = self._connect()
        try:
            used = self._used(conn, window.start, window.end, exclude)
        finally:
            conn.close()
        out = {"unit": "drafts", "used": used, "cycle": window.label, "cycle_start": window.start}
        if allowance is None:
            return {**out, "allowance": None, "remaining": 0, "authored": False}
        return {**out, "allowance": allowance, "remaining": max(0, allowance - used), "authored": True}

    @staticmethod
    def _used(conn: sqlite3.Connection, start: str, end: str, exclude: str = "") -> int:
        """Drafts this cycle. A revision of a delivered brief is not a draft:
        it is the delivered draft, finished as the attorney asked, and its spend
        stays inside the task cap and the month's budget (2026-11-04)."""
        return conn.execute(
            "SELECT COUNT(*) AS n FROM drafting_tasks WHERE created_at >= ? AND created_at < ? AND id != ? "
            "AND revise_of IS NULL AND (state IN ('submitted','running') OR cents > 0)",
            (start, end, exclude),
        ).fetchone()["n"]

    # -- revise mode: the delivered briefs, and their filed files by id ------
    def delivered_on_matter(self, matter_id: str, document_class: str | None, limit: int = 10) -> list[dict[str, Any]]:
        """Delivered tasks of this class (None: of every class) on this matter, newest first."""
        conn = self._connect()
        try:
            return [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM drafting_tasks WHERE matter_id=? AND (? IS NULL OR document_class=?) "
                    "AND state='delivered' ORDER BY created_at DESC LIMIT ?",
                    (matter_id, document_class, document_class, int(limit)),
                )
            ]
        finally:
            conn.close()

    def proven_files(self, task_id: str) -> list[dict[str, Any]] | None:
        """The delivered task's filed files, each {role, file_id, name, size,
        sha256}: the names and roles from the task's own delivery report, the
        ids and hashes from the LAST ``DELIVERY_PROVEN`` audit row of the task
        (the daemon's read-back by id), paired in manifest order and required
        to agree on size. None when they cannot be paired (never a guess)."""
        row = self.read(task_id)
        if row is None or row["state"] != "delivered" or not row.get("delivery_json"):
            return None
        files = (json.loads(row["delivery_json"]) or {}).get("files") or []
        conn = self._connect()
        try:
            proof = conn.execute(PROVEN_SQL, (task_id,)).fetchone()
        except sqlite3.OperationalError:
            return None
        finally:
            conn.close()
        return pair_proven(files, (json.loads(proof["metadata"]) or {}).get("files") if proof else None)

    # -- intake ------------------------------------------------------------
    def live_for_ref(self, ref: str, document_class: str, exclude: str) -> str | None:
        """Another non-failed task holding this (request email, class), so a
        resume of a failed one cannot collide with a fresh submission since."""
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT id FROM drafting_tasks WHERE request_ref=? AND document_class=? AND id != ? "
                "AND state != 'failed' LIMIT 1",
                (ref, document_class, exclude),
            ).fetchone()
            return row["id"] if row else None
        finally:
            conn.close()

    def active_on_matter(self, matter_id: str, document_class: str) -> str | None:
        """An unfinished draft of this class on this matter."""
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT id FROM drafting_tasks WHERE matter_id=? AND document_class=? "
                "AND state NOT IN ('delivered','failed','held') ORDER BY created_at DESC LIMIT 1",
                (matter_id, document_class),
            ).fetchone()
            return row["id"] if row else None
        finally:
            conn.close()

    @staticmethod
    def _collisions(conn: sqlite3.Connection, env: dict[str, Any], klass: str, revise: dict[str, Any] | None) -> None:
        """Refuse (rolled back) what this email may not start now: its own task
        again, its revision that failed after filing, or a revision of the same
        documents still in flight."""
        dup = conn.execute(
            "SELECT id FROM drafting_tasks WHERE request_ref=? AND document_class=? AND state != 'failed' "
            "ORDER BY created_at DESC LIMIT 1",
            (env["request_ref"], klass),
        ).fetchone()
        if dup is not None:
            conn.rollback()
            raise SubmitRefused(f"that request email already queued drafting task {dup['id']}", dup["id"])
        # A revision of this email that failed after filing some new versions:
        # it is resumed (SMD's), never started again, or the same added
        # requests land twice and the same cut takes twice as many.
        for row in conn.execute(
            "SELECT id, delivery_json FROM drafting_tasks WHERE request_ref=? AND document_class=? "
            "AND state='failed' AND revise_of IS NOT NULL ORDER BY created_at DESC",
            (env["request_ref"], klass),
        ).fetchall():
            if uploads_started(row["delivery_json"]):
                conn.rollback()
                raise SubmitRefused(
                    f"that request email's revision, task {row['id']}, failed after filing some new versions; "
                    "it is resumed, never started again",
                    row["id"],
                    partly_filed=True,
                )
        # A revision of filed documents is not a second draft: a fresh draft of
        # the same class running on the matter does not hold it back (the
        # attorney's change to the delivered sets would otherwise land only in
        # the running draft, 2026-11-24). Only another revision in flight does,
        # and then the change is not refused: the broker keeps it waiting for
        # that revision and runs it when it ends (``drafting_waiting``).
        twin = conn.execute(
            "SELECT id FROM drafting_tasks WHERE matter_id=? AND document_class=? "
            "AND state NOT IN ('delivered','failed','held') AND (? = 0 OR revise_of IS NOT NULL) "
            "ORDER BY created_at DESC LIMIT 1",
            (env["matter"]["id"], klass, int(revise is not None)),
        ).fetchone()
        if twin is not None:
            conn.rollback()
            what = f"{CLASS_LABEL[klass]} on this matter is already underway as task {twin['id']}"
            raise SubmitRefused(what, twin["id"], underway=True)

    def submit(
        self,
        envelope: dict[str, Any],
        *,
        allowance: int | None = None,
        anchor_day: int | None = None,
        effective_from: str | None = None,
        revise: dict[str, Any] | None = None,
    ) -> str:
        """Row, then queue file, so a task file on disk always has its row.
        ``revise``: the broker's resolution of a delivered brief this task
        revises in place (no draft is counted against the allowance)."""
        env = validate_envelope(envelope, unlisted=task_intake.handing())
        klass = env["document_class"]
        task_id = _ulid()
        now = _iso_utc()
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            if not task_intake.handing():  # routing, not a safeguard: the workspace's agent judges it
                self._collisions(conn, env, klass, revise)
            counted: dict[str, int] | None = None
            if allowance is not None and revise is None:
                window = cycle_window(now, anchor_day, effective_from)
                used = self._used(conn, window.start, window.end)
                # The count as it stood goes on the task's row (task_measures.py); under the
                # seat's ``limits.mode: proceed`` a draft past it is queued all the same.
                counted = {"count_allowance": allowance, "count_used": used}
                if used >= allowance and not task_measures.lifted():
                    conn.rollback()
                    raise SubmitRefused(
                        f"this cycle's drafting allowance is spent ({used} of {allowance} in {window.label})"
                    )
            # Every check passed: a firm's request goes to the workspace here, with the delivered task its routing
            # found (a revision), so the workspace lays out the documents it revises.
            task_intake.at_create(
                conn, {"revise_of": (revise or {}).get("prior_task_id"), "matter_id": env["matter"]["id"]}
            )
            conn.execute(
                "INSERT INTO drafting_tasks (id, created_at, updated_at, state, matter_id, matter_number, "
                "file_to_matter_id, document_class, requester, request_ref, envelope_digest, revise_of) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    task_id,
                    now,
                    now,
                    "submitted",
                    env["matter"]["id"],
                    env["matter"]["number"],
                    (env["file_to"] or env["matter"])["id"],
                    klass,
                    env["requested_by"],
                    env["request_ref"],
                    digest(env),
                    revise["prior_task_id"] if revise else None,
                ),
            )
            drafting_new_ask.record(conn, task_id, env["request_text"])
            if counted is not None:
                task_measures.write(conn, "drafting", task_id, None, counted)
            conn.commit()
        finally:
            conn.close()
        self._write_queue(task_id, queue_record(env, task_id, revise))
        return task_id

    # -- reads -------------------------------------------------------------
    @staticmethod
    def project(row: dict[str, Any]) -> dict[str, Any]:
        """The row as the agent sees it: no request text, no message ref. The
        delivery report's files, markers and caption discrepancies ride along,
        so the DELIVER turn can name them without reading the task dir."""
        out = {k: row.get(k) for k in PROJECTION}
        delivery = json.loads(row["delivery_json"]) if row.get("delivery_json") else None
        delivery = delivery or {}
        out["files"] = delivery.get("files")
        for key in REPORT_LISTS:
            if key in delivery:
                out[key] = delivery[key]
        return out

    # -- the runner's report -----------------------------------------------
    def _check(self, state: str, fields: dict[str, Any]) -> dict[str, Any]:
        """The kept timings checked before any connection opens (never cast)."""
        out = super()._check(state, fields)
        drafting_progress.kept(fields)
        return out

    def _early(self, task_id: str, state: str, fields: dict[str, Any]) -> dict[str, Any] | None:
        """A progress note, answered without a transition (``drafting_progress``)."""
        if not drafting_progress.is_note(state, fields):
            return None
        return drafting_progress.apply_note(self, task_id, fields)

    def _guard(self, task_id: str, cur: sqlite3.Row, state: str, fields: dict[str, Any]) -> None:
        require_cents(fields)

    def _apply(
        self, conn: sqlite3.Connection, task_id: str, cur: sqlite3.Row, state: str, fields: dict[str, Any], now: str
    ) -> None:
        cents = fields.get("cents")
        resumed = cur["state"] == "failed" and state == "running"
        delivery = merged_delivery(cur["delivery_json"], fields)
        conn.execute(
            "UPDATE drafting_tasks SET state=?, updated_at=?, "
            "attempt=attempt + CASE WHEN ? THEN 1 ELSE 0 END, "
            "cents=CASE WHEN ? THEN MAX(?, COALESCE(cents, 0)) ELSE cents END, "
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
                json.dumps(both_names.stored(delivery), sort_keys=True) if isinstance(delivery, dict) else None,
                task_id,
            ),
        )
        drafting_progress.keep(conn, task_id, fields)  # an ending's timings outlive the run dir


__all__ = [
    "ALLOWANCE_KEY",
    "AUDIT_TYPE",
    "CLASSES_KEY",
    "CLASS_LABEL",
    "DOCUMENT_CLASSES",
    "PROJECTION",
    "SKILL_NAME",
    "STATES",
    "TERMINAL",
    "DraftingLedger",
    "EnvelopeError",
    "SubmitRefused",
    "merged_delivery",
    "queue_record",
    "validate_envelope",
]
