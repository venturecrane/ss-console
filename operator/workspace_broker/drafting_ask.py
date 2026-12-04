"""Two documents of the same kind from one email (2026-12-03).

One firm email can ask for two documents of the same kind on one matter: two
memos on different issues, or discovery to two parties. Until now the ledger
allowed one live draft per (email, class), so the second submit was
``already_queued`` and never started.

The model names which one a submit is: the optional ``subject`` argument (for
discovery, the party served; for a memo, its issue). CODE decides whether it
is a second document or the same one again:

* every word of the subject must be in the email (``drafting_new_ask._words``,
  its stop list kept), or the call is the model's to correct;
* the subject's words, as a set, are the job's key with the email, class and
  matter: identical arguments are always a retry (``already_queued``), and a
  submit with no subject behaves exactly as before, one job per email and
  class on a matter;
* a submit whose subject is not a live job's on that email, class and matter
  starts its own job, which takes the lowest free number (``ask_no``, the
  email's first job is 0 as every job was before). A revision names no
  subject, so it is held to one job per email, as before.

What the subject and number change, and only this:

* a draft of the class on the matter from the SAME email is not "already
  underway": the second job is accepted and waits its turn (the lane runs one
  job at a time). From another email the rule is unchanged;
* the queue file carries ``subject`` and ``ask_no`` only when set, so every
  first job's file is the one it was before; the runner tells the drafting the
  document is the one on that subject, and numbers its file names from
  ``ask_no`` (code, never the model's words).

Nothing here is said to the firm. Before a seat is rolled back to a release
without this, any second-of-kind job must be closed (failed or finished), or
the old (email, class) index fails to build.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from . import drafting_new_ask as words_of

COLUMN = "ask_no"
SUBJECT = "subject"
MAX_SUBJECT = 200
ADD_COLUMN_SQL = "ALTER TABLE drafting_jobs ADD COLUMN ask_no INTEGER NOT NULL DEFAULT 0"
ADD_SUBJECT_SQL = "ALTER TABLE drafting_jobs ADD COLUMN subject TEXT NOT NULL DEFAULT ''"
#: The (email, class) key it replaces (2026-10-13 to 2026-12-03).
DROP_CLASS_KEY_SQL = "DROP INDEX IF EXISTS uq_drafting_jobs_request_ref_class_live"
#: One live job per (request email, class, matter, subject). A failed job holds
#: nothing (the 2026-10-13 rule, kept). Built over existing rows, which the
#: narrower old key already kept unique, so it cannot fail to build.
CREATE_KEY_SQL = (
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_drafting_jobs_request_subject_live "
    "ON drafting_jobs(request_ref, document_class, matter_id, subject) WHERE state != 'failed'"
)
_LIVE_SQL = (
    "SELECT id, ask_no, subject FROM drafting_jobs WHERE request_ref=? AND document_class=? AND matter_id=? "
    "AND state != 'failed' ORDER BY created_at DESC"
)


def ensure(conn: sqlite3.Connection) -> None:
    """The columns (0 and '' for every existing row) and the key, idempotent."""
    cols = {r[1] for r in conn.execute("PRAGMA table_info(drafting_jobs)")}
    if COLUMN not in cols:
        conn.execute(ADD_COLUMN_SQL)
    if SUBJECT not in cols:
        conn.execute(ADD_SUBJECT_SQL)
    conn.execute(DROP_CLASS_KEY_SQL)
    conn.execute(CREATE_KEY_SQL)


def key(subject: str) -> str:
    """The subject as the ledger keys it: its words, sorted, once each."""
    return " ".join(sorted(words_of._words(subject)))


def subject_of(raw: Any, request_text: str) -> str:
    """The envelope's subject, whitespace collapsed ('' when absent), or
    ``ValueError`` when it names a word the email does not."""
    if raw is None:
        return ""
    if not isinstance(raw, str) or len(raw) > MAX_SUBJECT:
        raise ValueError(f"subject must be text of at most {MAX_SUBJECT} characters when present")
    shown = " ".join(raw.split())
    if not shown:
        return ""
    words = words_of._words(shown)
    if not words:
        raise ValueError("subject must name the issue or the party served, in the email's own words")
    if missing := sorted(words - words_of._words(request_text)):
        raise ValueError(f"subject must be in the email's own words; the email does not say {missing}")
    return shown


def slot(conn: sqlite3.Connection, env: dict[str, Any], klass: str, revise: Any) -> tuple[int | None, str | None]:
    """(the number this submit takes, None) when it starts a job, or (None, the
    live job it repeats) when it is that job's ask again."""
    rows = conn.execute(_LIVE_SQL, (env["request_ref"], klass, env["matter"]["id"])).fetchall()
    if not rows:
        return 0, None
    mine = "" if revise is not None else key(env.get(SUBJECT, ""))
    same = next((r[0] for r in rows if r[2] == mine), None)
    if not mine or same is not None:
        return None, same or rows[0][0]
    used = {int(r[1]) for r in rows}
    return min(set(range(len(rows) + 1)) - used), None


def queued(number: int, env: dict[str, Any]) -> dict[str, Any]:
    """The queue file's extra keys: nothing for a job with no subject."""
    return ({SUBJECT: env[SUBJECT]} if env.get(SUBJECT) else {}) | ({COLUMN: number} if number else {})


def shown(row: dict[str, Any]) -> dict[str, Any]:
    """A job row as a reply carries it: ``ask_no`` and ``subject`` only when
    set, as the queue file, so every first job's reply is the one it was."""
    return {k: v for k, v in row.items() if k not in (COLUMN, SUBJECT) or v}


__all__ = ["COLUMN", "SUBJECT", "ensure", "key", "queued", "shown", "slot", "subject_of"]
