"""Work SMD owes a firm person, recorded by the broker in the step it arises
(owner's ruling, 2026-11-19).

A failure on SMD's side is not the attorney's problem, so the seat does not
tell him about it: the drafting kind answers an our-side refusal with its
normal acknowledgment, and a question the help guide does not cover is left out
of the reply. Both are right only if SMD is certain to learn of the request, so the record never
depends on the reply's wording or on a row the overlay writes after the tool
returns. In the same call, the broker writes:

* one ``smd_owed`` row (every kind; the drafting kind keeps its whole envelope
  so staff can open the request as a task, :func:`open_task`), read with NO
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

Kinds: ``drafting_refused`` (the broker's own, from ``drafting_task_submit``),
``drafting_addition`` (the broker's own, from ``drafting_task_add_to_request``:
the requester added to a draft whose task had ended failed, so the addition
could not reach it; he is given the revise acknowledgment and SMD makes the
change by hand; the ended task is kept as ``{"job_id": ...}`` in
``envelope_json``, never shown to the firm, and delivering that task closes the
item), ``rule_install_failed`` (the broker's own, from ``own_rule_verbs``),
and ``help_question`` / ``rule_not_recorded`` (the agent's, through
``smd_owed_record``, keyed on the email that asked), and
``reply_not_fulfilled`` (the reply plugin's, through ``smd_owed_record``: a
reply stamped ``could_not``, recorded once per email, :func:`owe_not_fulfilled`), and
``records_not_handed`` (the broker's own, from ``records_task_submit``, ``records_owed.py``), and
``email_handed`` (the reply plugin's, through ``smd_owed_record``: the turn handed its email over with a note,
:func:`email_handed.hand_over_email`), and
``negotiation_run_stuck`` (the broker's own, from ``negotiation_task_submit``, ``negotiation_owed.py``), and
``drafting_job_stopped`` (written only as a handed request row, ``handover.on_task_ended``), and
``request_no_reply`` (the gateway ticker's, through ``smd_owed_record``: a request with no reply and no
task at the no-reply alarm, written only as a handed request row, :func:`hand_over_no_reply`).

A stop that may be handed, with its reason switched on for the seat, is written as a
HANDED REQUEST row: the same row, with ``taker``, ``reason`` and ``deadline_at`` set
(``handed.py``). Off, nothing here changes.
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

from records_contract import both_names

from . import handed, owed_rows
from .email_ref import MESSAGE_ID as _MESSAGE_ID
from .email_ref import email_ref, is_chat, of_email
from .audit_ledger import _iso_utc, _ulid
from .broker_context import BrokerContext

logger = logging.getLogger(__name__)

AUDIT_TYPE = "DELIVERY_PROOF_FAILED"
CODE = "smd_owed"
KIND_DRAFTING = "drafting_refused"
KIND_HELP = "help_question"
KIND_ADDITION = "drafting_addition"
#: A firm person stated a drafting rule, or replied about one, that the seat
#: could not record itself: he was told "Got it, we'll do it that way from now
#: on." and SMD records the rule by hand, sending nothing more (Captain, 2026-12-02). SMD's own task: nobody waits on it.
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
#: A request with no reply and no task at the no-reply alarm (``shared/request_cards.py``), handed to the
#: firm's workspace by the gateway's ticker. Only ever a handed request row: off, nothing is written and the
#: ticker sends SMD the alarm card as before.
KIND_NO_REPLY = handed.KIND_NO_REPLY
#: A staff member's request for papers from a matter's file that was not handed to the firm's workspace
#: (``records_verbs.py``): the seat has no other route for it and the turn says nothing, so SMD owes it.
#: Work its email's handed request row does not hold is the same item (``task_intake._smds``). Once per email and
#: ask (``records_owed.owe``). It says SMD is on that part of the email, never who sends the email's reply.
KIND_RECORDS = "records_not_handed"
#: A negotiation watch run still running at a later slot, once per run (``negotiation_owed.tell``).
KIND_NEGOTIATION = "negotiation_run_stuck"
#: The Operator's turn left the email, or a part of it, to someone else (:func:`email_handed.hand_over_email`).
KIND_HANDED = handed.KIND_HANDED
NO_REPLY_DETAIL = "nothing answered the request and no task took it at the no-reply alarm"
#: Not a row: the seat's closing text on an email the workspace has, kept on that email's row (``seat_note.py``).
KIND_SEAT_NOTE = "seat_note"
#: Not a row: the seat holds an email for the workspace, so that email's row marks the seat's turn open.
KIND_SEAT_TURN = "seat_turn"
#: Not a row: the seat answered an email the read bound offered, so the row the bound opened for it closes.
KIND_SEAT_ANSWERED = "seat_answered"
#: The seat's own words about an email it holds, each keyed by the email (``seat_note.py``).
SEAT_KINDS = frozenset({KIND_SEAT_NOTE, KIND_SEAT_TURN, KIND_SEAT_ANSWERED})
#: A no-reply handed request asked by a turn still reading (overlay ``shared/whole_email.py``), not at the alarm.
AT_READ_BOUND = "read_bound"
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
#: Every item that is about a RULE its email states. The email may ask for work beside it, and an item about the rule
#: never means SMD has that work: not as a part it answers (:func:`email_handed.smds_parts`), nor for a reply it is owed
#: (:func:`_open_for`).
#: 2026-12-30: one email stated a rule and asked for documents to be corrected; the rule's item, opened because its
#: save had timed out, was read as "SMD has this email", and the work never reached the workspace.
RULE_KINDS = INTERNAL_KINDS | {KIND_INSTALL, KIND_RULE_UNRECORDED, KIND_NOT_RECORDED}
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
    KIND_HANDED: "operator",
    **dict.fromkeys((handed.KIND_JOB_REQUEST, KIND_OPS, KIND_RECORDS), "operator"),
    KIND_NEGOTIATION: "negotiation",
    # A stopped task's handed request row pages on its own kind of work (``handover.TASK_KINDS``).
    **{kind: lane for lane, kind in handed.TASK_KINDS.items()},
    # Row g: a workspace recipe task's declared stop, handed (``handover_return.open_stop``).
    handed.KIND_WORKSPACE_STOPPED: "drafting",
}
#: A drafting task that ended held or failed on a stop that may be handed (``handover.on_task_ended``):
#: written only as a handed request row, naming the task as ``{"job_id": ...}``; delivering the task answers it.
KIND_TASK_STOPPED = handed.KIND_TASK_STOPPED
#: A could-not code as the reply plugin stamps it (``shared/reply_could_not.CODES``).
_CODE = re.compile(r"^[a-z_]{1,40}$")
DETAIL_MAX = 300
_TRANSPORT_ID = re.compile(r"^\S{3,600}$")
#: A matter the seat settled, as a handed request row's envelope carries it: the connector's id, and its number
#: where the seat knows it ("" where not). The same column-safe shapes the drafting envelope admits.
_MATTER_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_MATTER_NUMBER = re.compile(r"^[A-Za-z0-9 ._-]{0,64}$")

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
    # The handed request's (``handed.py``): who has it now, why it was handed, and the seat's deadline.
    "taker",
    "reason",
    "deadline_at",
    # The request's thread, an id (handed_mail.py): the tick queues a later email's row behind it.
    "conversation_id",
    # The transport's own id of the email, which the triage's could-not lines name it by.
    "request_graph_id",
    # When the workspace first read a handed request row (its claim): the triage flags one never started.
    "claimed_at",
    # When the workspace staged its finished result for SMD's check: the triage lists it waiting on the check.
    "staged_at",
    # Since when a drafting request has waited for the firm to approve a higher amount (drafting_usage_seat.py).
    "hold_at",
)

_OPEN_SQL_NO_TASKS = (
    f"SELECT {', '.join(OWED_COLUMNS)} "  # noqa: S608 - a fixed tuple of column names
    "FROM smd_owed WHERE closed_at IS NULL ORDER BY created_at"
)
_OPEN_SQL = (
    f"SELECT {', '.join(OWED_COLUMNS)} "  # noqa: S608 - a fixed tuple of column names
    "FROM smd_owed WHERE closed_at IS NULL "
    "AND id NOT IN (SELECT id FROM drafting_tasks WHERE state='delivered') ORDER BY created_at"
)

VERBS: tuple[str, ...] = ("smd_owed_record", "smd_owed_open")


def alert_row(kind: str, owed_id: str, request_ref: str, detail: str) -> dict[str, Any]:
    """The audit row that pages SMD (an internal task's, :data:`INTERNAL_KINDS`,
    is not sent up by the heartbeat, so it pages nobody)."""
    kind = both_names.heard(kind)
    meta = {
        "lane": _LANE[kind],
        "task_id": owed_id,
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
    handed.ensure(conn)
    return conn


def _text(value: Any, limit: int = 200) -> str:
    return str(value or "").strip()[:limit] if isinstance(value, (str, int)) else ""


def record(
    db_path: str | None,
    append: Callable[[dict[str, Any]], Any] | None,
    kind: str,
    request_ref: str,
    detail: str,
    *,
    page: bool = True,
    smds: bool = False,
    alert_detail: str | None = None,
    close_first: tuple[str, str, str] | None = None,
    refuse_if: Callable[[sqlite3.Connection], bool] | None = None,
    **fields: Any,
) -> bool:
    """Write the owed row and its audit row. True only when both landed; never raises.

    ``alert_detail``: what the audit row carries instead of ``detail``, for a
    row whose detail quotes the firm's own words (an operations request's line
    for SMD): the owed row is read only by SMD's triage, the audit log is kept.

    A stop that may be handed, with its reason on (``handover.reason_for``), is written as a
    handed request row; when the email already has one, nothing is written and True is answered (one row
    per email, a could-not final). ``page=False`` (a task's stop, ``handover.on_task_ended``) writes
    the row alone, and only as a handed request row. ``smds``: SMD's own item, whatever a handed request admits.

    THE SINGLE INSERT'S ID: the row is keyed on ``email_ref(request_ref, request_graph_id)``, with the transport's id
    beside it when the caller has one. A handed request row's note names each part of the email SMD has
    (:func:`email_handed.smds_parts`).

    ``close_first``: ``(lane, document_class, matter_number)`` of a request whose kind of work passed every check and
    is handed on (task_intake.hand): the items its accepted task would answer (:func:`_close_answered`) are closed
    in the same transaction, before the email is read as SMD's, and stay open unless the row is written.

    ``refuse_if``: called first, it takes the write lock (``BEGIN IMMEDIATE``) and reads under it; truthy writes
    nothing and answers False (the read bound's offer of an email the seat already answered, ``seat_note.offer``)."""
    if not db_path or (page and append is None):
        logger.warning("smd_owed: no database or ledger, %s for %s not recorded", kind, request_ref[-16:])
        return False
    from . import email_handed  # imports this module: read at call time

    owed_id = _ulid()
    graph_id = _text(fields.get("request_graph_id"), 600)
    request_ref = email_ref(request_ref, graph_id)
    code = _text(fields.get("refusal_code")) or kind
    reason = handed.reason_for(kind, code) if request_ref and not smds else ""
    try:
        conn = _connect(db_path)
        try:
            with conn:
                if refuse_if is not None and refuse_if(conn):  # the seat answered it itself: nothing is written
                    return False
                if close_first and reason:
                    lane, klass, number = close_first
                    _close_answered(conn, lane, request_ref, klass, number, f"handed to the workspace ({kind})")
                if reason and handed.held_for(conn, request_ref, graph_id):
                    conn.rollback()  # the email's row exists already: nothing of ours is written
                    return True
                if not page and not reason:
                    conn.rollback()  # no row written: every item closed above stays open
                    return False
                # One clock read: the row's opening and its handed request deadline are the same instant.
                opened = datetime.now(timezone.utc)
                envelope = fields.get("envelope")
                envelope = email_handed.with_parts(conn, envelope, request_ref, graph_id) if reason else envelope
                conn.execute(
                    "INSERT INTO smd_owed (id, created_at, kind, request_ref, document_class, matter_number, "
                    "refusal_code, detail, envelope_json, request_graph_id, taker, reason, deadline_at) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        owed_id,
                        handed.stamp(opened),
                        both_names.stored_word(kind),
                        request_ref,
                        _text(fields.get("document_class")),
                        _text(fields.get("matter_number")),
                        _text(fields.get("refusal_code")),
                        str(detail or "")[:DETAIL_MAX],
                        both_names.stored_json(envelope, sort_keys=True) if envelope is not None else None,
                        graph_id,
                        *map(both_names.stored_word, handed.row_values(reason, opened)),
                    ),
                )
        finally:
            conn.close()
        if not page:
            return True
    except sqlite3.IntegrityError:
        # Another stop of the same email opened its handed request row first (the one-row-per-email index).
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
    task_id: str,
    request_ref: str,
    document_class: str,
    matter_number: str,
    state: str,
) -> bool:
    """Record an addition that could not reach its draft (the task had ended
    ``state``), naming the task for SMD. The same email to the same task is one
    item: a repeat answers True while that item is open. Never raises."""
    ref = email_ref(_text(request_ref, 600))
    klass, number = _text(document_class), _text(matter_number)
    if db_path and ref and _open_addition(db_path, ref, task_id):
        return True
    detail = (
        f"addition to the {klass or 'document'} for matter {number or '(none named)'}; task {task_id} had ended {state}"
    )
    return record(
        db_path,
        append,
        KIND_ADDITION,
        ref,
        detail,
        document_class=klass,
        matter_number=number,
        envelope={"task_id": task_id},
    )


