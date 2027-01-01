"""The documents filed with an SMD reply note (``note_verbs``): what the root
command passes as ``filed``, and which of them a delivery vouches for.

A sha vouches only when it is on a delivery made for a request in the answered
email's thread (2026-12-02, review r39): a document filed on another matter, or
for another request, is no evidence for this note's numbers. A delivery is a
seat task's ``DELIVERY_PROVEN`` row, or a handed request's own record
(``handed_deliveries``). There a sha vouches only while it is the newest
recorded for its file over every handed request's delivery: a version a later
delivery, or SMD's correction (``handed_correct``), replaced vouches no more.
The task's request email is placed in a thread by asking the seat's own
mailbox which conversation it is in (``thread_of``: its Graph id, or its RFC
id, to its ``conversationId``). Until 2026-12-04 it read the agent's request
index (``seat_layout.REQUESTS_DB``), which the broker's uid cannot open on a seat
(hermes 0700/0640): every hand-filed note with ``filed`` was refused as "not
recorded as filed" on A&P that evening although its proof row existed. The
mailbox is the authority the broker already reads for the answered email, and
an agent-written store is no basis for the broker's check anyway. A task whose
request the mailbox does not hold vouches for nothing; a mailbox that cannot
be read raises ``ThreadUnreadable``, a refusal of its own, never "not filed".
"""

from __future__ import annotations

import json
import re
import sqlite3
from typing import Any, Callable

from records_contract import both_names

from . import handed_correct, work_kinds

#: The documents a reply note may cite as filed with it, and their text in all.
MAX_FILED = 20
MAX_FILED_CHARS = 2_000_000
_SHA256 = re.compile(r"^[0-9a-f]{64}$")

#: Each kind's task's request email: every kind's tasks are ``<kind>_jobs`` in
#: the audit db, keyed ``id`` (the records kind's ``job_id``). The kinds of work are
#: ``work_kinds.WORK_KINDS``, their one home (``work-kinds.yaml``).
_TASKS_TABLE = {work_kind: f"{work_kind}_tasks" for work_kind in work_kinds.WORK_KINDS}
_IDENT = re.compile(r"^[a-z_]+$")
#: The tasks table's key column, read from its own schema (``WorkKindLedger.ID``).
_KEY_SQL = "SELECT name FROM pragma_table_info(?) WHERE pk=1"
#: One unreadable row must not refuse every note: a row whose metadata is not
#: JSON, or a files entry that is not an object, carries no sha.
_PROVEN_SQL = (
    f"SELECT {both_names.sql('work_kind', 'a.metadata')}, {both_names.sql('task_id', 'a.metadata')}, "  # noqa: S608 - the names are the contract's own
    "CASE WHEN f.type='object' THEN json_extract(f.value,'$.sha256') END "
    "FROM audit_log a, json_each(CASE WHEN json_valid(a.metadata) THEN a.metadata ELSE '{}' END,'$.files') f "
    "WHERE a.action_type='DELIVERY_PROVEN'"
)
#: Every handed request's delivery, with its request's email.
_HANDED_SQL = (
    "SELECT d.files_json, d.delivered_at, o.request_ref "
    "FROM handed_deliveries d LEFT JOIN smd_owed o ON o.id = d.owed_id"
)


class FiledRefused(ValueError):
    """``filed`` is malformed; nothing was recorded."""


class ThreadUnreadable(RuntimeError):
    """The mailbox could not say which conversation a task's request email is
    in: "could not tell" is refused as itself, never as "not filed"."""

    def reason(self) -> str:
        return (
            "the mailbox could not say which conversation the filing task's request email is in "
            f"({self}); nothing was recorded. Run it again; if it repeats, the mailbox read is failing"
        )


def filed_of(raw: Any) -> list[dict[str, str]]:
    """``filed``: each document filed with a reply note, ``{sha256, text}``,
    one per sha, ordered by sha. Raises ``FiledRefused``."""
    if raw is None:
        return []
    if not isinstance(raw, list) or len(raw) > MAX_FILED:
        raise FiledRefused(f"filed must list at most {MAX_FILED} documents, each its sha256 and text")
    out: dict[str, str] = {}
    for f in raw:
        sha = str(f.get("sha256") or "").strip().lower() if isinstance(f, dict) else ""
        text = f.get("text") if isinstance(f, dict) else None
        if not _SHA256.match(sha) or not isinstance(text, str):
            raise FiledRefused("each filed document is its sha256 (64 hex) and its text")
        out[sha] = text
    if sum(len(t) for t in out.values()) > MAX_FILED_CHARS:
        raise FiledRefused(f"the filed documents' text is over {MAX_FILED_CHARS} characters in all")
    return [{"sha256": k, "text": out[k]} for k in sorted(out)]


def mailbox_thread(ops: Any) -> Callable[[str], str]:
    """A task's request email's conversation id, read from this seat's mailbox
    by its RFC id (``<...>``) or its Graph id; "" when the mailbox does not
    hold it as a received message. Raises ``ThreadUnreadable`` when it cannot look."""
    from . import msgraph_lookup
    from .msgraph_ops import MsGraphRefused, MsGraphTransportError

    def thread_of(ref: str) -> str:
        try:
            if ref.strip().startswith("<"):
                found = msgraph_lookup.find_received(ops, ref)
            else:
                found = msgraph_lookup.received_by_graph_id(ops, ref)
        except (MsGraphTransportError, MsGraphRefused) as exc:
            raise ThreadUnreadable(str(exc)[:200]) from None
        return str((found or {}).get("conversation_id") or "")

    return thread_of


