"""Every site that ends, stops, restarts or hands over a chronology task leaves
a run block on its audit row (``tasks/run_record.py``), driven through the REAL
chronology kind of work and the REAL broker on the host matrix's seat
(``lifecycle_matrix.py``), and the rows grade as ``bin/work-health.py --runs``
grades them (``bin/lib/work_health_runs.py``).

THE MUTATION: with one site's block deleted, the run still grades aided,
because a RUNNING row after a HELD or FAILED row is aided whatever its blocks
say (the structural clause). A step that forgets its record is never counted
as a run that needed nobody.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from lifecycle_matrix import AUDIT_HOLD, Life, _marker, _resume, build, ended, teardown


def _rows(life: Life) -> list[dict[str, Any]]:
    conn = sqlite3.connect(life.seat.audit_db)
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute("SELECT id, ts, action_type, matter_ref, metadata FROM audit_log")]
    finally:
        conn.close()


def _blocks(life: Life, jid: str) -> list[dict[str, Any]]:
    out = []
    for r in _rows(life):
        md = json.loads(r["metadata"] or "{}")
        if r["action_type"].startswith("MEDCHRON_TASK_") and md.get("task_id") == jid and "run" in md:
            out.append(md["run"])
    return out


def _held(life: Life, reason: str = AUDIT_HOLD, stage: str = "audit") -> str:
    jid = life.submit()
    life.children.append(ended("held", stage, reason))
    life.tick()
    return jid


def _failed(life: Life) -> str:
    jid = life.submit()
    life.children.append(ended("failed", "extract", "extract: a stage failed"))
    life.tick()
    return jid


def _drive(life: Life, kind: str) -> str:
    """One intervention of ``kind`` on one task, then the kind of work settles."""
    if kind == "resume":
        jid = _failed(life)
        _resume(life, jid)
    elif kind == "redo":
        jid = _failed(life)
        _resume(life, jid, redo=["map"])
    elif kind == "release":
        jid = _held(life, "review_held: the pre-delivery review found a claim to check", "review")
        _resume(life, jid, release_review=True)
    elif kind in ("decide_audit", "decide_coverage", "decide_identity", "decide_update", "redo_doc"):
        jid = _held(life)
        _marker(life, jid, kind, [])
    elif kind == "hand_delivery":
        from lifecycle_matrix import _hand

        jid = _held(life)
        _hand(life, jid)
    elif kind == "infra_requeue":
        jid = life.submit()
        life.children.append(ended("failed", "map", "map: model API error (infrastructure)", exit_code=75))
        life.tick()
    elif kind == "stopped_by_smd":
        from tasks import smd_stop

        jid = life.submit()
        smd_stop.stop_queued(
            life.work_kind.queue, life.work_kind.task_dir(jid), by="smd@example.test", why="matrix", at=1.0
        )
        life.tick()
    elif kind == "replaces":
        jid = _failed(life)
        from lifecycle_matrix import _resubmit

        _resubmit(life, jid)
    else:  # pragma: no cover - a typo in the table below
        raise ValueError(kind)
    life.settle()
    return jid


#: Each intervention, the event its block carries, and who it names.
SITES = {
    "resume": ("resume", "smd"),
    "redo": ("redo", "smd"),
    "release": ("release", "smd"),
    "decide_audit": ("decide_audit", "smd"),
    "decide_coverage": ("decide_coverage", "smd"),
    "decide_identity": ("decide_identity", "smd"),
    "decide_update": ("decide_update", "smd"),
    "redo_doc": ("redo_doc", "smd"),
    "hand_delivery": ("hand_delivery", "smd"),
    "infra_requeue": ("infra_requeue", "code"),
    "replaces": ("replaces", "firm"),
}


def test_a_stop_by_smd_names_smd(tmp_path, monkeypatch, real_work_kind_gate):
    life, server = build(tmp_path, monkeypatch)
    try:
        with server as port:
            life.run.build(port)
            jid = _drive(life, "stopped_by_smd")
            assert {"event": "stop", "by": "smd", "code": "stopped_by_smd", "v": 1} in _blocks(life, jid)
    finally:
        teardown(life)