def _open_addition(db_path: str, ref: str, task_id: str) -> bool:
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
    return any(owed_rows.ended_task(r[0]) == task_id for r in rows)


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


#: The owed kinds a task accepted for the same email, class and matter answers (:func:`close_for_task`), each
#: closed only for a request of its own kind of work (``_LANE``).
ANSWERED_BY_TASK = (KIND_DRAFTING, KIND_ADDITION)


def _close_answered(
    conn: sqlite3.Connection, lane: str | None, request_ref: str, klass: Any, number: Any, why: str
) -> int:
    """Close the open :data:`ANSWERED_BY_TASK` items of ``lane`` (None: every one) for this email, class and matter,
    both read as :func:`_text` reads them when written. Nothing when either is empty: an item no task could answer."""
    klass, number = _text(klass), _text(number)
    kinds = [k for k in ANSWERED_BY_TASK if lane is None or _LANE.get(k) == lane]
    if not (klass and number and kinds):
        return 0
    return sum(
        conn.execute(
            "UPDATE smd_owed SET closed_at=?, closed_why=? WHERE kind=? AND request_ref=? "
            "AND document_class=? AND matter_number=? AND closed_at IS NULL",
            (_iso_utc(), why, k, request_ref, klass, number),
        ).rowcount
        for k in kinds
    )


