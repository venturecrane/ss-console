"""Work SMD owes a firm person, recorded by the broker in the step it arises
(owner's ruling, 2026-11-19).

A failure on SMD's side is not the attorney's problem, so the seat does not
tell him about it: the drafting lane answers an our-side refusal with its
normal acknowledgment, and the help guide answers a question it does not cover
with "Let me research that and get back to you in this thread." Those sentences
are true only if SMD is certain to learn of the request, so the record never
depends on the reply's wording or on a row the overlay writes after the tool
returns. In the same call, the broker writes:

* one ``smd_owed`` row (every kind; the drafting kind keeps its whole envelope
  so staff can open the request as a job, :func:`open_job`), read with NO
  lookback by the hourly work-health triage through ``smd_owed_open`` (the
  seat's ``smd_owed`` runtime read; ``bin/lib/work_health_owed.py``) and
  listed until SMD closes it in work-health-closed.yaml or it is proven
  delivered, and
* one ``DELIVERY_PROOF_FAILED`` audit row with code ``smd_owed``, which the
  seat's heartbeat sends up the shortfall pipe as ``proof:smd_owed``; the
  fleet-alerts worker emails team@ once per item
  (``workers/fleet-alerts/src/shortfalls.ts`` ``emailsAPerson``). SMD's own
  "record this rule" tasks (``INTERNAL_KINDS``) write the same row, and the
  heartbeat does not send it up (``shared/heartbeat.py`` ``SMD_TASK_KINDS``):
  nobody at the firm waits on them, so they page nobody and are listed by the
  triage as ours to record.

The caller is told whether the record was written (``smd_told``). When it was
not, the overlay says nothing about that point, and the unanswered request is
listed as no reply.

Kinds: ``drafting_refused`` (the broker's own, from ``drafting_job_submit``),
``drafting_addition`` (the broker's own, from ``drafting_job_add_to_request``:
the requester added to a draft whose job had ended failed, so the addition
could not reach it; he is given the revise acknowledgment and SMD makes the
change by hand; the ended job is kept as ``{"job_id": ...}`` in
``envelope_json``, never shown to the firm, and delivering that job closes the
item), ``rule_install_failed`` (the broker's own, from ``own_rule_verbs``),
and ``help_question`` / ``rule_not_recorded`` (the agent's, through
``smd_owed_record``, keyed on the email that asked), and
``reply_not_fulfilled`` (the reply plugin's, through ``smd_owed_record``: a
reply stamped ``could_not``, recorded once per email, :func:`owe_not_fulfilled`), and
``drafting_job_stopped`` (written only as a hand-over row, ``handover.on_job_ended``), and
``request_no_reply`` (the gateway ticker's, through ``smd_owed_record``: a request with no reply and no
job at the no-reply alarm, written only as a hand-over row, :func:`hand_over_no_reply`).

A stop the hand-over admits, with its reason switched on for the seat, is written as a
HAND-OVER row: the same row, with ``taker``, ``reason`` and ``deadline_at`` set
(``handover.py``). Off, which every seat is today, nothing here changes.
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from . import handover
from .audit_ledger import _iso_utc, _ulid
from .broker_context import BrokerContext

logger = logging.getLogger(__name__)

AUDIT_TYPE = "DELIVERY_PROOF_FAILED"
CODE = "smd_owed"
KIND_DRAFTING = "drafting_refused"
KIND_HELP = "help_question"
KIND_ADDITION = "drafting_addition"
#: A firm person stated a drafting rule, or replied about one, on a seat whose
#: ``logic_in_code.rules_by_hand`` is ``enforce`` (2026-11-20): he was told "Got
#: it, we'll do it that way from now on." and SMD records the rule by hand,
#: sending nothing more (Captain, 2026-12-02). SMD's own task: nobody waits on it.
KIND_RULE = "rule_stated"
#: A rule a person confirmed that the seat could not record (the agent's).
KIND_NOT_RECORDED = "rule_not_recorded"
#: A rule stated on a rules-by-hand seat that the seat could not record as stated
#: (``rule_record_stated`` refused it, or the broker was down; the agent's,
#: 2026-12-08). He was told "I've noted that rule." It PAGES SMD, unlike
#: ``rule_stated``: a stated rule now normally records itself, so one that did not
#: is SMD's to record by hand at once. It closes like ``rule_stated`` when the
#: rule from that email installs (``rule_owed_close``).
KIND_RULE_UNRECORDED = "rule_stated_unrecorded"
#: The kinds a stated rule's install closes (``rule_owed_close``).
STATED_KINDS = (KIND_RULE, KIND_RULE_UNRECORDED)
#: A rule the person was told is recorded whose install then failed (the broker's).
KIND_INSTALL = "rule_install_failed"
#: A rule read back twice with no plain yes, handed to SMD to record (the
#: broker's own). SMD's own task: nobody waits on it.
KIND_NEEDS_PERSON = "rule_needs_person"
#: A reply went out that did not give the person what they asked: it told them
#: the Operator could not do it, or "Let me look into that. I'll reply in this
#: thread." (the reply plugin's ``could_not`` stamp). Recorded by the reply
#: plugin in the step the reply is audited, unless an item is already open for
#: the same email (2026-11-25: a looking-into reply wrote no item and sat 19
#: hours). ``refusal_code`` carries the could-not code.
KIND_NOT_FULFILLED = "reply_not_fulfilled"
#: A request with no reply and no job at the no-reply alarm (``shared/request_cards.py``), handed to the
#: firm's workspace by the gateway's ticker. Only ever a hand-over row: off, nothing is written and the
#: ticker sends SMD the alarm card as before.
KIND_NO_REPLY = handover.KIND_NO_REPLY
#: A firm person's operations request (``ops_request``) that SMD has not decided
#: (``ops_owed.py``, 2026-12-12): open while the request is open, closed when it
#: ends. It pages SMD and is listed by the triage until then, so an ask only SMD
#: can decide never ends by the clock.
KIND_OPS = "ops_request"
#: SMD's own "record this rule" tasks (Captain, 2026-12-02). The firm person
#: was given the one acknowledgment and is owed no further message, so these
#: never page SMD as a person waiting: the heartbeat does not send their audit
#: row up (``shared/heartbeat.py`` ``SMD_TASK_KINDS``, the same two names), and
#: they never stand in for a reply the same email is owed (:func:`_open_for`).
#: The hourly triage still lists each, as ours to record, until it is closed,
#: so a rule is never lost.
INTERNAL_KINDS = frozenset({KIND_RULE, KIND_NEEDS_PERSON})
#: The kinds the agent may record (the others are the broker's own).
AGENT_KINDS = frozenset({KIND_HELP, KIND_RULE, KIND_NOT_RECORDED, KIND_NOT_FULFILLED, KIND_RULE_UNRECORDED})
_LANE = {
    KIND_DRAFTING: "drafting",
    KIND_ADDITION: "drafting",
    KIND_HELP: "operator",
    KIND_RULE: "operator",
    KIND_INSTALL: "operator",
    KIND_NEEDS_PERSON: "operator",
    KIND_NOT_RECORDED: "operator",
    KIND_RULE_UNRECORDED: "operator",
    KIND_NOT_FULFILLED: "operator",
    KIND_NO_REPLY: "operator",
    handover.KIND_JOB_REQUEST: "operator",
    KIND_OPS: "operator",
    # A stopped job's hand-over row pages on its own lane (``handover.JOB_KINDS``).
    **{kind: lane for lane, kind in handover.JOB_KINDS.items()},
    # Row g: a workspace recipe job's declared stop, handed over (``handover_return.open_stop``).
    handover.KIND_WORKSPACE_STOPPED: "drafting",
}
#: A drafting job that ended held or failed on a stop the hand-over admits (``handover.on_job_ended``):
#: written only as a hand-over row, naming the job as ``{"job_id": ...}``; delivering the job answers it.
KIND_JOB_STOPPED = handover.KIND_JOB_STOPPED
#: A could-not code as the reply plugin stamps it (``shared/reply_could_not.CODES``).
_CODE = re.compile(r"^[a-z_]{1,40}$")
DETAIL_MAX = 300
_MESSAGE_ID = re.compile(r"^<?[^\s<>]{3,500}@[^\s<>]{1,250}>?$")
_TRANSPORT_ID = re.compile(r"^\S{3,600}$")

CREATE_SQL = (
    "CREATE TABLE IF NOT EXISTS smd_owed ("
    "id TEXT PRIMARY KEY, created_at TEXT NOT NULL, kind TEXT NOT NULL, request_ref TEXT NOT NULL, "
    "document_class TEXT NOT NULL DEFAULT '', matter_number TEXT NOT NULL DEFAULT '', "
    "refusal_code TEXT NOT NULL DEFAULT '', detail TEXT NOT NULL DEFAULT '', envelope_json TEXT, "
    "closed_at TEXT, closed_why TEXT)"
)
#: A drafting request whose envelope failed validation once: the model is told
#: to correct its call, and only a second failure of the same email is owed.
CREATE_ATTEMPTS_SQL = (
    "CREATE TABLE IF NOT EXISTS drafting_invalid_attempts (request_ref TEXT PRIMARY KEY, at TEXT NOT NULL)"
)
#: What the open read returns for an owed item (no envelope, no request text).
OWED_COLUMNS = (
    "id",
    "created_at",
    "kind",
    "request_ref",
    "document_class",
    "matter_number",
    "refusal_code",
    "detail",
    # The hand-over's (``handover.py``): who has it now, why it was handed over, and the seat's deadline.
    "taker",
    "reason",
    "deadline_at",
    # The request's thread, an id (handover_mail.py): the tick queues a later email's row behind it.
    "conversation_id",
    # When the workspace first read a hand-over row (its claim): the triage flags one never started.
    "claimed_at",
    # When the workspace staged its finished result for SMD's check: the triage lists it waiting on the check.
    "staged_at",
)

_OPEN_SQL_NO_JOBS = (
    f"SELECT {', '.join(OWED_COLUMNS)} "  # noqa: S608 - a fixed tuple of column names
    "FROM smd_owed WHERE closed_at IS NULL ORDER BY created_at"
)
_OPEN_SQL = (
    f"SELECT {', '.join(OWED_COLUMNS)} "  # noqa: S608 - a fixed tuple of column names
    "FROM smd_owed WHERE closed_at IS NULL "
    "AND id NOT IN (SELECT id FROM drafting_jobs WHERE state='delivered') ORDER BY created_at"
)

VERBS: tuple[str, ...] = ("smd_owed_record", "smd_owed_open")


def alert_row(kind: str, owed_id: str, request_ref: str, detail: str) -> dict[str, Any]:
    """The audit row that pages SMD (an internal task's, :data:`INTERNAL_KINDS`,
    is not sent up by the heartbeat, so it pages nobody)."""
    meta = {
        "lane": _LANE[kind],
        "job_id": owed_id,
        "attempt": 1,
        "code": CODE,
        "kind": kind,
        "request_ref": request_ref,
        "detail": str(detail or "")[:DETAIL_MAX],
    }
    return {
        "action_type": AUDIT_TYPE,
        "actor": "workspace-broker",
        "actor_role": "broker",
        "metadata": json.dumps(meta, sort_keys=True, separators=(",", ":")),
    }


def _connect(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path, timeout=5.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute(CREATE_SQL)
    handover.ensure(conn)
    return conn


def _text(value: Any, limit: int = 200) -> str:
    return str(value or "").strip()[:limit] if isinstance(value, (str, int)) else ""


_OPEN_REQUEST_SQL = (
    "SELECT id FROM smd_owed WHERE closed_at IS NULL AND reason=? AND kind=? AND matter_number=? "
    "AND document_class=? AND json_extract(envelope_json, '$.lane')=? ORDER BY created_at LIMIT 1"
)


def _open_request(conn: sqlite3.Connection, reason: str, kind: str, fields: dict[str, Any]) -> str | None:
    """The open request row this one would repeat: the same lane, kind, matter and class (``record``)."""
    matter = _text(fields.get("matter_number"))
    envelope = fields.get("envelope")
    lane = str(envelope.get("lane") or "") if isinstance(envelope, dict) else ""
    if reason != handover.REQUEST or not matter or not lane:
        return None
    row = conn.execute(_OPEN_REQUEST_SQL, (reason, kind, matter, _text(fields.get("document_class")), lane)).fetchone()
    return str(row["id"]) if row is not None else None


#: The most of one follow-up's words a held row keeps (the workspace's own cut, ``handover_mail.TEXT_MAX``).
FOLLOW_UP_TEXT_MAX = 20000


def _add_follow_up(conn: sqlite3.Connection, owed_id: str, follow_up: dict[str, Any]) -> bool:
    """The follow-up appended to the held row's ``envelope_json`` ``follow_ups``, in the caller's transaction.
    A message id the row already has, or the row's own request, appends nothing. True when appended."""
    ref = _text(follow_up.get("message_id"), 600)
    if not ref:
        return False
    row = conn.execute("SELECT request_ref, envelope_json FROM smd_owed WHERE id = ?", (owed_id,)).fetchone()
    if row is None or row["request_ref"] == ref:
        return False
    try:
        env = json.loads(row["envelope_json"] or "{}")
    except ValueError:
        env = {}
    env = env if isinstance(env, dict) else {}
    held = env.get("follow_ups")
    held = held if isinstance(held, list) else []
    if any(isinstance(f, dict) and f.get("message_id") == ref for f in held):
        return False
    held.append(
        {
            "message_id": ref,
            "sender": _text(follow_up.get("sender"), 320),
            "at": handover.stamp(datetime.now(timezone.utc)),
            "text": str(follow_up.get("text") or "")[:FOLLOW_UP_TEXT_MAX],
        }
    )
    env["follow_ups"] = held
    conn.execute("UPDATE smd_owed SET envelope_json = ? WHERE id = ?", (json.dumps(env, sort_keys=True), owed_id))
    return True


