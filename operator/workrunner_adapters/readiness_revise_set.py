"""A set revision's ``revise`` block rebuilt by the broker's own route, from the seat's record (readiness_rebuild).

A revision of a discovery response or a propounded set (``drafting_revise_units.SET_CLASSES``) revises every
document the thread's deliveries filed, by file id: the broker builds that block at submit time
(workspace_broker/drafting_route.py ``route`` -> ``_whole_set`` -> ``_route_set``, ``revise_units.collect`` and
``every_filed``, ``_exhibits_by_smd``, ``_for_workspace``) and writes it into the queue file alone, which the seat
wipes. It reads, and only reads:

* the class's drafting rows on the matter and each delivered job's filed files paired with their read-back by id
  (``delivered_on_matter``, ``proven_files``: the ``drafting_tasks`` rows and the ``DELIVERY_PROVEN`` audit rows);
* the email thread each request is in (``thread_of``: the mailbox's conversation id);
* whether the firm's workspace takes the class's revisions (``work_kind_takers.taken_by_workspace``: the seat's
  ``lane-proofs.yaml`` and its runtime record).

So the rebuild is that same code, run here: one read-only seat op (seat_kept ``revise_snapshot``) brings the
matter's drafting rows and proofs AS THEY STOOD WHEN THE REVISION WAS SUBMITTED (every row and proof written before
its submitted audit row), each request's conversation id from the seat's request index, and the two lane files.
They are laid into an in-memory ledger of the broker's own schema (never a file, never the seat's db: the one
write refuses anything else), read by the broker's own DraftingLedger reads, and ``route`` is called on it with
the job the revision revises (``revise_of``, as root, the path that names its prior) and its own words. Its block
is the envelope's; its refusal is the rebuild's (``revise_refused:<code>``), the same one the broker gives. A
request the index holds no thread for is the route's own "could not tell" (``ThreadUnknown``), never "no thread".
"""

from __future__ import annotations

import contextlib
import os
import sqlite3
from collections.abc import Iterator
from pathlib import Path
from typing import Any


class SetNotRebuilt(Exception):
    """The set's block cannot be rebuilt or the broker refuses it: its code."""


@contextlib.contextmanager
def _lane_files(folder: Path, files: dict[str, str]) -> Iterator[None]:
    """The seat's lane files laid in ``folder``, read by ``lane_takers`` for the length of the call."""
    from workspace_broker import work_kind_takers

    folder.mkdir(parents=True, exist_ok=True)
    for name in (work_kind_takers.AUTHORED_NAME, work_kind_takers.RUNTIME_NAME):
        if isinstance(files.get(name), str):
            (folder / name).write_text(files[name], encoding="utf-8")
    before = os.environ.get(work_kind_takers.DIR_ENV)
    os.environ[work_kind_takers.DIR_ENV] = str(folder)
    try:
        yield
    finally:
        if before is None:
            os.environ.pop(work_kind_takers.DIR_ENV, None)
        else:
            os.environ[work_kind_takers.DIR_ENV] = before


#: The only tables ever written here, and each one's columns that may be: names fixed in this module (the
#: broker's own schema, drafting_ledger.CREATE_SQL and its added columns, audit_ledger.CREATE_TABLE_SQL), each
#: written only where the table this module created in memory has it (PRAGMA). Values are ``?`` parameters.
_COLUMNS: dict[str, tuple[str, ...]] = {
    "drafting_tasks": (
        "id", "created_at", "updated_at", "state", "matter_id", "matter_number", "file_to_matter_id",
        "document_class", "requester", "request_ref", "envelope_digest", "cents", "reason", "folder_id",
        "delivery_json", "reply_sent_at", "attempt", "reply_key", "revise_of", "request_words",
    ),
    "audit_log": (
        "id", "ts", "action_type", "actor", "actor_role", "skill_name", "matter_ref", "input_digest",
        "output_digest", "diff_digest", "trust_ceiling", "metadata", "prev_hash", "row_hash",
    ),
}  # fmt: skip
MEMORY = ":memory:"


