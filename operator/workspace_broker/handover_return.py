"""The handed request's return, seat side (docs/plans/job-runner/map.md).

The firm's workspace takes an open handed request row (``handover.py``), does the work, and reports back here
through four root-only verbs, each run by root's ``tasks.handover_seat`` command, which the workspace
driver calls over the seat's own ssh (``workrunner_adapters/seat_calls.py``):

* ``handed_row``: one open handed request row with what the workspace lays out as inputs: the request
  email's id, the matter, the stop, the deadline, the envelope the seat recorded (the request's own
  words, as the refused task's envelope holds them) and the documents the thread's tasks delivered
  (``DraftingLedger.proven_files``), and the request's Graph id and thread (``handed_mail``). The first
  read is the workspace's claim (``claimed_at``), and the Record's entry that the work started
  (``handed_record``). A row not open, or not the workspace's, is refused.
* ``handed_answered``: whether a reply went out in the row's thread after its claim (``answered_since.py``),
  asked by the workspace's finish before anything is filed or sent; with ``reclaim`` the claim moves to now,
  so the thread the work is read again with holds that reply. Nothing is closed: the agent judges what is left.
* ``handed_mail``: the request email and its thread, read by id from the Operator's mailbox up to the
  claim (``handover_mail.py``), for the workspace only;
* ``handed_deliver``: the row delivered (recorded in ``handover_deliveries``, with the Record's entry for the
  documents it filed, ``handed_record``; the reply writes its own). The filed documents (each read back by id on the matter,
  with its sha256) and the workspace's own ``message``, or with none an answer's checked sentences in code's
  fixed words (``handover_settle.reply_text``), are recorded in ``handover_deliveries`` and the row is closed. The
  reply then goes out once, in code, through the broker's own ``task_note_send`` (no model, no gateway
  turn) under the bound-reply claim as kind ``handover_job`` (``reply_binding.py``; this module's
  :class:`HandedLedger` marks it). A row another route
  delivered meanwhile (closed) answers ``already_delivered``; nothing is recorded twice. It closes only its own
  row: another request in the same conversation is never closed by it (:func:`deliver`).
* ``handed_end``: the workspace could not: the row ends could-not with one code of the closed list
  (``handover.COULD_NOT``), goes back to SMD and pages (``handover.end_could_not``). What the agent saw
  never reaches the seat: only the code.
* ``handed_stage``: the workspace finished the row and STAGED it for SMD's check
  (workrunner_adapters/handover_staged.py): nothing filed, nothing sent. The row stays open and the
  workspace's; ``staged_at`` is set once and its deadline moves to ``handover.STAGED_DEADLINE`` from then, so
  the seat's 3-hour clock never ends a result that only waits on the check. A row not open, or not the
  workspace's, is refused.
* ``handed_stop_open``: row g. A task the workspace ran that ended held opens a handed request row naming
  the task, by the one rule (``handover.hands_over``), when the seat has ``job_stopped`` on and the task
  filed nothing. A task of the general kind (``as_asked``) never opens one, so a handed request can never hand
   again.

Ids and codes only in every audit row (Law 15).
"""

from __future__ import annotations

import json
import re
import sqlite3
from typing import Any, Callable

from records_contract import both_names

from . import (
    answered_since,
    handover,
    handover_chron,
    handover_correct,
    handed_record,
    handover_settle,
    handover_tasks,
    litigation_handed,
    rule_said,
    seat_note,
    seat_writes,
    smd_owed,
)
from .audit_ledger import _iso_utc
from .broker_context import BrokerContext

CREATE_SQL = (
    "CREATE TABLE IF NOT EXISTS handover_deliveries ("
    "owed_id TEXT PRIMARY KEY, delivered_at TEXT NOT NULL, form TEXT NOT NULL, files_json TEXT NOT NULL, "
    "text TEXT NOT NULL, reply_sent_at TEXT, reply_key TEXT, attach_json TEXT NOT NULL DEFAULT '[]')"
)
ADD_ATTACH = "ALTER TABLE handover_deliveries ADD COLUMN attach_json TEXT NOT NULL DEFAULT '[]'"
_ULID = re.compile(r"^[0-9A-HJKMNP-TV-Z]{26}$")
_KIND = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
VERBS: tuple[str, ...] = (
    "handed_row",
    "handed_mail",
    "handed_deliver",
    "handed_end",
    "handed_stage",
    "handed_stop_open",
    "handed_answered",
)