def close_for_task(db_path: str | None, request_ref: str, document_class: str, matter_number: str, task_id: str) -> int:
    """A task was accepted for the same email, class AND matter: its open owed
    item is answered by that task, closed in the same step. One email asking for
    the same kind of document on two matters still owes the other one (review
    2026-11-19). Returns how many closed."""
    if not db_path:
        return 0
    try:
        conn = _connect(db_path)
        try:
            with conn:
                why = f"task {task_id} accepted for the same request"
                return _close_answered(conn, None, email_ref(request_ref), document_class, matter_number, why)
        finally:
            conn.close()
    except sqlite3.Error:
        logger.exception("smd_owed: the owed item for task %s could not be closed", task_id)
        return 0


def open_items(db_path: str) -> dict[str, Any]:
    """Every open owed item, and every delivered drafting task with a served set
    still unfiled or untold, with NO lookback: the triage lists each until it
    is closed. An owed item whose id is a delivered task (opened by
    :func:`open_task` and delivered by hand) is closed. ``finished``: each
    email of the last :data:`owed_rows.FINISHED_DAYS` days whose handed request the firm's workspace ended, its reply gone when it has
    one, and when; none with anything in ``owed``."""
    conn = _connect(db_path)
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        tasks = "drafting_tasks" in tables
        owed = _without_delivered_additions(conn, conn.execute(_OPEN_SQL if tasks else _OPEN_SQL_NO_TASKS).fetchall())
        from .drafting_waiting import stranded  # imports this module: read at call time

        waiting = stranded(conn)
        ended = owed_rows.finished(conn) if "handed_deliveries" in tables else {}
        delivered = (
            conn.execute(
                "SELECT id, state, matter_number, request_ref, delivery_json FROM drafting_tasks "
                "WHERE state='delivered' AND delivery_json LIKE '%served_sets%'"
            ).fetchall()
            if tasks
            else []
        )
    finally:
        conn.close()
    open_now = [dict(r) for r in owed] + waiting
    return {
        "owed": open_now,
        "owed_tasks": [owed_rows.task(r) for r in delivered if owed_rows.owes_a_set(r)],
        "finished": {ref: when for ref, when in ended.items() if ref not in owed_rows.refs(open_now)},
    }