def record(
    db_path: str | None,
    append: Callable[[dict[str, Any]], Any] | None,
    kind: str,
    request_ref: str,
    detail: str,
    *,
    page: bool = True,
    alert_detail: str | None = None,
    underway: list[str] | None = None,
    follow_up: dict[str, Any] | None = None,
    **fields: Any,
) -> bool:
    """Write the owed row and its audit row. True only when both landed; never raises.

    ``alert_detail``: what the audit row carries instead of ``detail``, for a
    row whose detail quotes the firm's own words (an operations request's line
    for SMD): the owed row is read only by SMD's triage, the audit log is kept.

    A stop the hand-over admits, with its reason on (``handover.reason_for``), is written as a
    hand-over row; when the email already has one, nothing is written and True is answered (one row
    per email, a could-not final). ``page=False`` (a job's stop, ``handover.on_job_ended``) writes
    the row alone, and only as a hand-over row.

    ``underway``: for a job request passed on at intake (reason ``request``), the list the open row's id is
    appended to when the same lane's request is already open on the same matter and class (a firm follow-up in
    a held request's thread, with no seat job to collide with). Then nothing is written and False answered;
    the caller answers the lane's underway. Looked up in the write's own transaction, so two emails at once
    cannot both open one. An empty matter number is never matched.

    ``follow_up`` (with ``underway``): the follow-up email that found the held row, ``{"message_id", "sender",
    "text"}``. It is appended to that row's ``envelope_json`` ``follow_ups`` in the same transaction, stamped
    with the time it was recorded, so the row's worker is given it (``handover_row``) and the row's result is
    not staged until it names it (``workrunner_adapters/handover_worker.py``). A repeated message id appends
    nothing."""
    if not db_path or (page and append is None):
        logger.warning("smd_owed: no database or ledger, %s for %s not recorded", kind, request_ref[-16:])
        return False
    owed_id = _ulid()
    code = _text(fields.get("refusal_code")) or kind
    reason = handover.reason_for(kind, code) if request_ref else ""
    try:
        conn = _connect(db_path)
        try:
            with conn:
                held = handover.held_for(conn, request_ref, INTERNAL_KINDS) if reason else ""
                if held == "handed":
                    return True
                if held == "owed":
                    reason = ""  # SMD already has this email by hand
                if not page and not reason:
                    return False
                if underway is not None and (twin := _open_request(conn, reason, kind, fields)) is not None:
                    underway.append(twin)
                    if follow_up is not None:
                        _add_follow_up(conn, twin, follow_up)
                    return False
                # One clock read: the row's opening and its hand-over deadline are the same instant.
                opened = datetime.now(timezone.utc)
                conn.execute(
                    "INSERT INTO smd_owed (id, created_at, kind, request_ref, document_class, matter_number, "
                    "refusal_code, detail, envelope_json, taker, reason, deadline_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        owed_id,
                        handover.stamp(opened),
                        kind,
                        request_ref,
                        _text(fields.get("document_class")),
                        _text(fields.get("matter_number")),
                        _text(fields.get("refusal_code")),
                        str(detail or "")[:DETAIL_MAX],
                        json.dumps(fields["envelope"], sort_keys=True) if "envelope" in fields else None,
                        *handover.row_values(reason, opened),
                    ),
                )
        finally:
            conn.close()
        if not page:
            return True
    except sqlite3.IntegrityError:
        # Another stop of the same email opened its hand-over row first (the one-row-per-email index).
        return bool(reason)
    except Exception:  # not recorded means smd_told false, never a crash
        logger.exception("smd_owed: %s for %s could not be recorded", kind, request_ref[-16:])
        return False
    try:
        alerted = detail if alert_detail is None else alert_detail
        row_id = append(alert_row(kind, owed_id, request_ref, alerted)) if append is not None else None
    except Exception:  # not recorded means smd_told false, never a crash
        logger.exception("smd_owed: %s for %s could not be recorded", kind, request_ref[-16:])
        return False
    return bool(row_id)


