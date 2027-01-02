"""A change email that met a draft still running waits for it (2026-12-02).

Two emails were lost on 2026-12-01 the same way: the attorney's second change
reached the kind of work while the first was still being made. One met the running
task's closed door (``compose_started``: the task had already read its request),
the other met the ledger's rule that one revision of the same filed documents
runs at a time (``revision_underway``). Both went to SMD with nothing queued.

Now each is kept here, a WAITING change, beside the task it waits for. When that
task ends delivered the broker submits the email as a revision of that task
(``run_after``, through ``drafting_verbs._submit``: every check a submit makes, with the task
to revise named by the broker), so it revises the documents that task filed. The oldest waits
first; the rest then wait for it, so his changes run in the order he sent them.

When the task it waits for ends failed or held, the change cannot run on top of
documents nobody filed: it is recorded as work SMD owes beside that task
(``smd_owed.owe_addition``) and keeps waiting. A task the kind resumes
(``resumed``) runs it again when it delivers; a task SMD delivers by hand made
it by hand (the owed item's own instruction), so it is dropped, never made twice.

NEVER INVISIBLE (review 2026-12-02). A change kept for a task that had already
ended is released at once (``keep``). One nothing will run (its task ended and it
is not owed, or it has waited longer than ``STALE``) is listed with SMD's open
owed items (``stranded``, read by ``smd_owed.open_items``), so the hourly check
names it. A change the release's submit refuses is owed by name.

Nothing here is said to the firm and nothing here is a model's call.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from records_contract import both_names

from . import smd_owed
from core.recorder.ids import iso_utc as _iso_utc, ulid as _ulid

logger = logging.getLogger(__name__)

CREATE_SQL = (
    "CREATE TABLE IF NOT EXISTS drafting_waiting ("
    "id TEXT PRIMARY KEY, created_at TEXT NOT NULL, after_task_id TEXT NOT NULL, "
    "request_ref TEXT NOT NULL, document_class TEXT NOT NULL, envelope_json TEXT NOT NULL, "
    "owed INTEGER NOT NULL DEFAULT 0, UNIQUE (request_ref, document_class))"
)
#: The states a task ends in, as far as a waiting change is concerned.
ENDED = frozenset({"delivered", "failed", "held"})
#: A change waiting longer than this is listed for SMD even while its task runs.
STALE = timedelta(hours=12)
#: The owed-item kind a stranded waiting change is listed under (``stranded``).
KIND = "drafting_waiting"
#: The submit's code for the same email already queued (``drafting_verbs.REFUSAL_DUPLICATE_CODE``):
#: the change is that task's, so the waiting row is done.
ALREADY_QUEUED = "already_queued"


def ensure(conn: sqlite3.Connection) -> None:
    conn.execute(CREATE_SQL)


def add(db: Any, envelope: dict[str, Any], after_task_id: str) -> tuple[str, str]:
    """Keep ``envelope`` (validated, as the requester sent it) waiting for
    ``after_job_id``. The same email for the same class is one waiting change:
    asked again, it is pointed at the task named now. Returns its id, and the
    state ``after_job_id`` had already ended in, read in the same transaction
    ("" while it runs): its release ran before this row existed, so the caller
    releases it (``keep``)."""
    conn = db._connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        ensure(conn)
        conn.execute(
            "INSERT INTO drafting_waiting (id, created_at, after_task_id, request_ref, document_class, envelope_json) "
            "VALUES (?,?,?,?,?,?) ON CONFLICT (request_ref, document_class) DO UPDATE SET "
            "after_task_id=excluded.after_task_id, envelope_json=excluded.envelope_json",
            (
                _ulid(),
                _iso_utc(),
                after_task_id,
                envelope["request_ref"],
                envelope["document_class"],
                json.dumps(both_names.stored(envelope), sort_keys=True),
            ),
        )
        row = conn.execute(
            "SELECT id FROM drafting_waiting WHERE request_ref=? AND document_class=?",
            (envelope["request_ref"], envelope["document_class"]),
        ).fetchone()
        task = conn.execute("SELECT state FROM drafting_tasks WHERE id=?", (after_task_id,)).fetchone()
        conn.commit()
        return str(row["id"]), (str(task["state"]) if task and task["state"] in ENDED else "")
    finally:
        conn.close()


def waiting_on(db: Any, task_id: str) -> list[dict[str, Any]]:
    """The changes waiting for ``job_id``, oldest first."""
    conn = db._connect()
    try:
        ensure(conn)
        rows = conn.execute(
            "SELECT * FROM drafting_waiting WHERE after_task_id=? ORDER BY created_at, id", (task_id,)
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def _set(db: Any, sql: str, args: tuple[Any, ...]) -> None:
    conn = db._connect()
    try:
        with conn:
            conn.execute(sql, args)
    finally:
        conn.close()


def _drop(db: Any, wid: str) -> None:
    _set(db, "DELETE FROM drafting_waiting WHERE id=?", (wid,))


def _repoint(db: Any, rows: list[dict[str, Any]], task_id: str) -> None:
    for r in rows:
        _set(db, "UPDATE drafting_waiting SET after_task_id=? WHERE id=?", (task_id, r["id"]))


def resumed(db: Any, task_id: str) -> None:
    """The kind resumes ``job_id``: the changes owed beside it run again when
    it delivers (``release``), owed again if it does not."""
    conn = db._connect()
    try:
        ensure(conn)
        with conn:
            conn.execute("UPDATE drafting_waiting SET owed=0 WHERE after_task_id=?", (task_id,))
    finally:
        conn.close()


def release(
    db: Any,
    ended: dict[str, Any],
    submit: Callable[[dict[str, Any], str], dict[str, Any]],
    owe: Callable[[dict[str, Any], str, str], bool],
    owe_refused: Callable[[dict[str, Any], str, str], bool],
) -> list[str]:
    """What happens to the changes waiting for ``ended`` (its row, after the
    transition). Returns one word per change: ``started``, ``waiting``,
    ``owed``, ``kept``, ``covered`` (the email already queued its own task) or
    ``by_hand`` (owed, and the task SMD delivered by hand made it). A change
    that cannot be submitted is owed to SMD, never dropped. ``owe(task_row,
    request_ref, state)`` owes a change beside a task that did not deliver;
    ``owe_refused(envelope, code, job_id)`` one the submit refused without
    owing it itself (an addition owed beside a DELIVERED task reads as
    answered, ``smd_owed._without_delivered_additions``)."""
    state = str(ended.get("state") or "")
    rows = waiting_on(db, str(ended["id"])) if state in ENDED else []
    if state != "delivered":
        for r in rows:
            if not r["owed"] and owe(ended, r["request_ref"], state):
                _set(db, "UPDATE drafting_waiting SET owed=1 WHERE id=?", (r["id"],))
        return ["kept"] * len(rows)
    out: list[str] = []
    for i, r in enumerate(rows):
        if r["owed"]:  # owed, and not resumed since (``resumed``): SMD delivered the task by hand, with it
            _drop(db, r["id"])
            out.append("by_hand")
            continue
        env = both_names.fields(json.loads(r["envelope_json"]))
        try:
            got = submit(env, str(ended["id"]))
        except Exception:  # a broken submit owes the change; it never drops it
            logger.exception("drafting_waiting: change %s could not be submitted", r["id"])
            got = {"accepted": False}
        if got.get("accepted") and got.get("waiting_for"):
            after, word = str(got["waiting_for"]), "waiting"  # another revision runs: ``add`` re-pointed it
        elif got.get("accepted"):
            after, word = str(got.get("task_id") or ""), "started"
            _drop(db, r["id"])
        elif got.get("underway") and got.get("task_id"):
            after, word = str(got["task_id"]), "waiting"  # a fresh draft of the class runs on the matter
            add(db, env, after)  # one that ends before this row exists is listed by ``stranded``
        elif got.get("code") == ALREADY_QUEUED:
            _drop(db, r["id"])  # the same email queued its own task, which makes the change
            out.append("covered")
            continue
        else:
            if not got.get("smd_told"):
                owe_refused(env, str(got.get("code") or "not_submitted"), str(ended["id"]))
            _drop(db, r["id"])
            out.append("owed")
            continue
        _repoint(db, rows[i + 1 :], after)  # his later changes wait for this one
        return [*out, word, *["waiting"] * (len(rows) - i - 1)]
    return out


def accepted(wid: str, envelope: dict[str, Any], after: str | None) -> dict[str, Any]:
    """The broker's answer for a change kept waiting for task ``after``:
    accepted, as a revision. Its audit row is the task's own, written when it
    runs (``run_after``)."""
    return {
        "ok": True,
        "accepted": True,
        "state": "waiting",
        "task_id": wid,
        "waiting_for": after,
        "mode": "revise",
        "document_class": envelope["document_class"],
        "matter_number": envelope["matter"]["number"],
    }


def run_after(verbs: Any, row: dict[str, Any]) -> None:
    """Task ``row`` ended: the changes waiting for it run now, or are owed to SMD.
    Each is submitted as a revision of the task it waited for, named by the
    broker itself (root's ``revise_of``), never read off the thread again, so
    words meant for that draft never start a new one. Never raises: the task's
    state is already recorded; a change a raise left is listed (``stranded``)
    and a retried record releases it again."""

    def submit(envelope: dict[str, Any], prior: str) -> dict[str, Any]:
        # ``waited``: the attorney's own request, run now; never recorded as SMD's redo.
        return verbs._submit({"envelope": {**envelope, "revise_of": prior}}, peer_uid=0, waited=True)

    def owe_refused(envelope: dict[str, Any], code: str, task_id: str) -> bool:
        note = f"a change waiting for task {task_id} was refused when it ran; the firm was told it would be made"
        return smd_owed.owe_drafting(verbs._db._db_path, verbs._audit_append, envelope, code, note=note)

    try:
        got = release(verbs._db, row, submit, verbs._owe_addition, owe_refused)
    except Exception:  # the record stands; ``stranded`` lists what was left
        logger.exception("drafting_waiting: the changes waiting for task %s were not all released", row.get("id"))
        return
    if got:
        logger.info("drafting: task %s ended %s; its waiting changes: %s", row["id"], row["state"], got)


def keep(verbs: Any, envelope: dict[str, Any], after_task_id: str) -> str:
    """``add``, and the release at once when that task had already ended."""
    wid, ended = add(verbs._db, envelope, after_task_id)
    if ended:
        run_after(verbs, verbs._db.read(after_task_id) or {"id": after_task_id, "state": ended})
    return wid


_STRANDED_SQL = (
    "SELECT w.id, w.created_at, w.request_ref, w.document_class, w.envelope_json, w.after_task_id, j.state "
    "FROM drafting_waiting w LEFT JOIN drafting_tasks j ON j.id = w.after_task_id WHERE w.owed = 0 "
    "AND (j.state IS NULL OR j.state IN ('delivered', 'failed', 'held') OR w.created_at < ?) "
    "ORDER BY w.created_at"
)


def stranded(conn: sqlite3.Connection, now: datetime | None = None) -> list[dict[str, Any]]:
    """Waiting changes nothing will run, as open owed items (``KIND``): not
    owed, and their task ended, is gone, or they have waited past ``STALE``."""
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if not {"drafting_waiting", "drafting_tasks"} <= tables:
        return []
    cutoff = ((now or datetime.now(timezone.utc)) - STALE).strftime("%Y-%m-%dT%H:%M:%S")
    out = []
    for r in conn.execute(_STRANDED_SQL, (cutoff,)).fetchall():
        matter = json.loads(r["envelope_json"]).get("matter") or {}
        out.append(
            {
                "id": f"waiting-{r['id']}",
                "created_at": r["created_at"],
                "kind": KIND,
                "request_ref": r["request_ref"],
                "document_class": r["document_class"],
                "matter_number": str(matter.get("number") or ""),
                "refusal_code": None,
                "detail": f"a change waiting for task {r['after_task_id']} ({r['state'] or 'no such task'}) "
                "that nothing will run",
            }
        )
    return out


def queued_facts(db: Any, task_id: str) -> dict[str, str]:
    """The task an email already queued, as the overlay words its reply from:
    its matter, where it stands, and whether it revises a filed draft (review
    2026-11-19: the sentence must be true for that task). Never its id."""
    queued = db.read(task_id) or {}
    conn = db._connect()
    try:
        row = conn.execute("SELECT revise_of FROM drafting_tasks WHERE id = ?", (task_id,)).fetchone()
    finally:
        conn.close()
    return {
        "queued_matter_number": str(queued.get("matter_number") or ""),
        "queued_state": str(queued.get("state") or ""),
        "queued_mode": "revise" if row and row[0] else "draft",
    }


__all__ = [
    "ALREADY_QUEUED",
    "CREATE_SQL",
    "ENDED",
    "KIND",
    "STALE",
    "accepted",
    "add",
    "ensure",
    "keep",
    "queued_facts",
    "release",
    "resumed",
    "run_after",
    "stranded",
    "waiting_on",
]
