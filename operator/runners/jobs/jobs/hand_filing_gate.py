"""A note SMD sends in the thread of a drafting job it filed by hand needs the
hand filing recorded as that job's delivery first (``note_by_smd`` calls this).

WHY (2026-12-02, cause 16). On 11-24 SMD filed three documents by hand for a
stopped job and told the attorney in his thread; the filing was recorded as the
job's delivery two days later. Every change he asked in between was refused as
SMD's (``drafting_route.prior_filed_by_smd``), because the job store held no
delivery to revise. With this gate every hand filing SMD announces is a
delivery the next change builds on. Unreadable stores refuse nothing.
"""

from __future__ import annotations

import sqlite3

_HAND_JOBS_SQL = (
    "SELECT id, request_ref FROM drafting_jobs WHERE state='failed' AND reason LIKE 'stopped_by_smd%' "
    "ORDER BY created_at DESC LIMIT 50"
)
_THREAD_SQL = "SELECT vendor_message_id, thread_ref FROM requests WHERE vendor_message_id=?"
#: A recorded hand filing (``DELIVERY_PROVEN``), or SMD's record that the job
#: gets none (``HAND_FILING_NONE``, ``drafting/no_hand_filing.py``): either
#: settles the job, so no thread is refused forever.
_SETTLED_SQL = (
    "SELECT 1 FROM audit_log WHERE action_type IN ('DELIVERY_PROVEN','HAND_FILING_NONE') "
    "AND json_extract(metadata,'$.lane')='drafting' AND json_extract(metadata,'$.job_id')=? LIMIT 1"
)


def _thread_of(request_db: str, graph_ids: list[str]) -> dict[str, str]:
    conn = sqlite3.connect(f"file:{request_db}?mode=ro", uri=True, timeout=5.0)
    try:
        rows = [conn.execute(_THREAD_SQL, (g,)).fetchone() for g in dict.fromkeys(graph_ids)]
    finally:
        conn.close()
    return {str(r[0]): str(r[1]) for r in rows if r is not None and r[1]}


def unrecorded(request_db: str, audit_db: str, graph_id: str) -> str | None:
    """The id of a drafting job SMD stopped (``stopped_by_smd``) whose request
    is in the same thread as ``graph_id`` and whose hand filing was never
    recorded as its delivery (no ``DELIVERY_PROVEN``) nor marked as getting
    none (no ``HAND_FILING_NONE``); None otherwise."""
    try:
        conn = sqlite3.connect(f"file:{audit_db}?mode=ro", uri=True, timeout=5.0)
        try:
            jobs = [(str(i), str(r)) for i, r in conn.execute(_HAND_JOBS_SQL).fetchall()]
            if not jobs:
                return None
            threads = _thread_of(request_db, [graph_id, *(r for _i, r in jobs)])
            mine = threads.get(graph_id)
            if not mine:
                return None
            for job_id, ref in jobs:
                if threads.get(ref) == mine and not conn.execute(_SETTLED_SQL, (job_id,)).fetchone():
                    return job_id
        finally:
            conn.close()
    except sqlite3.Error:
        return None
    return None


def refusal(job_id: str) -> str:
    """The refusal SMD reads (never the firm)."""
    return (
        f"this thread's drafting job {job_id} was stopped by SMD and its hand filing is not recorded; record it "
        f"first (python -m jobs.drafting.deliver_by_smd {job_id} <record.json>), so a change he asks next "
        "revises the filed documents; or, if it gets no hand filing, record why (python -m "
        f"jobs.drafting.deliver_by_smd {job_id} --no-hand-filing withdrawn|answered_by_email|redone_by_operator). "
        "Nothing was recorded"
    )