def _proofs(audit_db: str, shas: set[str]) -> dict[str, set[tuple[str, str]]]:
    """Each wanted sha's (kind of work, task id) pairs from the delivery proofs."""
    out: dict[str, set[tuple[str, str]]] = {}
    conn = sqlite3.connect(f"file:{audit_db}?mode=ro", uri=True, timeout=5.0)
    try:
        for work_kind, task_id, sha in conn.execute(_PROVEN_SQL):
            key = str(sha or "").lower()
            if key in shas and work_kind and task_id:
                out.setdefault(key, set()).add((str(work_kind), str(task_id)))
    finally:
        conn.close()
    return out


def _select_ref(table: str, key: str) -> str:
    """The task row's request_ref read. S608: the table is a declared kind's and
    the key its own schema's, both checked plain identifiers; the id is bound."""
    return f"SELECT request_ref FROM {table} WHERE {key}=?"  # noqa: S608 - identifiers checked by the caller


def _request_ref(conn: sqlite3.Connection, work_kind: str, task_id: str) -> str:
    table = _TASKS_TABLE.get(work_kind)
    if table is None:
        return ""
    try:
        keys = [str(r[0]) for r in conn.execute(_KEY_SQL, (table,)).fetchall()]
        if len(keys) != 1 or not _IDENT.match(keys[0]) or not _IDENT.match(table):
            return ""  # no such table on this seat, or not one plain key
        row = conn.execute(_select_ref(table, keys[0]), (task_id,)).fetchone()
    except sqlite3.OperationalError:
        return ""  # a kind of work not created on this seat has no tasks
    return str(row[0]) if row and row[0] else ""


def _in_thread(
    audit_db: str, tasks: set[tuple[str, str]], thread: str, thread_of: Callable[[str], str]
) -> set[tuple[str, str]]:
    """The tasks whose request email is in ``thread``. ``thread_of`` raises
    ``ThreadUnreadable`` when the mailbox cannot be read."""
    audit = sqlite3.connect(f"file:{audit_db}?mode=ro", uri=True, timeout=5.0)
    try:
        refs = {task: _request_ref(audit, *task) for task in tasks}
    finally:
        audit.close()
    return {task for task, ref in refs.items() if ref and thread_of(ref) == thread}


def _handed_refs(audit_db: str, shas: set[str]) -> dict[str, set[str]]:
    """Each wanted sha's request emails from the handed requests' deliveries, where it
    is the newest recorded for its file; {} on a seat that has made none (no such
    table). Two versions recorded at one time are both the newest."""
    conn = sqlite3.connect(f"file:{audit_db}?mode=ro", uri=True, timeout=5.0)
    try:
        if conn.execute("SELECT 1 FROM sqlite_master WHERE name='handed_deliveries'").fetchone() is None:
            return {}
        rows = conn.execute(_HANDED_SQL).fetchall()
    finally:
        conn.close()
    held: list[tuple[str, str, str]] = []
    newest: dict[str, tuple[str, set[str]]] = {}
    for files, delivered_at, ref in rows:
        for f in _entries(files):
            file_id, sha, at = (
                str(f.get("file_id")),
                str(f.get("sha256")),
                handed_correct.recorded_at(f, delivered_at),
            )
            held.append((file_id, sha, str(ref or "")))
            last, versions = newest.get(file_id, ("", set()))
            if at >= last:
                newest[file_id] = (at, versions | {sha} if at == last else {sha})
    out: dict[str, set[str]] = {}
    for file_id, sha, ref in held:
        if sha in shas and ref and sha in newest[file_id][1]:
            out.setdefault(sha, set()).add(ref)
    return out


def _entries(files_json: str) -> list[dict[str, Any]]:
    """A delivery's files; an unreadable record, or an entry that is not an object, is none."""
    try:
        files = json.loads(files_json)
    except ValueError:
        return []
    return [f for f in files if isinstance(f, dict)] if isinstance(files, list) else []


def unproven(audit_db: str | None, shas: list[str], thread: str, thread_of: Callable[[str], str]) -> list[str]:
    """The shas no delivery for a request in ``thread`` (the answered email's
    conversation id) carries, a seat task's or a handed request's. Every sha
    when ``thread`` is unknown or the audit db cannot be read (fail closed);
    ``ThreadUnreadable`` propagates."""
    if not shas:
        return []
    if not audit_db or not thread:
        return list(shas)
    try:
        proofs = _proofs(audit_db, set(shas))
        tasks = {task for pairs in proofs.values() for task in pairs}
        here = _in_thread(audit_db, tasks, thread, thread_of) if tasks else set()
        left = [s for s in shas if not (proofs.get(s, set()) & here)]
        handed = _handed_refs(audit_db, set(left)) if left else {}
        placed = {ref for ref in set().union(*handed.values()) if thread_of(ref) == thread}
    except sqlite3.Error:
        return list(shas)
    return [s for s in left if not (handed.get(s, set()) & placed)]


__all__ = ["MAX_FILED", "MAX_FILED_CHARS", "FiledRefused", "ThreadUnreadable", "filed_of", "mailbox_thread", "unproven"]
