"""The kind of task a ``task_done`` request card names (``task.kind``).

A kind is the task's WORK_KIND-PROOF KEY, the name the kind proof gate already gives
each kind of task (``operator/runners/tasks/tasks/work_kind_proof.py`` ``work_kind_key``):
the kind's skill, plus the class for the kinds of work whose classes are different
tasks. SMD reads it to count how each kind of task ended, so a kind that is not
the key the gate really uses would count one task under another's name. Hence
the rule: a kind is named only when the ledger row says exactly which key the
task ran under, and is None otherwise, never the bare skill of a kind of work whose
key carries a class.

What each kind's ledger row says, mirrored from ``work_kind_key``:

* drafting: ``document_class``, with ``revise_`` before it when the task
  revises a delivered document (``revise_of`` set; work_kind_proof.py:102-106, the
  ledger writes ``revise_of`` only on a revision, drafting_ledger.py:548-562).
  An amended discovery response (work_kind_proof.py:96-100) is marked only on the
  runner's envelope, not on the row, so it reads as ``discovery_response``.
* litigation: ``report``. ``deadlines``, ``reassign`` and ``discovery12`` are
  their own keys (work_kind_proof.py:108-122); a ``status`` list is the skill alone
  (work_kind_proof.py:134, the fall-through), which is the key that list is proven
  under. A NULL report (a row older than the column) names no kind.
* every other kind of work: no class column, so no kind. Their keys depend on the
  envelope (a chronology update, work_kind_proof.py:129-133), not on the row.

A ledger older than a column the statement names fails as "no such column"
when the statement is prepared; the kind of work then reads through today's
statements and its tasks carry no kind.
"""

from __future__ import annotations

import re
import sqlite3

from shared import work_kind_proofs, work_kinds

#: A card key written before 2026-12-30, kept in the store: its kind by the name the cards have now.
_OLDER_KEY = re.compile(r"^([0-9a-f]{64}:)(job_done|lane_unproven)(?=:|$)")
_KIND_NOW = {"job_done": "task_done", "lane_unproven": "task_for_workspace"}


def key_now(key: str) -> str:
    """A stored card key as it is written now, so a card sent under its old name is never sent again."""
    return _OLDER_KEY.sub(lambda m: m[1] + _KIND_NOW[m[2]], key)


#: A drafting class: work_kind_proof.py ``_CLASS_RE``.
_CLASS_RE = re.compile(r"^[a-z_]{1,40}$")
#: The litigation reports that are their own key (work_kind_proof.py:108-122).
_LITIGATION_KEYED = frozenset({"deadlines", "reassign", "discovery12"})
#: The litigation report whose key is the skill alone (work_kind_proof.py:134).
_LITIGATION_PLAIN = "status"

#: The per-kind task reads with the class column, placed before the id so the
#: id stays the last column (``heartbeat._request_by_task`` reads ``row[-1]``).
#: A kind of work absent here has no class column and reads through today's statements.
KIND_SQL = {
    "drafting": (
        "SELECT request_ref, state, reason, matter_number, updated_at, attempt,"
        " CASE WHEN revise_of IS NOT NULL THEN 'revise_' || document_class ELSE document_class END"
        " AS task_class, id FROM drafting_tasks"
        " WHERE substr(updated_at,1,19) >= ? ORDER BY updated_at"
    ),
    "litigation": (
        "SELECT request_ref, state, reason, NULL AS matter_number, updated_at, attempt,"
        " report AS task_class, id"
        " FROM litigation_tasks WHERE substr(updated_at,1,19) >= ? ORDER BY updated_at"
    ),
}


def work_kind_rows(
    conn: sqlite3.Connection, work_kind: str, horizon: str, fallbacks: tuple[str, ...]
) -> list:
    """One kind's task rows as ``(ref, state, reason, matter, updated_at,
    attempt, task_class, id)``. Tries the class read, then each of today's
    statements in ``fallbacks`` (which carry no class) on "no such column".
    Any other error, "no such table" included, is the caller's."""
    statements = ((KIND_SQL[work_kind], True),) if work_kind in KIND_SQL else ()
    statements += tuple((sql, False) for sql in fallbacks)
    for index, (sql, has_class) in enumerate(statements):
        try:
            rows = conn.execute(sql, (horizon,)).fetchall()
        except sqlite3.OperationalError as exc:
            if "no such column" not in str(exc) or index == len(statements) - 1:
                raise
            continue
        return rows if has_class else [(*row[:-1], None, row[-1]) for row in rows]
    return []


def kind_of(work_kind: str, task_class: object) -> str | None:
    """The task's kind proof key, or None when its row does not say which."""
    skill = work_kinds.KIND_SKILL.get(work_kind)
    if skill is None or work_kind not in KIND_SQL or not isinstance(task_class, str):
        return None
    if work_kind == "litigation":
        if task_class == _LITIGATION_PLAIN:
            return skill
        if task_class not in _LITIGATION_KEYED:
            return None
    elif not _CLASS_RE.match(task_class):
        return None
    key = f"{skill}.{task_class}"
    return key if work_kind_proofs.KEY_RE.match(key) else None


__all__ = ["KIND_SQL", "kind_of", "work_kind_rows"]
