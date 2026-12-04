"""Two documents of the same kind from one email (2026-12-03).

One firm email can ask for two documents of the same kind on one matter: two
memos on different issues, or discovery to two parties. Until now the ledger
allowed one live draft per (email, class), so the second submit was
``already_queued`` and never started.

The model's second submit looks exactly like a resend of its first (the same
email, class and matter), so CODE decides which it is, from the email's own
words (``asks_in``):

* a different PARTY served: the party named after a kind of document and
  "to", "directed to" or "for" (``drafting_new_ask._PARTY``, its count-not-a-
  party rule kept);
* a different named DOCUMENT or ISSUE: the class's own noun (from
  ``drafting_ledger.CLASS_LABEL``, "a memo") followed by on / regarding /
  about / re / addressing / concerning / as to and its subject.

The email asks for as many documents of the class as the larger of the two
counts, at least one; a subject that is part of another ("the release" within
"the release issue") is the same one. A submit takes the lowest free number
below that count (``slot``): the email's first job is number 0, exactly as
every job was before, and when none is free the submit is the same ask
already queued (its words are the same email's, already that job's). A
revision takes number 0 only.

What the number changes, and only this:

* the live-job key is (email, class, number, matter): a second matter in one
  email is its own job (the "one email starts one draft of each kind" refusal
  is retired), and two jobs from one email can never take one number;
* a draft of the class on the matter from the SAME email is not "already
  underway": the second job is accepted and waits its turn (the lane runs one
  job at a time). From another email the rule is unchanged;
* the queue file carries ``ask_no`` only when it is above 0, and the runner
  numbers that job's file names from it (code, never the model's words);
* an accepted job leaves open as many owed items as its email still has
  documents of the class to start (``smd_owed.close_for_job`` ``keep``).

Nothing here is said to the firm.
"""

from __future__ import annotations

import re
import sqlite3
from typing import Any

from . import drafting_new_ask as words_of

COLUMN = "ask_no"
ADD_COLUMN_SQL = "ALTER TABLE drafting_jobs ADD COLUMN ask_no INTEGER NOT NULL DEFAULT 0"
#: The (email, class) key it replaces (2026-10-13 to 2026-12-03).
DROP_CLASS_KEY_SQL = "DROP INDEX IF EXISTS uq_drafting_jobs_request_ref_class_live"
#: One live job per (request email, class, number, matter). A failed job holds
#: nothing (the 2026-10-13 rule, kept). Built over existing rows, which the
#: narrower old key already kept unique, so it cannot fail to build.
CREATE_KEY_SQL = (
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_drafting_jobs_request_ask_live "
    "ON drafting_jobs(request_ref, document_class, ask_no, matter_id) WHERE state != 'failed'"
)
_LIVE_SQL = (
    "SELECT ask_no FROM drafting_jobs WHERE request_ref=? AND document_class=? AND matter_id=? AND state != 'failed'"
)
_SUBJECT = r"\W+(?:on|regarding|about|re|addressing|concerning|as\s+to)\s+([^.;:!?\n]{1,160})"
_CLAUSE = re.compile(r"\band\b|&|,", re.I)


def ensure(conn: sqlite3.Connection) -> None:
    """The column (0 for every existing row) and the key, idempotent."""
    cols = {r[1] for r in conn.execute("PRAGMA table_info(drafting_jobs)")}
    if COLUMN not in cols:
        conn.execute(ADD_COLUMN_SQL)
    conn.execute(DROP_CLASS_KEY_SQL)
    conn.execute(CREATE_KEY_SQL)


def _distinct(found: list[frozenset[str]]) -> int:
    """Subjects that are not part of another."""
    sets = {s for s in found if s}
    return sum(1 for s in sets if not any(s < t for t in sets))


def _name(raw: str) -> frozenset[str]:
    name = words_of._PARTY_END.split(raw, maxsplit=1)[0]
    if words_of._QUANTITY.match(name):
        return frozenset()
    return frozenset(words_of._words(name))


def asks_in(text: str, label: str) -> int:
    """How many documents of the class labelled ``label`` ("a memo") the email
    asks for: the distinct parties served or subjects named, at least one."""
    noun = re.escape(label.split()[-1].rstrip("s"))
    subject = re.compile(rf"\b{noun}s?\b{_SUBJECT}", re.I)
    parties: list[frozenset[str]] = []
    subjects: list[frozenset[str]] = []
    for sentence in words_of._SENTENCE.findall(str(text)):
        # "sets to the district and sets to the bus company": one read per
        # clause, or the first name runs on over the second document.
        for clause in _CLAUSE.split(sentence):
            parties += [_name(m.group(1)) for m in words_of._PARTY.finditer(clause)]
            subjects += [_name(m.group(1)) for m in subject.finditer(clause)]
    return max(_distinct(parties), _distinct(subjects), 1)


def _used(conn: sqlite3.Connection, env: dict[str, Any], klass: str) -> set[int]:
    rows = conn.execute(_LIVE_SQL, (env["request_ref"], klass, env["matter"]["id"])).fetchall()
    return {int(r[0]) for r in rows}


def slot(conn: sqlite3.Connection, env: dict[str, Any], klass: str, label: str, revise: Any) -> int | None:
    """The number this submit takes, or None when every document of the class
    the email asks for on this matter is already live (the same ask again)."""
    total = 1 if revise is not None else asks_in(env["request_text"], label)
    free = sorted(set(range(total)) - _used(conn, env, klass))
    return free[0] if free else None


def left(conn: sqlite3.Connection, env: dict[str, Any], klass: str, label: str) -> int:
    """Documents of the class the email asks for on this matter not yet live."""
    return max(asks_in(env["request_text"], label) - len(_used(conn, env, klass)), 0)


def queued(number: int) -> dict[str, Any]:
    """The queue file's extra key: nothing for the email's first job."""
    return {COLUMN: number} if number else {}


def shown(row: dict[str, Any]) -> dict[str, Any]:
    """A job row as a reply carries it: ``ask_no`` only above 0, as the queue
    file, so every first job's reply is the one it was before."""
    return row if row.get(COLUMN) else {k: v for k, v in row.items() if k != COLUMN}


def close_owed(db: Any, env: dict[str, Any], job_id: str) -> int:
    """After a job is accepted: close the owed items it answers, leaving one
    open per document of the class its email still has to start."""
    from . import smd_owed
    from .drafting_ledger import CLASS_LABEL  # the ledger imports this module

    klass = env["document_class"]
    conn = db._connect()
    try:
        keep = left(conn, env, klass, CLASS_LABEL[klass])
    finally:
        conn.close()
    return smd_owed.close_for_job(db._db_path, env["request_ref"], klass, env["matter"]["number"], job_id, keep=keep)


__all__ = ["COLUMN", "asks_in", "close_owed", "ensure", "left", "queued", "shown", "slot"]