def owe_drafting(
    db_path: str | None, append: Callable[[dict[str, Any]], Any] | None, raw: Any, code: str, *, note: str = ""
) -> bool:
    """Record a drafting request refused on our side, with its envelope.
    ``note``: the broker's own sentence for SMD (ids only, never client text)."""
    env = raw if isinstance(raw, dict) else {}
    found = env.get("matter")
    matter: dict[str, Any] = found if isinstance(found, dict) else {}
    klass, number = _text(env.get("document_class")), _text(matter.get("number"))
    detail = f"{klass or 'a document'} for matter {number or '(none named)'} refused on our side: {code}"
    if note:
        detail += f" ({note})"
    return record(
        db_path,
        append,
        KIND_DRAFTING,
        _text(env.get("request_ref"), 600),
        detail,
        document_class=klass,
        matter_number=number,
        refusal_code=code,
        envelope=env,
    )


def owe_addition(
    db_path: str | None,
    append: Callable[[dict[str, Any]], Any] | None,
    *,
    job_id: str,
    request_ref: str,
    document_class: str,
    matter_number: str,
    state: str,
) -> bool:
    """Record an addition that could not reach its draft (the job had ended
    ``state``), naming the job for SMD. The same email to the same job is one
    item: a repeat answers True while that item is open. Never raises."""
    ref = _text(request_ref, 600)
    klass, number = _text(document_class), _text(matter_number)
    if db_path and ref and _open_addition(db_path, ref, job_id):
        return True
    detail = (
        f"addition to the {klass or 'document'} for matter {number or '(none named)'}; job {job_id} had ended {state}"
    )
    return record(
        db_path,
        append,
        KIND_ADDITION,
        ref,
        detail,
        document_class=klass,
        matter_number=number,
        envelope={"job_id": job_id},
    )