def _without_delivered_additions(conn: sqlite3.Connection, owed: list[sqlite3.Row]) -> list[sqlite3.Row]:
    """An addition item, or a stopped task's handed request row (any kind of work), whose task has since been
    delivered (by hand, ``deliver_by_smd``, or resumed) is answered: dropped from the open read."""
    tables = {KIND_ADDITION: handed.DELIVERED_SQL[KIND_TASK_STOPPED], **handed.DELIVERED_SQL}
    ended = {
        r[0]: (both_names.heard(r[1]), owed_rows.ended_task(r[2]))
        for r in conn.execute("SELECT id, kind, envelope_json FROM smd_owed WHERE closed_at IS NULL")
        if both_names.heard(r[1]) in tables
    }
    delivered: dict[str, set[str]] = {}
    for kind in {k for k, _task in ended.values()}:
        try:
            delivered[kind] = {r[0] for r in conn.execute(tables[kind])}
        except sqlite3.OperationalError:  # that kind's table is not on this seat: nothing delivered
            delivered[kind] = set()
    return [r for r in owed if not (r["id"] in ended and ended[r["id"]][1] in delivered[ended[r["id"]][0]])]


def matter_fields(raw: Any) -> dict[str, Any]:
    """The row fields of the matter a seat sent with an owed item (``{"id", "number"}``): its envelope and
    its number, or {} when none was sent. Raises ValueError on any other shape, so a malformed matter is
    refused at the boundary and never stored as the row's matter."""
    if raw is None:
        return {}
    if not isinstance(raw, dict) or set(raw) - {"id", "number"} or "id" not in raw:
        raise ValueError("matter must be {id, number}")
    mid, number = raw["id"], raw.get("number", "")
    if not (isinstance(mid, str) and _MATTER_ID.match(mid)):
        raise ValueError("matter.id must be the matter's id")
    if not (isinstance(number, str) and _MATTER_NUMBER.match(number)):
        raise ValueError("matter.number must be the matter number")
    return {"envelope": {"matter": {"id": mid, "number": number}}, "matter_number": number}