class _Kept:
    """The one in-memory connection, handed to the broker's own reads as theirs: their ``close`` keeps it open."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def __getattr__(self, name: str) -> Any:
        return getattr(self._conn, name)

    def close(self) -> None:
        return None


def _insert(conn: sqlite3.Connection, table: str, rows: list[dict[str, Any]]) -> None:
    """``rows`` into ``table`` of THIS module's in-memory db (asserted): never the seat's audit db or any file."""
    if conn.execute("PRAGMA database_list").fetchone()[2] != "":  # a file-backed db has a file name here
        raise RuntimeError("only this module's in-memory snapshot is ever written")
    allowed = _COLUMNS[table]  # a table not in the fixed set raises here
    have = {r[0] for r in conn.execute("SELECT name FROM pragma_table_info(?)", (table,))}
    for row in rows:
        cols = [c for c in allowed if c in have and c in row]
        if not cols:
            continue
        # nosemgrep: python.lang.security.audit.formatted-sql-query.formatted-sql-query, python.sqlalchemy.security.sqlalchemy-execute-raw-query.sqlalchemy-execute-raw-query
        sql = "INSERT INTO " + table + " (" + ", ".join(cols) + ") VALUES (" + ", ".join("?" for _ in cols) + ")"  # noqa: S608 - table and columns from the fixed _COLUMNS names only
        conn.execute(sql, [row[c] for c in cols])


def ledger_of(snap: dict[str, Any]) -> Any:
    """The snapshot's rows and proofs in an in-memory ledger of the broker's own schema, read by the broker's own
    DraftingLedger reads (``delivered_on_matter``, ``read``, ``proven_files``) through ``_Kept``."""
    from workspace_broker.audit_ledger import CREATE_TABLE_SQL
    from workspace_broker.drafting_ledger import DraftingLedger

    conn = sqlite3.connect(MEMORY)
    conn.row_factory = sqlite3.Row
    db = DraftingLedger.__new__(DraftingLedger)  # its own reads and DDL; no file is opened (``_connect`` below)
    db._db_path = MEMORY  # type: ignore[attr-defined]
    db._create(conn)
    conn.execute(CREATE_TABLE_SQL)
    _insert(conn, "drafting_tasks", list(snap.get("rows") or []))
    _insert(conn, "audit_log", list(snap.get("proofs") or []))
    conn.commit()
    kept = _Kept(conn)
    db._connect = lambda: kept  # type: ignore[method-assign]
    return db


#: What the rebuild reads as it stands now, having no history: the seat's lane files and the request index's
#: threads. Recorded on every rebuilt row (``as_of``), so a verdict that turns on them is visibly marked.
AS_OF = {"lanes_as_of": "now", "threads_as_of": "now"}


def set_block(
    seat: Any, job: str, rec: dict[str, Any], ask: str, scratch: Path, as_of: dict[str, Any] | None = None
) -> dict[str, Any]:
    """The ``revise`` block the broker's route builds for set revision ``job`` (``rec``: its ledger row, with the
    job it revises), or ``SetNotRebuilt`` with the broker's own refusal code. ``as_of`` is filled with what was
    read as of now: the lane files and threads always, and the jobs no state audit row dated (``state_as_of_now``)."""
    from workspace_broker.drafting_route import RouteRefused, route
    from workspace_broker.drafting_threads import ThreadUnknown

    snap = seat("revise_snapshot", {"job": job, "ref": str(rec.get("request_ref") or "")})
    if not snap.get("ok"):
        raise SetNotRebuilt("revise_snapshot_unread")
    if as_of is not None:
        as_of.update(AS_OF)
        if snap.get("state_as_of_now"):
            as_of["rows_state_as_of_now"] = len(snap["state_as_of_now"])
    threads: dict[str, str] = {str(k): str(v) for k, v in (snap.get("threads") or {}).items() if v}

    def thread_of(ref: str) -> str:
        if ref in threads:
            return threads[ref]
        raise ThreadUnknown("the request index holds no thread for this request")

    db = ledger_of(snap)
    envelope = {
        "matter": {"id": str(rec.get("matter_id") or ""), "number": str(rec.get("matter_number") or "")},
        "document_class": str(rec.get("document_class") or ""),
        "request_text": ask,
        "request_ref": str(rec.get("request_ref") or ""),
    }
    with _lane_files(scratch / "revise-ledger" / "lane-proofs", dict(snap.get("lane_files") or {})):
        got = route(db, lambda: thread_of, envelope, str(rec.get("revise_of") or ""), 0)
    if isinstance(got, RouteRefused):
        raise SetNotRebuilt(f"revise_refused:{got.code}")
    if not isinstance(got, dict):
        raise SetNotRebuilt("revise_routed_fresh")
    return got


__all__ = ["SetNotRebuilt", "ledger_of", "set_block"]