class Refused(ValueError):
    """The call cannot be done; ``code`` says why, and nothing was written."""

    def __init__(self, code: str, why: str) -> None:
        super().__init__(f"{code}: {why}")
        self.code = code


def _connect(db_path: str) -> sqlite3.Connection:
    conn = smd_owed._connect(db_path)
    conn.execute(CREATE_SQL)
    if "attach_json" not in {r["name"] for r in conn.execute("PRAGMA table_info(handover_deliveries)")}:
        try:
            conn.execute(ADD_ATTACH)
        except sqlite3.OperationalError as exc:  # another of the broker's threads added it since
            if "duplicate column" not in str(exc):
                raise
    return conn


def _owed_id(value: Any) -> str:
    text = str(value or "")
    if not _ULID.match(text):
        raise Refused("bad_id", "the row is named by its id")
    return text


def _envelope(raw: Any) -> dict[str, Any]:
    return both_names.read_text(raw)


def _delivered_files(db_path: str, env: dict[str, Any], klass: str = "", owed_id: str = "") -> list[dict[str, Any]]:
    """The documents SMD delivered that the row's work may revise, each as it was proven on the matter; [] when
    none or unread. A stopped task's row: that task's files. A firm task request (its envelope names its kind of work,
    task_intake): every document delivered on its matter, of its class when it names one (a drafting request that
    names none, an ask outside the listed documents: of every class, since the email may be about any of them),
    whichever route filed it: a seat task (``drafting_tasks``, by its read-back), or an earlier handed request
    (``handover_deliveries``, newest first). One file id once: a handed request's newest version of a file stands for
    it (a revision files a new version under the same id)."""
    task = str(env.get("revise_of") or env.get("job_id") or "")
    from .drafting_ledger import DraftingLedger

    out: dict[str, dict[str, Any]] = {}
    try:
        if not env.get("lane"):
            return (DraftingLedger(db_path, "").proven_files(task) or []) if _ULID.match(task) else []
        matter = _matter_id(db_path, env)
        if not matter:
            return []
        # A drafting request naming no class: every class's (None). A class "" of any other kind of work: none.
        scope = None if env.get("lane") == "drafting" and not klass else klass
        for f in _handed_on_matter(db_path, matter, str(env.get("lane") or ""), scope, owed_id):
            out.setdefault(f["file_id"], f)
        ledger = DraftingLedger(db_path, "")
        tasks = [task] if _ULID.match(task) else []
        tasks += [str(r["id"]) for r in ledger.delivered_on_matter(matter, scope) if str(r["id"]) != task]
        for j in tasks:
            for f in ledger.proven_files(j) or []:
                if f.get("file_id"):
                    out.setdefault(str(f["file_id"]), {**f, "prior_job_id": j})
    except (sqlite3.Error, OSError, ValueError, TypeError):
        pass  # what was read so far
    # Of every class (a drafting request naming none): the ten newest files of handed requests first, then seat tasks'.
    return list(out.values())[: 10 if env.get("lane") == "drafting" and not klass else None]