def _open_addition(db_path: str, ref: str, job_id: str) -> bool:
    try:
        conn = _connect(db_path)
        try:
            rows = conn.execute(
                "SELECT envelope_json FROM smd_owed WHERE kind=? AND request_ref=? AND closed_at IS NULL",
                (KIND_ADDITION, ref),
            ).fetchall()
        finally:
            conn.close()
    except sqlite3.Error:
        logger.exception("smd_owed: the open addition items could not be read")
        return False  # recorded again rather than lost
    return any(_ended_job(r[0]) == job_id for r in rows)


def first_invalid(db_path: str | None, request_ref: str) -> bool:
    """True the first time this email's envelope fails validation (the model
    corrects its own call; nothing is owed yet). Never raises: unreadable is
    treated as a repeat, so the request is owed rather than lost."""
    if not request_ref:
        # No email id to key on (the broker sees no other id of the turn's
        # email): always the model's call to correct, and nothing can be owed
        # without a ref. Keyed on "" every such envelope after the first was owed.
        return True
    if not db_path:
        return False
    try:
        conn = sqlite3.connect(db_path, timeout=5.0)
        try:
            with conn:
                conn.execute(CREATE_ATTEMPTS_SQL)
                cur = conn.execute(
                    "INSERT OR IGNORE INTO drafting_invalid_attempts (request_ref, at) VALUES (?, ?)",
                    (request_ref, _iso_utc()),
                )
            return cur.rowcount == 1
        finally:
            conn.close()
    except sqlite3.Error:
        logger.exception("smd_owed: the invalid-attempt mark could not be read")
        return False


