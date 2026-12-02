"""The kind of job a ``job_done`` request card names (``job.kind``).

A kind is the job's LANE-PROOF KEY, the name the lane-proof gate already gives
each kind of job (``operator/runners/jobs/jobs/lane_proof.py`` ``lane_key``):
the lane's skill, plus the class for the lanes whose classes are different
jobs. SMD reads it to count how each kind of job ended, so a kind that is not
the key the gate really uses would count one job under another's name. Hence
the rule: a kind is named only when the ledger row says exactly which key the
job ran under, and is None otherwise, never the bare skill of a lane whose
key carries a class.

What each lane's ledger row says, mirrored from ``lane_key``:

* drafting: ``document_class``, with ``revise_`` before it when the job
  revises a delivered document (``revise_of`` set; lane_proof.py:102-106, the
  ledger writes ``revise_of`` only on a revision, drafting_ledger.py:548-562).
  An amended discovery response (lane_proof.py:96-100) is marked only on the
  runner's envelope, not on the row, so it reads as ``discovery_response``.
* litigation: ``report``. ``deadlines``, ``reassign`` and ``discovery12`` are
  their own keys (lane_proof.py:108-122); a ``status`` list is the skill alone
  (lane_proof.py:134, the fall-through), which is the key that list is proven
  under. A NULL report (a row older than the column) names no kind.
* casefile: ``mode`` (lane_proof.py:123-128).
* every other lane: no class column, so no kind. Their keys depend on the
  envelope (a chronology update, lane_proof.py:129-133), not on the row.

A ledger older than a column the statement names fails as "no such column"
when the statement is prepared; the lane then reads through today's
statements and its jobs carry no kind.
"""

from __future__ import annotations

import re
import sqlite3

from shared import job_lanes, lane_proofs

#: A drafting class and a case file mode: lane_proof.py ``_CLASS_RE``.
_CLASS_RE = re.compile(r"^[a-z_]{1,40}$")
#: The litigation reports that are their own key (lane_proof.py:108-122).
_LITIGATION_KEYED = frozenset({"deadlines", "reassign", "discovery12"})
#: The litigation report whose key is the skill alone (lane_proof.py:134).
_LITIGATION_PLAIN = "status"

#: The per-lane job reads with the class column, placed before the id so the
#: id stays the last column (``heartbeat._request_by_job`` reads ``row[-1]``).
#: A lane absent here has no class column and reads through today's statements.
KIND_SQL = {
    "drafting": (
        "SELECT request_ref, state, reason, matter_number, updated_at, attempt,"
        " CASE WHEN revise_of IS NOT NULL THEN 'revise_' || document_class ELSE document_class END"
        " AS job_class, id FROM drafting_jobs"
        " WHERE substr(updated_at,1,19) >= ? ORDER BY updated_at"
    ),
    "litigation": (
        "SELECT request_ref, state, reason, NULL AS matter_number, updated_at, attempt,"
        " report AS job_class, id"
        " FROM litigation_jobs WHERE substr(updated_at,1,19) >= ? ORDER BY updated_at"
    ),
    "casefile": (
        "SELECT request_ref, state, reason, NULL AS matter_number, updated_at, attempt,"
        " mode AS job_class, id"
        " FROM casefile_jobs WHERE substr(updated_at,1,19) >= ? ORDER BY updated_at"
    ),
}


def lane_rows(
    conn: sqlite3.Connection, lane: str, horizon: str, fallbacks: tuple[str, ...]
) -> list:
    """One lane's job rows as ``(ref, state, reason, matter, updated_at,
    attempt, job_class, id)``. Tries the class read, then each of today's
    statements in ``fallbacks`` (which carry no class) on "no such column".
    Any other error, "no such table" included, is the caller's."""
    statements = ((KIND_SQL[lane], True),) if lane in KIND_SQL else ()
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


def kind_of(lane: str, job_class: object) -> str | None:
    """The job's lane-proof key, or None when its row does not say which."""
    skill = job_lanes.LANE_SKILL.get(lane)
    if skill is None or lane not in KIND_SQL or not isinstance(job_class, str):
        return None
    if lane == "litigation":
        if job_class == _LITIGATION_PLAIN:
            return skill
        if job_class not in _LITIGATION_KEYED:
            return None
    elif not _CLASS_RE.match(job_class):
        return None
    key = f"{skill}.{job_class}"
    return key if lane_proofs.KEY_RE.match(key) else None


__all__ = ["KIND_SQL", "kind_of", "lane_rows"]