def _handed_on_matter(db_path: str, matter: str, lane: str, klass: str | None, owed_id: str) -> list[dict[str, Any]]:
    """Every document an earlier handed request made for a task of the same kind of work and matter, newest first by
    when its bytes were delivered or last corrected (``handed_correct``), of the same document class
    (``klass`` None: of any; a task's own, or its row's from before tasks), each
    ``{role, file_id, name, size, sha256}`` as its delivery read it back; [] when none or unread."""
    conn = _connect(db_path)
    try:
        rows = conn.execute(
            "SELECT o.envelope_json, o.document_class, d.files_json, d.delivered_at FROM handover_deliveries d "
            "JOIN smd_owed o ON o.id = d.owed_id WHERE d.owed_id != ?",
            (owed_id,),
        ).fetchall()
    except sqlite3.Error:
        return []  # no handed request delivered yet on this seat: its table is not there
    finally:
        conn.close()
    out = []
    for r in rows:
        env = _envelope(r["envelope_json"])
        tasks = {t["id"]: t for t in _tasks(db_path, env)}
        first = next(iter(tasks.values()))
        for f in json.loads(r["files_json"] or "[]"):
            t = tasks.get(f.get("task"), first) if isinstance(f, dict) else first
            of = t.get("document_class", "") if handover.TASKS in env else r["document_class"]
            if t["lane"] != lane or t["matter_id"] != matter or klass not in (None, of):
                continue
            if isinstance(f, dict) and f.get("file_id") and f.get("name"):
                at = handover_correct.recorded_at(f, r["delivered_at"])
                out.append((at, {"role": "draft", "file_id": str(f["file_id"]), "name": str(f["name"]),
                                 "size": f.get("bytes"), "sha256": f.get("sha256")}))  # fmt: skip
    return [f for _at, f in sorted(out, key=lambda x: x[0], reverse=True)]


def _inferred(env: dict[str, Any]) -> bool:
    """Whether the row's matter is only the seat's guess (``smd_owed.INFERRED``): never prepared from or filed on
    until the workspace confirms it (``handed_matter``)."""
    return env.get(smd_owed.SET_BY) == smd_owed.INFERRED


def _matter_id(db_path: str, env: dict[str, Any]) -> str:
    """The matter the row was handed on: the envelope's, else the stopped task's own; "" when none, or when
    it is only the seat's guess (:func:`_inferred`). Every reader of a row's matter comes through here."""
    if _inferred(env):
        return ""
    found = env.get("matter")
    if isinstance(found, dict) and str(found.get("id") or "").strip():
        return str(found["id"])
    task = str(env.get("revise_of") or env.get("job_id") or "")
    if not _ULID.match(task):
        return ""
    try:
        return str((_work_kind_row(db_path, task, MATTER_LOOKUP) or ("",))[0] or "")
    except sqlite3.Error:
        return ""  # unread: the row is answered, never filed to (the design's section 2)


def _tasks(db_path: str, env: dict[str, Any]) -> list[dict[str, Any]]:
    """The row's tasks, its first on the row's own matter wherever that is read from (:func:`_matter_id`)."""
    first, *rest = handover.tasks_of(env)
    return [{**first, "matter_id": first["matter_id"] or _matter_id(db_path, env) or None}, *rest]


def _delivered(db_path: str, row: sqlite3.Row, env: dict[str, Any], tasks: list[dict[str, Any]]) -> list[Any]:
    """:func:`_delivered_files` of every task of the row, one file once."""
    owed_id = str(row["id"])
    found = _delivered_files(db_path, env, str(row["document_class"] or ""), owed_id)
    for t in tasks[1:]:
        on = {"lane": t["lane"], "matter": {"id": t["matter_id"]}}
        found += _delivered_files(db_path, on, t.get("document_class", ""), owed_id)
    return list({f["file_id"]: f for f in reversed(found)}.values())[::-1]


#: The stopped task's matter, per kind ledger as its CREATE_SQL names the columns (a litigation
#: list, a negotiation watch and a note name no matter).
MATTER_LOOKUP: dict[str, str] = {
    "drafting_tasks": "SELECT matter_id FROM drafting_tasks WHERE id = ?",
    "medchron_tasks": "SELECT matter_id FROM medchron_tasks WHERE id = ?",
    "demand_tasks": "SELECT matter_id FROM demand_tasks WHERE id = ?",
}


def _work_kind_row(db_path: str, job_id: str, lookup: dict[str, str]) -> tuple[Any, ...]:
    """The first kind ledger's row for ``job_id`` (each statement run only where its table exists, so a wrong
    column is an error, never read as "no such job"); () when no ledger holds it."""
    conn = sqlite3.connect(db_path, timeout=5.0)
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for table, statement in lookup.items():
            if table in tables:
                row = conn.execute(statement, (job_id,)).fetchone()
                if row is not None:
                    return tuple(row)
    finally:
        conn.close()
    return ()