def close_for_job(db_path: str | None, request_ref: str, document_class: str, matter_number: str, job_id: str) -> int:
    """A job was accepted for the same email, class AND matter: its open owed
    item is answered by that job, closed in the same step. One email asking for
    the same kind of document on two matters still owes the other one (review
    2026-11-19). Returns how many closed."""
    if not db_path:
        return 0
    try:
        conn = _connect(db_path)
        try:
            with conn:
                return conn.execute(
                    "UPDATE smd_owed SET closed_at=?, closed_why=? WHERE kind IN (?, ?) AND request_ref=? "
                    "AND document_class=? AND matter_number=? AND closed_at IS NULL",
                    (
                        _iso_utc(),
                        f"job {job_id} accepted for the same request",
                        KIND_DRAFTING,
                        KIND_ADDITION,
                        request_ref,
                        document_class,
                        matter_number,
                    ),
                ).rowcount
        finally:
            conn.close()
    except sqlite3.Error:
        logger.exception("smd_owed: the owed item for job %s could not be closed", job_id)
        return 0


def open_items(db_path: str) -> dict[str, Any]:
    """Every open owed item, and every delivered drafting job with a served set
    still unfiled or untold, with NO lookback: the triage lists each until it
    is closed. An owed item whose id is a delivered job (opened by
    :func:`open_job` and delivered by hand) is closed."""
    conn = _connect(db_path)
    try:
        jobs = {
            r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='drafting_jobs'")
        }
        owed = _without_delivered_additions(conn, conn.execute(_OPEN_SQL if jobs else _OPEN_SQL_NO_JOBS).fetchall())
        from .drafting_waiting import stranded  # imports this module: read at call time

        waiting = stranded(conn)
        delivered = (
            conn.execute(
                "SELECT id, state, matter_number, request_ref, delivery_json FROM drafting_jobs "
                "WHERE state='delivered' AND delivery_json LIKE '%served_sets%'"
            ).fetchall()
            if jobs
            else []
        )
    finally:
        conn.close()
    return {"owed": [dict(r) for r in owed] + waiting, "owed_jobs": [_job(r) for r in delivered if _owes_a_set(r)]}