#: Who set a handed request row's matter, beside it in the envelope: the seat inferred it (the matter a reply's turn
#: read or cited, or the one the thread's replies named), or the workspace set it. Both may be replaced by the
#: workspace until staging; a matter with no stamp (a task's or intake's) never is.
SET_BY, INFERRED = "matter_set_by", "inferred"


def inferred_matter(raw: Any) -> dict[str, Any]:
    """:func:`matter_fields` of the matter the overlay inferred for an owed item, stamped :data:`INFERRED`; {} when
    none was sent or it is malformed: the person was already told the Operator will reply in the thread, so the
    item is owed all the same, only without a matter."""
    try:
        fields = matter_fields(raw)
    except ValueError:
        return {}
    if fields:
        fields["envelope"][SET_BY] = INFERRED
    return fields


def record_verb(
    broker: BrokerContext, _action: str, request: dict[str, Any], _pid: int, _uid: int | None
) -> dict[str, Any]:
    """``smd_owed_record``: the agent records a help question or a rule not
    recorded, keyed on the email that asked. ``smd_told`` says whether it was."""
    kind = str(request.get("kind") or "")
    known = AGENT_KINDS | {KIND_NO_REPLY, KIND_HANDED} | SEAT_KINDS
    if kind not in known:
        raise ValueError(f"kind must be one of {sorted(known)}")
    ref = str(request.get("request_ref") or "")
    graph_id = str(request.get("request_graph_id") or "")
    if graph_id and not _TRANSPORT_ID.match(graph_id):
        raise ValueError("request_graph_id must be the email's id in the mailbox")
    bound = kind == KIND_NO_REPLY and request.get("at") == AT_READ_BOUND  # a turn still reading offers its email
    # The seat's word on an email of its own: by its RFC id, or as a look-into row is keyed, the transport's.
    if (bound and _MESSAGE_ID.match(ref)) or (kind in SEAT_KINDS and _TRANSPORT_ID.match(ref)):
        from . import seat_note

        return seat_note.verb(broker.audit_db_path, kind, email_ref(ref, graph_id), request)
    from . import email_handed

    ledger = broker.ledger
    append = ledger.append if ledger is not None else None
    fields: dict[str, Any] = {"request_graph_id": graph_id}
    if kind in (KIND_NO_REPLY, KIND_NOT_FULFILLED, KIND_HANDED):
        fields |= inferred_matter(request.get("matter"))
    if kind in (KIND_NOT_FULFILLED, KIND_HANDED):
        return {
            "ok": True,
            "smd_told": email_handed.left_waiting(broker.audit_db_path, append, kind, ref, request, fields),
        }
    # A stated rule may have been said in a chat, which has no email; no other kind may be recorded without one.
    if not _MESSAGE_ID.match(ref) and not (kind in STATED_KINDS and is_chat(ref)):
        raise ValueError("request_ref must be the asking email's message id")
    if kind == KIND_NO_REPLY:
        # SMD is not told here: ``handed`` False means the ticker sends SMD's alarm card itself.
        return {"ok": True, "smd_told": False, "handed": hand_over_no_reply(broker.audit_db_path, ref, **fields)}
    told = record(broker.audit_db_path, append, kind, ref, str(request.get("detail") or ""), **fields)
    return {"ok": True, "smd_told": told}


