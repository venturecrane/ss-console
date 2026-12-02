"""A change email that met a draft still running waits for it (2026-12-02).

Two emails were lost on 2026-12-01 the same way: the attorney's second change
reached the lane while the first was still being made. One met the running
job's closed door (``compose_started``: the job had already read its request),
the other met the ledger's rule that one revision of the same filed documents
runs at a time (``revision_underway``). Both went to SMD with nothing queued.

Now each is kept here, a WAITING change, beside the job it waits for. When that
job ends delivered the broker submits the email as a revision of that job
(``drafting_verbs._submit_waiting``: every check a submit makes, with the job
to revise named by the broker), so it revises the documents that job filed. The oldest waits
first; the rest then wait for it, so his changes run in the order he sent them.

When the job it waits for ends failed or held, the change cannot run on top of
documents nobody filed: it is recorded as work SMD owes beside that job
(``smd_owed.owe_addition``) and keeps waiting, so a resumed job that delivers
still runs it, and that run closes the owed item (``smd_owed.close_for_job``).

Nothing here is said to the firm and nothing here is a model's call.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from typing import Any, Callable

from .audit_ledger import _iso_utc, _ulid

logger = logging.getLogger(__name__)

CREATE_SQL = (
    "CREATE TABLE IF NOT EXISTS drafting_waiting ("
    "id TEXT PRIMARY KEY, created_at TEXT NOT NULL, after_job_id TEXT NOT NULL, "
    "request_ref TEXT NOT NULL, document_class TEXT NOT NULL, envelope_json TEXT NOT NULL, "
    "owed INTEGER NOT NULL DEFAULT 0, UNIQUE (request_ref, document_class))"
)
#: The states a job ends in, as far as a waiting change is concerned.
ENDED = frozenset({"delivered", "failed", "held"})


def ensure(conn: sqlite3.Connection) -> None:
    conn.execute(CREATE_SQL)


def add(db: Any, envelope: dict[str, Any], after_job_id: str) -> str:
    """Keep ``envelope`` (validated, as the requester sent it) waiting for
    ``after_job_id``. The same email for the same class is one waiting change:
    asked again, it is pointed at the job named now. Returns its id."""
    conn = db._connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        ensure(conn)
        conn.execute(
            "INSERT INTO drafting_waiting (id, created_at, after_job_id, request_ref, document_class, envelope_json) "
            "VALUES (?,?,?,?,?,?) ON CONFLICT (request_ref, document_class) DO UPDATE SET "
            "after_job_id=excluded.after_job_id, envelope_json=excluded.envelope_json",
            (
                _ulid(),
                _iso_utc(),
                after_job_id,
                envelope["request_ref"],
                envelope["document_class"],
                json.dumps(envelope, sort_keys=True),
            ),
        )
        row = conn.execute(
            "SELECT id FROM drafting_waiting WHERE request_ref=? AND document_class=?",
            (envelope["request_ref"], envelope["document_class"]),
        ).fetchone()
        conn.commit()
        return str(row["id"])
    finally:
        conn.close()


def waiting_on(db: Any, job_id: str) -> list[dict[str, Any]]:
    """The changes waiting for ``job_id``, oldest first."""
    conn = db._connect()
    try:
        ensure(conn)
        rows = conn.execute(
            "SELECT * FROM drafting_waiting WHERE after_job_id=? ORDER BY created_at, id", (job_id,)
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


def _repoint(db: Any, rows: list[dict[str, Any]], job_id: str) -> None:
    for r in rows:
        _set(db, "UPDATE drafting_waiting SET after_job_id=? WHERE id=?", (job_id, r["id"]))


def release(
    db: Any,
    ended: dict[str, Any],
    submit: Callable[[dict[str, Any], str], dict[str, Any]],
    owe: Callable[[dict[str, Any], str, str], bool],
    owe_refused: Callable[[dict[str, Any], str], bool],
) -> list[str]:
    """What happens to the changes waiting for ``ended`` (its row, after the
    transition). Returns one word per change: ``started``, ``waiting``,
    ``owed`` or ``kept``. Never raises: a change that cannot be submitted is
    owed to SMD, never dropped. ``owe(job_row, request_ref, state)`` owes a
    change beside a job that did not deliver; ``owe_refused(envelope, code)``
    one the submit refused without owing it itself (an addition owed beside a
    DELIVERED job reads as answered, ``smd_owed._without_delivered_additions``)."""
    state = str(ended.get("state") or "")
    rows = waiting_on(db, str(ended["id"])) if state in ENDED else []
    if state != "delivered":
        for r in rows:
            if not r["owed"] and owe(ended, r["request_ref"], state):
                _set(db, "UPDATE drafting_waiting SET owed=1 WHERE id=?", (r["id"],))
        return ["kept"] * len(rows)
    out: list[str] = []
    for i, r in enumerate(rows):
        env = json.loads(r["envelope_json"])
        try:
            got = submit(env, str(ended["id"]))
        except Exception:  # a broken submit owes the change; it never drops it
            logger.exception("drafting_waiting: change %s could not be submitted", r["id"])
            got = {"accepted": False}
        if got.get("accepted") and got.get("waiting_for"):
            after, word = str(got["waiting_for"]), "waiting"  # another revision runs: ``add`` re-pointed it
        elif got.get("accepted"):
            after, word = str(got.get("job_id") or ""), "started"
            _drop(db, r["id"])
        elif got.get("underway") and got.get("job_id"):
            after, word = str(got["job_id"]), "waiting"  # a fresh draft of the class runs on the matter
            add(db, env, after)
        else:
            if not got.get("smd_told"):
                owe_refused(env, str(got.get("code") or "not_submitted"))
            _drop(db, r["id"])
            out.append("owed")
            continue
        _repoint(db, rows[i + 1 :], after)  # his later changes wait for this one
        return [*out, word, *["waiting"] * (len(rows) - i - 1)]
    return out


__all__ = ["CREATE_SQL", "ENDED", "add", "ensure", "release", "waiting_on"]