def _without_delivered_additions(conn: sqlite3.Connection, owed: list[sqlite3.Row]) -> list[sqlite3.Row]:
    """An addition item, or a stopped job's hand-over row (any lane), whose job has since been
    delivered (by hand, ``deliver_by_smd``, or resumed) is answered: dropped from the open read."""
    tables = {KIND_ADDITION: handover.DELIVERED_SQL[KIND_JOB_STOPPED], **handover.DELIVERED_SQL}
    ended = {
        r[0]: (r[1], _ended_job(r[2]))
        for r in conn.execute("SELECT id, kind, envelope_json FROM smd_owed WHERE closed_at IS NULL")
        if r[1] in tables
    }
    delivered: dict[str, set[str]] = {}
    for kind in {k for k, _job in ended.values()}:
        try:
            delivered[kind] = {r[0] for r in conn.execute(tables[kind])}
        except sqlite3.OperationalError:  # that lane's table is not on this seat: nothing delivered
            delivered[kind] = set()
    return [r for r in owed if not (r["id"] in ended and ended[r["id"]][1] in delivered[ended[r["id"]][0]])]


def _ended_job(envelope_json: Any) -> str:
    try:
        found = json.loads(envelope_json or "{}")
    except ValueError:
        return ""  # unreadable: never taken as delivered, so it stays listed
    return str(found.get("job_id") or "") if isinstance(found, dict) else ""