def hand_over_no_reply(db_path: str | None, request_ref: str, **fields: Any) -> bool:
    """Hand a request nothing answered to the firm's workspace: True when its handed request row is open now
    (opened by this call, or already there for this email), False when it is not handed (the reason
    is off on this seat, or the write failed), and then the caller alarms SMD as before. Writes no audit row
    and pages nobody. ``fields``: the email's id in the mailbox, and :func:`matter_fields` of the
    matter the thread's replies named, put on the row. Never raises."""
    return record(db_path, None, KIND_NO_REPLY, request_ref, NO_REPLY_DETAIL, page=False, **fields)


def owe_not_fulfilled(
    db_path: str | None, append: Callable[[dict[str, Any]], Any] | None, request_ref: str, code: Any, **fields: Any
) -> bool:
    """Record a reply that left the person waiting, once per email: when any
    item is already open for the same email (a help question, an earlier
    could-not reply) the person is already owed, and True is answered without
    a second row. A stated rule is no such item: it closes on its own install
    (``_open_for``). It answers "has SMD been told", and no more: an email the turn hands goes by
    :func:`email_handed.hand_over_email`. ``fields``: the email's id in the mailbox, and :func:`matter_fields` of the matter the
    reply's turn settled, put on the row so the workspace that takes it reads that matter. Never raises."""
    found = str(code or "")
    if not _CODE.match(found):
        found = "other"
    if db_path and _open_for(db_path, request_ref, str(fields.get("request_graph_id") or "")):
        return True
    detail = f"the reply did not give them what they asked ({found})"
    return record(db_path, append, KIND_NOT_FULFILLED, request_ref, detail, refusal_code=found, **fields)


