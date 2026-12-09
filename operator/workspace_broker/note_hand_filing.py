"""A reply note in the thread of a drafting job SMD stopped and filed by hand
waits until that filing is recorded as the job's delivery: the broker's check,
the one ``note_send`` runs before it records a note.

WHY (2026-12-02, cause 16). On 11-24 SMD filed three documents by hand for a
stopped job and told the attorney in his thread; the filing was recorded as the
job's delivery two days later. Every change he asked in between was refused as
SMD's (``drafting_route.prior_filed_by_smd``), because the job store held no
delivery to revise. The root command ``jobs.note_by_smd`` has held a note back
on this (``jobs/hand_filing_gate.py``) since then. ``note_send`` is a broker
call that any root caller can make, so the check moves here, where every
caller meets it.

WHAT CHANGED FROM THE COMMAND'S COPY (critique fix 7, 2026-12-09):

* "could not tell" refuses. The command's copy answered "nothing waits" when a
  store could not be read, so a read failure let a note through silently.
  Here an audit db that cannot be read, or a mailbox that cannot say which
  thread a job's request is in, is its own refusal (``Unreadable``).
* the thread is the mailbox's, not the agent's request index. The command
  placed each job's request in a thread by ``requests.db``, which the broker's
  uid cannot open on a seat (hermes 0700/0640; ``note_filed``, 2026-12-04: the
  same read refused every filed note on A&P). The broker already asks its own
  mailbox which conversation an email is in (``note_filed.mailbox_thread``), and
  that is what places a stopped job's request here.

A job is settled, and holds nothing, once its hand filing is recorded
(``DELIVERY_PROVEN``) or SMD recorded that it gets none (``HAND_FILING_NONE``).
"""

from __future__ import annotations

import sqlite3
from typing import Callable

from . import note_filed

#: SMD's stopped drafting jobs with neither record that settles them. The
#: newest 50, as the command's copy reads them.
_UNSETTLED_SQL = (
    "SELECT j.id, j.request_ref FROM drafting_jobs j WHERE j.state='failed' AND j.reason LIKE 'stopped_by_smd%' "
    "AND NOT EXISTS (SELECT 1 FROM audit_log a WHERE a.action_type IN ('DELIVERY_PROVEN','HAND_FILING_NONE') "
    "AND json_extract(a.metadata,'$.lane')='drafting' AND json_extract(a.metadata,'$.job_id')=j.id) "
    "ORDER BY j.created_at DESC LIMIT 50"
)


class Unreadable(RuntimeError):
    """The check could not be made; the note is refused, never passed."""


def _unsettled(audit_db: str) -> list[tuple[str, str]]:
    """(job id, request ref) of each unsettled stopped job. A seat whose audit
    db has no drafting jobs table has none; any other failed read raises."""
    try:
        conn = sqlite3.connect(f"file:{audit_db}?mode=ro", uri=True, timeout=5.0)
        try:
            return [(str(i), str(r or "")) for i, r in conn.execute(_UNSETTLED_SQL).fetchall()]
        finally:
            conn.close()
    except sqlite3.OperationalError as exc:
        if "no such table" in str(exc).lower():
            return []
        raise Unreadable(f"the audit log could not be read ({exc})") from exc
    except sqlite3.Error as exc:
        raise Unreadable(f"the audit log could not be read ({exc})") from exc


def waiting(audit_db: str | None, thread: str, thread_of: Callable[[str], str]) -> str | None:
    """The id of a stopped drafting job whose request is in ``thread`` (the
    answered email's conversation id) and whose hand filing is not recorded,
    or None. Raises ``Unreadable`` when it cannot tell."""
    if not audit_db:
        raise Unreadable("this broker has no audit log to read")
    if not thread:
        raise Unreadable("the answered email's thread is not known")
    for job_id, ref in _unsettled(audit_db):
        try:
            if ref and thread_of(ref) == thread:
                return job_id
        except note_filed.ThreadUnreadable as exc:
            raise Unreadable(f"the mailbox could not say which thread job {job_id}'s request is in ({exc})") from exc
    return None


def refusal(job_id: str) -> str:
    """The refusal SMD reads (never the firm): the command's own sentence."""
    return (
        f"this thread's drafting job {job_id} was stopped by SMD and its hand filing is not recorded; record it "
        f"first (python -m jobs.drafting.deliver_by_smd {job_id} <record.json>), so a change he asks next "
        "revises the filed documents; or, if it gets no hand filing, record why (python -m "
        f"jobs.drafting.deliver_by_smd {job_id} --no-hand-filing withdrawn|answered_by_email|redone_by_operator). "
        "Nothing was recorded"
    )


def unreadable(why: str) -> str:
    return (
        f"whether this thread waits on a hand filing SMD has not recorded could not be checked ({why}); "
        "nothing was recorded. Run it again; if it repeats, that read is failing"
    )


__all__ = ["Unreadable", "refusal", "unreadable", "waiting"]