def _job(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "state": row["state"],
        "matter_number": row["matter_number"],
        "message_ref": row["request_ref"],
        "delivery_json": row["delivery_json"],
    }


def _owes_a_set(row: sqlite3.Row) -> bool:
    try:
        sets = (json.loads(row["delivery_json"] or "{}") or {}).get("served_sets") or []
    except ValueError:
        return True  # unreadable: listed, never silently dropped
    return any(isinstance(s, dict) and (s.get("status") != "filed" or s.get("told") is not True) for s in sets)


def record_verb(
    broker: BrokerContext, _action: str, request: dict[str, Any], _pid: int, _uid: int | None
) -> dict[str, Any]:
    """``smd_owed_record``: the agent records a help question or a rule not
    recorded, keyed on the email that asked. ``smd_told`` says whether it was."""
    kind = str(request.get("kind") or "")
    if kind not in AGENT_KINDS | {KIND_NO_REPLY}:
        raise ValueError(f"kind must be one of {sorted(AGENT_KINDS | {KIND_NO_REPLY})}")
    ref = str(request.get("request_ref") or "")
    ledger = broker.ledger
    append = ledger.append if ledger is not None else None
    if kind == KIND_NO_REPLY:
        if not _MESSAGE_ID.match(ref):
            raise ValueError("request_ref must be the asking email's message id")
        # SMD is not told here: ``handed`` False means the ticker sends SMD's alarm card itself.
        return {"ok": True, "smd_told": False, "handed": hand_over_no_reply(broker.audit_db_path, ref)}
    if kind == KIND_NOT_FULFILLED:
        # The reply row's ``in_reply_to``: the transport's own id of the email
        # answered, which on some transports is not an RFC 5322 id.
        if not _TRANSPORT_ID.match(ref):
            raise ValueError("request_ref must be the answered email's id")
        return {"ok": True, "smd_told": owe_not_fulfilled(broker.audit_db_path, append, ref, request.get("code"))}
    if not _MESSAGE_ID.match(ref):
        raise ValueError("request_ref must be the asking email's message id")
    told = record(broker.audit_db_path, append, kind, ref, str(request.get("detail") or ""))
    return {"ok": True, "smd_told": told}


def hand_over_no_reply(db_path: str | None, request_ref: str) -> bool:
    """Hand a request nothing answered to the firm's workspace: True when its hand-over row is open now
    (opened by this call, or already there for this email), False when it is not handed over (the reason
    is off on this seat, SMD already owes the email by hand, or the write failed), and then the caller
    alarms SMD as before. Writes no audit row and pages nobody. Never raises."""
    detail = "nothing answered the request and no job took it at the no-reply alarm"
    return record(db_path, None, KIND_NO_REPLY, request_ref, detail, page=False)


def owe_not_fulfilled(
    db_path: str | None, append: Callable[[dict[str, Any]], Any] | None, request_ref: str, code: Any
) -> bool:
    """Record a reply that left the person waiting, once per email: when any
    item is already open for the same email (a help question, an earlier
    could-not reply) the person is already owed, and True is answered without
    a second row. A stated rule is no such item: it closes on its own install
    (``_open_for``). Never raises."""
    found = str(code or "")
    if not _CODE.match(found):
        found = "other"
    if db_path and _open_for(db_path, request_ref):
        return True
    detail = f"the reply did not give them what they asked ({found})"
    return record(db_path, append, KIND_NOT_FULFILLED, request_ref, detail, refusal_code=found)


def _open_for(db_path: str, request_ref: str) -> bool:
    """An item already owes this email's ask (an open operations request
    does: the Operator's one reply to it is "Let me look into that", and SMD's
    decision is that answer). SMD's own rule tasks and an
    install failure do not: they close when the rule is recorded or installs,
    and an ask beside the rule would then be owed nowhere (review 2026-12-02)."""
    try:
        conn = _connect(db_path)
        try:
            row = conn.execute(
                "SELECT 1 FROM smd_owed WHERE request_ref=? AND closed_at IS NULL AND kind NOT IN (?, ?, ?, ?) LIMIT 1",
                (request_ref, KIND_RULE, KIND_NEEDS_PERSON, KIND_INSTALL, KIND_RULE_UNRECORDED),
            ).fetchone()
        finally:
            conn.close()
    except sqlite3.Error:
        logger.exception("smd_owed: the open items for a request could not be read")
        return False  # recorded again rather than lost
    return row is not None