def read_open(db_path: str, owed_id: str) -> sqlite3.Row:
    """The open handed request row the workspace's; Refused otherwise."""
    conn = _connect(db_path)
    try:
        row = conn.execute("SELECT * FROM smd_owed WHERE id = ?", (_owed_id(owed_id),)).fetchone()
    finally:
        conn.close()
    if row is None or not row["reason"]:
        raise Refused("no_such_row", "there is no hand-over row with that id")
    if row["closed_at"] is not None:
        raise Refused("already_delivered", "the row is closed")
    if row["taker"] != handover.TAKER_WORKSPACE:
        raise Refused("not_the_workspaces", "the row went back to SMD")
    return row


def read_row(db_path: str, owed_id: str, claim: bool = True) -> dict[str, Any]:
    """The open handed request row the workspace works from, claimed. Refused unless open and the workspace's. One that
    waits for the firm (``drafting_usage_seat.row``) stays unclaimed: nothing of it has begun."""
    read_open(db_path, owed_id)
    if claim:
        handover_settle.claim(db_path, owed_id)
    row = read_open(db_path, owed_id)
    env = _envelope(row["envelope_json"])
    guess = env.pop("matter", {}) if _inferred(env) else {}
    guessed = guess if isinstance(guess, dict) else {}
    tasks = _tasks(db_path, env)
    return {
        "id": row["id"],
        "kind": row["kind"],
        "reason": row["reason"],
        "refusal_code": row["refusal_code"],
        "request_ref": row["request_ref"],
        "document_class": row["document_class"],
        "matter_number": "" if _inferred(env) else row["matter_number"],
        "deadline_at": row["deadline_at"],
        "request_graph_id": row["request_graph_id"],
        "conversation_id": row["conversation_id"],
        "claimed_at": row["claimed_at"],
        "envelope": seat_writes.beside(db_path, row, env, [*(t["matter_id"] for t in tasks), guessed.get("id")]),
        "tasks": tasks,
        # A row with no settled matter may be answered, never filed to (the design's section 2).
        "matter_id": _matter_id(db_path, env),
        # The seat's guess, apart: the workspace confirms it, or another, through ``handed_matter``.
        "inferred_matter_id": str(guessed.get("id") or ""),
        "inferred_matter_number": str(guessed.get("number") or ""),
        "delivered": _delivered(db_path, row, env, tasks),
        "seat_turn_open": seat_note.still_open(env),  # the seat's turn on one of its emails still runs
    }


def answered(db_path: str, owed_id: str, reclaim: bool = False, ops: Any = None) -> dict[str, Any]:
    """Whether a reply went out in the open row's thread after its claim (a read: the audit log, then the
    Operator's mailbox, ``answered_since.py``). With ``reclaim`` the claim moves to now instead, so the thread
    the work is read again with holds that reply. Refused unless open and the workspace's, and when the ledger or
    the mailbox cannot be read (the caller files and sends nothing, and waits)."""
    row = read_open(db_path, owed_id)
    conn = _connect(db_path)
    try:
        if reclaim:
            now = _iso_utc()
            with conn:
                conn.execute("UPDATE smd_owed SET claimed_at = ? WHERE id = ? AND closed_at IS NULL", (now, row["id"]))
            return {"ok": True, "claimed_at": now}
        try:
            if answered_since.since_claim(conn, row):
                return {"ok": True, "answered": True}
        except sqlite3.Error as exc:
            raise Refused("ledger_unread", "the audit log could not be read") from exc
        if ops is None:
            raise Refused("no_mailbox", "no mailbox to read the thread from")
        try:
            return {"ok": True, "answered": answered_since.in_mailbox(conn, row, ops)}
        except Exception as exc:
            raise Refused("mailbox_unread", "the request's thread could not be read") from exc
    finally:
        conn.close()