def _open_for(db_path: str, request_ref: str, graph_id: str = "") -> bool:
    """An item already owes this email's ask (an open operations request
    does: SMD's decision is its answer). An item about a rule (:data:`RULE_KINDS`) does not: it closes when the
    rule is recorded or installs, and an ask beside the rule would then be owed nowhere (review 2026-12-02)."""
    try:
        conn = _connect(db_path)
        try:
            rows = of_email(conn, request_ref, graph_id)
            return any(r["closed_at"] is None and r["kind"] not in RULE_KINDS for r in rows)
        finally:
            conn.close()
    except sqlite3.Error:
        logger.exception("smd_owed: the open items for a request could not be read")
        return False  # recorded again rather than lost


def open_verb(
    broker: BrokerContext, _action: str, _request: dict[str, Any], _pid: int, _uid: int | None
) -> dict[str, Any]:
    """``smd_owed_open``: the no-lookback read the seat's ``smd_owed`` runtime
    kind serves to the hourly triage."""
    if not broker.audit_db_path:
        raise ValueError("no audit database on this broker")
    return {"ok": True, **open_items(broker.audit_db_path)}


HANDLERS = {"smd_owed_record": record_verb, "smd_owed_open": open_verb}


# -- staff: open a refused request as a task, so the hand delivery can be recorded


def open_task(db_path: str, tasks_dir: str, owed_id: str) -> str:
    """Create the drafting task a refused request never became: its ledger row in
    ``failed``, and its task dir (the envelope the runner would have claimed, and
    a daemon state of ``failed``), under the owed item's own id. Then
    ``python -m tasks.drafting.deliver_by_smd <owed_id> <record.json> --by <you>`` records
    the hand delivery, and a change request in the same thread revises it.
    A rerun after a part-way failure finishes it; a task that has moved past
    ``failed`` is refused. Raises ValueError on anything it cannot do."""
    from .drafting_ledger import CREATE_SQL as TASKS_SQL
    from .drafting_ledger import digest, queue_record, validate_envelope

    conn = _connect(db_path)
    try:
        conn.execute(TASKS_SQL)
        row = conn.execute("SELECT * FROM smd_owed WHERE id = ? AND kind = ?", (owed_id, KIND_DRAFTING)).fetchone()
        if row is None or not row["envelope_json"]:
            raise ValueError(f"no refused drafting request {owed_id} is recorded")
        have = conn.execute("SELECT state FROM drafting_tasks WHERE id = ?", (owed_id,)).fetchone()
        if have is not None and have[0] != "failed":
            raise ValueError(f"task {owed_id} is already {have[0]}; nothing was written")
        kept = both_names.fields(json.loads(row["envelope_json"]))
        env = validate_envelope({k: v for k, v in kept.items() if k != "revise_of"})
        now = _iso_utc()
        conn.execute(
            "INSERT OR IGNORE INTO drafting_tasks (id, created_at, updated_at, state, matter_id, matter_number, "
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
        jd = Path(tasks_dir) / owed_id
        jd.mkdir(parents=True, mode=0o700, exist_ok=True)
        _write(jd / "envelope.json", both_names.stored_json(queue_record(env, owed_id), indent=1, sort_keys=True))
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
    # Each under its earlier name too: this is typed from a runbook or an alert that may be of another release.
    op = sub.add_parser("open-task", aliases=["open-job"], help="open a refused drafting request as a failed task")
    op.add_argument("owed_id")
    op.add_argument("--db", required=True, help="the broker's audit database (the drafting ledger's)")
    op.add_argument("--tasks-dir", "--jobs-dir", required=True, help="the tasks daemon's drafting task directory root")
    args = ap.parse_args(argv)
    try:
        print(open_task(args.db, args.tasks_dir, args.owed_id))
    except (ValueError, sqlite3.Error, OSError) as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