def open_verb(
    broker: BrokerContext, _action: str, _request: dict[str, Any], _pid: int, _uid: int | None
) -> dict[str, Any]:
    """``smd_owed_open``: the no-lookback read the seat's ``smd_owed`` runtime
    kind serves to the hourly triage."""
    if not broker.audit_db_path:
        raise ValueError("no audit database on this broker")
    return {"ok": True, **open_items(broker.audit_db_path)}


HANDLERS = {"smd_owed_record": record_verb, "smd_owed_open": open_verb}


# -- staff: open a refused request as a job, so the hand delivery can be recorded


def open_job(db_path: str, jobs_dir: str, owed_id: str) -> str:
    """Create the drafting job a refused request never became: its ledger row in
    ``failed``, and its job dir (the envelope the runner would have claimed, and
    a daemon state of ``failed``), under the owed item's own id. Then
    ``python -m jobs.drafting.deliver_by_smd <owed_id> <record.json> --by <you>`` records
    the hand delivery, and a change request in the same thread revises it.
    A rerun after a part-way failure finishes it; a job that has moved past
    ``failed`` is refused. Raises ValueError on anything it cannot do."""
    from .drafting_ledger import CREATE_SQL as JOBS_SQL
    from .drafting_ledger import digest, queue_record, validate_envelope

    conn = _connect(db_path)
    try:
        conn.execute(JOBS_SQL)
        row = conn.execute("SELECT * FROM smd_owed WHERE id = ? AND kind = ?", (owed_id, KIND_DRAFTING)).fetchone()
        if row is None or not row["envelope_json"]:
            raise ValueError(f"no refused drafting request {owed_id} is recorded")
        have = conn.execute("SELECT state FROM drafting_jobs WHERE id = ?", (owed_id,)).fetchone()
        if have is not None and have[0] != "failed":
            raise ValueError(f"job {owed_id} is already {have[0]}; nothing was written")
        env = validate_envelope({k: v for k, v in json.loads(row["envelope_json"]).items() if k != "revise_of"})
        now = _iso_utc()
        conn.execute(
            "INSERT OR IGNORE INTO drafting_jobs (id, created_at, updated_at, state, matter_id, matter_number, "
            "file_to_matter_id, document_class, requester, request_ref, envelope_digest, reason) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                owed_id,
                now,
                now,
                "failed",
                env["matter"]["id"],
                env["matter"]["number"],
                (env["file_to"] or env["matter"])["id"],
                env["document_class"],
                env["requested_by"],
                env["request_ref"],
                digest(env),
                f"refused on our side ({row['refusal_code']}); opened for a hand delivery",
            ),
        )
        jd = Path(jobs_dir) / owed_id
        jd.mkdir(parents=True, mode=0o700, exist_ok=True)
        _write(jd / "envelope.json", json.dumps(queue_record(env, owed_id), indent=1, sort_keys=True))
        _write(jd / "daemon.json", json.dumps({"state": "failed", "claimed": True}, indent=1))
        conn.commit()
    finally:
        conn.close()
    return owed_id


def _write(path: Path, text: str) -> None:
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m workspace_broker.smd_owed")
    sub = ap.add_subparsers(dest="cmd", required=True)
    op = sub.add_parser("open-job", help="open a refused drafting request as a failed job")
    op.add_argument("owed_id")
    op.add_argument("--db", required=True, help="the broker's audit database (the drafting ledger's)")
    op.add_argument("--jobs-dir", required=True, help="the jobs daemon's drafting job directory root")
    args = ap.parse_args(argv)
    try:
        print(open_job(args.db, args.jobs_dir, args.owed_id))
    except (ValueError, sqlite3.Error, OSError) as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