def _chron(fn: Callable[..., Any], *args: Any) -> Any:
    try:
        return fn(*args)
    except handover_chron.Bad as exc:
        raise Refused(exc.code, str(exc)) from exc


def deliver(
    db_path: str,
    append: Callable[[dict[str, Any]], Any] | None,
    owed_id: str,
    form: str,
    files: Any,
    answer: Any,
    chronology: Any = None,
    message: Any = None,
    ops: Any = None,
    answered_by: Any = None,
    attach: Any = None,
    left: Any = None,
) -> dict[str, Any]:
    """Record the row delivered and close it, once. Raises Refused; ``already_delivered`` is an answer.
    ``message``: the workspace's own reply text (``handover_settle.reply_text``); the quiet ending
    (``handover_settle.QUIET``) names the reply that answered (``answered_by``), checked in ``ops``'s mailbox, as the
    facts of the other one (``nothing_asked``) are.

    ``attach``: the papers of the matter's file the one reply carries (``handover_settle.papers``), held to what the
    send will hold them to before anything is written, so a refused set never goes out as words alone.

    Each file and paper names its task. A list not made is told to SMD and said in the reply, and ``left``, the
    workspace's words for what else it could not make, is told to SMD (handover_tasks). A chronology's document
    delivery (its file's task) also records the chronology's page debit and covered set (handover_chron ``debit``) in
    the same transaction; one without them is refused before anything is written, so no chronology reaches the firm
    off the page allowance.

    A delivery closes its own row and no other. Another row of the conversation still open is offered next
    (finisher/candidates.py) and ends by its own delivery, or by its own quiet ending naming this reply
    (``answered_by``), which bin/ops-supervisor takes only for a row its lead was given. Until 2026-12-23 a delivery
    also closed every unclaimed row of its conversation opened before its claim, on the guess that the thread read
    with it held that email and the reply answered it; no lead had been given that row, and a request was closed
    unanswered."""
    owed_id = _owed_id(owed_id)
    proven = handover_settle.files(files)
    papers = handover_settle.papers(attach)
    text = handover_settle.reply_text(form, proven, answer, message, bool(papers))
    conn = _connect(db_path)
    try:
        lane = conn.execute("SELECT * FROM smd_owed WHERE id = ?", (owed_id,)).fetchone()
        handover_settle.quiet_ok(lane, form, ops, answered_by)
    finally:
        conn.close()
    handover_settle.vet(ops, lane, papers)
    seat_note.hold_reply(lane)  # refused, a quiet ending too, while the seat's own turn on the email runs
    to = rule_said.goes_to(db_path, ops, lane)
    env = _envelope(lane["envelope_json"]) if lane is not None else {}
    filed, tasks = handover_tasks.filed(env, proven, papers), _tasks(db_path, env)
    charged = _chron(handover_chron.task, tasks, filed)
    if charged:
        _chron(handover_chron.pages, chronology)  # refused here, before any write, when missing or malformed
        from .medchron_ledger import MedchronLedger

        MedchronLedger(db_path)  # its table and columns, before the transaction that writes the debit
    conn = _connect(db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT * FROM smd_owed WHERE id = ?", (owed_id,)).fetchone()
        if row is None or not row["reason"]:
            conn.rollback()
            raise Refused("no_such_row", "there is no hand-over row with that id")
        if row["closed_at"] is not None:
            owes = _rule_reply_unsent(conn, owed_id)
            conn.rollback()
            return {"ok": True, "delivered": False, "code": "already_delivered", **owes}
        if row["taker"] != handover.TAKER_WORKSPACE:
            conn.rollback()
            raise Refused("not_the_workspaces", "the row went back to SMD")
        now = _iso_utc()
        # A list the workspace built ends with its request, and code adds what the run counted to its one reply.
        counted = litigation_handed.end(conn, owed_id, now, filed)
        said = handover_tasks.owe(conn, now, row, filed, left)
        # The sentence for a standing rule stated or taken back in the email. On a quiet ending it is the whole reply.
        ruled = rule_said.add(conn, row, text, to)
        text = ruled if form in handover_settle.QUIETS else "\n\n".join(filter(None, (text, counted, said, ruled)))
        conn.execute(
            "INSERT INTO handover_deliveries (owed_id, delivered_at, form, files_json, text, attach_json) "
            "VALUES (?,?,?,?,?,?)",
            (owed_id, now, form, json.dumps(proven, sort_keys=True), *handover_settle.kept_reply(text, papers)),
        )
        why = handover_settle.closed_why(form)
        conn.execute("UPDATE smd_owed SET closed_at = ?, closed_why = ? WHERE id = ?", (now, why, owed_id))
        if charged:
            on = {**dict(row), "matter_number": charged.get("matter_number") or row["matter_number"]}
            _chron(handover_chron.debit, conn, db_path, on, owed_id, now, chronology, charged["matter_id"] or "")
        owes = _rule_reply_unsent(conn, owed_id)
        conn.commit()
    finally:
        conn.close()
    handed_record.filed(db_path, row, tasks, proven)
    return {"ok": True, "delivered": True, **owes}


def _rule_reply_unsent(conn: sqlite3.Connection, owed_id: str) -> dict[str, bool]:
    """``reply_owed`` for a quiet ending that still has to say one sentence about a standing rule (:mod:`rule_said`)."""
    row = conn.execute(
        "SELECT form, text, reply_sent_at FROM handover_deliveries WHERE owed_id = ?", (owed_id,)
    ).fetchone()
    owed = row is not None and row["form"] in handover_settle.QUIETS and row["text"] and not row["reply_sent_at"]
    return {"reply_owed": True} if owed else {}


#: The kind ledgers a workspace task's request is found in by the task's id, each one literal statement: the
#: request email, the matter's number ("" where the kind keeps none) and its delivery record (NULL where none).
TASK_LOOKUP: dict[str, str] = {
    "drafting_tasks": "SELECT request_ref, matter_number, delivery_json, 0 FROM drafting_tasks WHERE id = ?",
    "medchron_tasks": "SELECT request_ref, matter_number, delivery_json, 0 FROM medchron_tasks WHERE id = ?",
    "demand_tasks": "SELECT request_ref, matter_number, delivery_json, 0 FROM demand_tasks WHERE id = ?",
    "litigation_tasks": "SELECT request_ref, '', delivery_json, 0 FROM litigation_tasks WHERE id = ?",
    # SMD's always: a negotiation watch enters offers and emails the firm per offer, and a note sends SMD's own
    # words; neither keeps a record that tells nothing was sent, so neither is ever handed (fails closed).
    "negotiation_tasks": "SELECT request_ref, '', NULL, 1 FROM negotiation_tasks WHERE id = ?",
    "note_tasks": "SELECT request_ref, '', NULL, 1 FROM note_tasks WHERE id = ?",
}


def _task_request(db_path: str, job_id: str) -> tuple[str, str, bool]:
    """(request email, matter number, filed or SMD's alone) of a seat task by its id, from whichever kind ledger
    has it; ("", "", False) when none does."""
    row = _work_kind_row(db_path, job_id, TASK_LOOKUP)
    if not row:
        return "", "", False
    return str(row[0] or ""), str(row[1] or ""), bool(row[3]) or handover.filed({"delivery_json": row[2]})


def _handed(db_path: str, request_ref: str) -> str:
    """``open`` when the email's handed request row is open with the workspace, ``ended`` when it has one in any
    other state (delivered, or back with SMD and paged), else ""."""
    conn = _connect(db_path)
    try:
        row = conn.execute(
            "SELECT taker, closed_at FROM smd_owed WHERE request_ref = ? AND reason != '' LIMIT 1", (request_ref,)
        ).fetchone()
    finally:
        conn.close()
    if row is None:
        return ""
    return "open" if row["taker"] == handover.TAKER_WORKSPACE and row["closed_at"] is None else "ended"


def open_stop(
    db_path: str,
    append: Callable[[dict[str, Any]], Any] | None,
    *,
    job_id: str,
    kind: str,
    stop_code: str,
    request_ref: str = "",
    matter_number: str = "",
) -> bool:
    """Row g: a task the workspace ran that ended held opens a handed request row by the one rule
    (``handover.hands_over``, its reason ``job_stopped`` on). The request and the matter are the task's own,
    read from its kind's ledger when the workspace does not name them. False, so SMD is told as before, when
    the stop is SMD's alone, the task filed something, the email's handed request already ended (one per email: a
    could-not is final), or the row could not be written. True when the email's row is open with the
    workspace, new or already (no second handed request for one request)."""
    if kind == handover.GENERAL_KIND or not _KIND.match(kind) or not _ULID.match(job_id):
        return False
    try:
        found_ref, found_number, filed = _task_request(db_path, job_id)
    except sqlite3.Error:
        return False  # the task's ledger could not be read: SMD is mailed, never a handed request on a guess
    request_ref, matter_number = request_ref or found_ref, matter_number or found_number
    if not request_ref or filed or not handover.reason_for(handover.KIND_WORKSPACE_STOPPED, stop_code):
        return False
    state = _handed(db_path, request_ref)
    if state:
        return state == "open"
    detail = f"{kind} job {job_id} for matter {matter_number or '(none named)'} stopped on the workspace: {stop_code}"
    if not smd_owed.record(
        db_path,
        append,
        handover.KIND_WORKSPACE_STOPPED,
        request_ref,
        detail,
        page=False,
        document_class=kind,
        matter_number=matter_number,
        refusal_code=stop_code,
        envelope={"job_id": job_id, "kind": kind},
    ):
        return False
    return _handed(db_path, request_ref) == "open"


class HandedLedger:
    """The bound reply's view of a handed request (``reply_binding`` kind ``handover_job``): one row per
    delivered handed request, its reply marked once."""

    def __init__(self, db_path: str) -> None:
        self.db_path = db_path

    def read(self, owed_id: str) -> dict[str, Any] | None:
        conn = _connect(self.db_path)
        try:
            row = conn.execute(
                "SELECT o.id, o.request_ref, o.matter_number, o.taker, o.closed_at, o.reason, o.created_at, "
                "d.form, d.text, d.files_json, d.attach_json, "
                "d.delivered_at, d.reply_sent_at, d.reply_key FROM smd_owed o LEFT JOIN handover_deliveries d ON d.owed_id = o.id "
                "WHERE o.id = ? AND o.reason != ''",
                (owed_id,),
            ).fetchone()
        finally:
            conn.close()
        if row is None:
            return None
        delivered = row["text"] is not None
        since = row["reason"] == handover.NO_REPLY and row["form"] not in handover_settle.QUIETS
        return {
            "id": row["id"],
            # Never "held": a held row is replyable on other kinds of work; a handed request back with SMD has no reply.
            "state": "delivered" if delivered else ("could_not" if row["taker"] == handover.TAKER_SMD else "running"),
            "attempt": 1,
            "request_ref": row["request_ref"],
            # No requester column: the reply goes to the sender of the email the seat recorded
            # (reply_binding reads it from the mailbox and still holds it to inbound_allow_from).
            "requester": "",
            "matter_number": row["matter_number"],
            "form": row["form"],
            **handover_settle.read_reply(row["text"], row["attach_json"]),  # its text and papers (reply_binding)
            "reply_sent_at": row["reply_sent_at"],
            # A reply this mailbox sent in the thread after the delivery refuses the bound one
            # (thread_answered.after_finish): a person already answered. A request handed because
            # nothing answered it counts from the request's own arrival (``since_request``: the binding
            # puts the email's received time here), so any reply to it, the seat's late one or a hand reply,
            # refuses the workspace's, and a reply to another email of the thread does not; the row's opening stands in when that time cannot be read.
            # A quiet ending that says one sentence about a rule is sent beside the reply that answered.
            "updated_at": (row["created_at"] if since else row["delivered_at"]) or "",
            "since_request": since,
        }

    def mark_replied(self, owed_id: str, key: str = "reply") -> bool:
        conn = _connect(self.db_path)
        try:
            cur = conn.execute(
                "UPDATE handover_deliveries SET reply_sent_at = ?, reply_key = ? WHERE owed_id = ? AND "
                "(reply_key IS NULL OR reply_key != ?)",
                (_iso_utc(), key, owed_id, key),
            )
            conn.commit()
            return cur.rowcount == 1
        finally:
            conn.close()

    def unmark_replied(self, owed_id: str, key: str) -> None:
        conn = _connect(self.db_path)
        try:
            conn.execute(
                "UPDATE handover_deliveries SET reply_sent_at = NULL, reply_key = NULL WHERE owed_id = ? AND reply_key = ?",
                (owed_id, key),
            )
            conn.commit()
        finally:
            conn.close()


# -- the verbs (root only) ---------------------------------------------------------------------------


def _db(broker: BrokerContext) -> str:
    if not broker.audit_db_path:
        raise ValueError("no audit database on this broker")
    return str(broker.audit_db_path)


def _append(broker: BrokerContext) -> Callable[[dict[str, Any]], Any] | None:
    return broker.ledger.append if broker.ledger is not None else None


def _answer(fn: Callable[[], dict[str, Any]]) -> dict[str, Any]:
    try:
        return fn()
    except Refused as exc:
        return {"ok": False, "error": exc.code}


def verb(broker: BrokerContext, action: str, request: dict[str, Any], _pid: int, _uid: int | None) -> dict[str, Any]:
    from . import drafting_usage_seat, handover_mail

    db = _db(broker)
    if action == "handed_row":
        owed = str(request.get("owed_id") or "")
        if broker.msgraph is not None:
            try:
                handover_mail.fill(db, handover_mail.resolver(broker.msgraph))
            except Exception:  # noqa: BLE001 - the row is answered all the same; its ids are filled later
                pass
        return _answer(lambda: handover_settle.row_answer(broker.msgraph, drafting_usage_seat.row(broker, db, owed)))
    if action == "handed_mail":
        if broker.msgraph is None:
            return {"ok": False, "error": "no_mailbox"}
        ops = broker.msgraph
        return _answer(lambda: handover_mail.mail(db, ops, str(request.get("owed_id") or "")))
    if action == "handed_deliver":
        attach = request.get("attach")
        return handover_settle.or_discard(
            attach,
            lambda: _answer(
                lambda: deliver(
                    db,
                    _append(broker),
                    str(request.get("owed_id") or ""),
                    str(request.get("form") or ""),
                    request.get("files"),
                    request.get("answer"),
                    request.get("chronology"),
                    request.get("message"),
                    broker.msgraph,
                    request.get("answered_by"),
                    attach,
                    request.get("left"),
                )
            ),
        )
    if action == "handed_end":
        code = str(request.get("code") or "")
        if code not in handover.COULD_NOT or code == "deadline":
            return {"ok": False, "error": "not_a_could_not_code"}
        return _answer(
            lambda: {
                "ok": True,
                "ended": handover.end_could_not(db, _append(broker), _owed_id(request.get("owed_id")), code),
            }
        )
    if action == "handed_stage":
        return _answer(lambda: handover_settle.stage(db, str(request.get("owed_id") or ""), request.get("tasks")))
    if action == "handed_answered":
        owed, reclaim = str(request.get("owed_id") or ""), request.get("reclaim") is True
        return _answer(lambda: answered(db, owed, reclaim, broker.msgraph))
    if action == "handed_stop_open":
        opened = open_stop(
            db,
            _append(broker),
            job_id=str(request.get("job_id") or ""),
            kind=str(request.get("kind") or ""),
            stop_code=str(request.get("stop_code") or ""),
            request_ref=str(request.get("request_ref") or ""),
            matter_number=str(request.get("matter_number") or ""),
        )
        return {"ok": True, "opened": opened}
    raise ValueError(f"unknown hand-over verb {action}")


__all__ = [
    "VERBS",
    "HandedLedger",
    "Refused",
    "deliver",
    "open_stop",
    "read_open",
    "read_row",
    "verb",
]
