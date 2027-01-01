"""A reply note in the thread of a drafting task SMD stopped and filed by hand
waits until that filing is recorded as the task's delivery: the broker's check,
the one ``note_send`` runs before it records a note.

WHY (2026-12-02, cause 16). On 11-24 SMD filed three documents by hand for a
stopped task and told the attorney in his thread; the filing was recorded as the
task's delivery two days later. Every change he asked in between was refused as
SMD's (``drafting_route.prior_filed_by_smd``), because the task store held no
delivery to revise. The root command that recorded notes then (removed
2026-12-12) held a note back on this. ``note_send`` is a broker call that any
root caller can make, so the check moved here, where every caller meets it.

WHAT CHANGED FROM THE COMMAND'S COPY (critique fix 7, 2026-12-09):

* "could not tell" refuses. The command's copy answered "nothing waits" when a
  store could not be read, so a read failure let a note through silently.
  Here an audit db that cannot be read, or a mailbox that cannot say which
  thread a task's request is in, is its own refusal (``Unreadable``).
* the thread is the mailbox's, not the agent's request index. The command
  placed each task's request in a thread by ``requests.db``, which the broker's
  uid cannot open on a seat (hermes 0700/0640; ``note_filed``, 2026-12-04: the
  same read refused every filed note on A&P). The broker asks its own mailbox
  which conversation a stopped task's request is in (``conversations``).
* only the conversation id is read (review fix 2, 2026-12-09). The first copy
  read each request as a reply target (``note_filed.mailbox_thread`` through
  ``msgraph_lookup._vetted``), so ONE stopped task whose request had a replyTo
  unlike its sender, was sent by the seat's own mailbox, or had Inbox copies
  that disagreed, refused every reply note on the seat until that unrelated
  task was settled. Now only a failure to reach the mailbox is ``Unreadable``;
  an email the mailbox does not hold, or an id it cannot name, is "not this
  thread".

A task is settled, and holds nothing, once its hand filing is recorded
(``DELIVERY_PROVEN``) or SMD recorded that it gets none (``HAND_FILING_NONE``).
"""

from __future__ import annotations

import sqlite3
from typing import Any, Callable

from records_contract import both_names

from . import msgraph_lookup
from .msgraph_ops import MsGraphRefused, MsGraphTransportError

#: SMD's stopped drafting tasks with neither record that settles them. The
#: newest 50, as the command's copy reads them.
_UNSETTLED_SQL = (
    "SELECT j.id, j.request_ref FROM drafting_tasks j WHERE j.state='failed' AND j.reason LIKE 'stopped_by_smd%' "  # noqa: S608 - the names are the contract's own
    "AND NOT EXISTS (SELECT 1 FROM audit_log a WHERE a.action_type IN ('DELIVERY_PROVEN','HAND_FILING_NONE') "
    f"AND {both_names.sql('work_kind', 'a.metadata')}='drafting' AND {both_names.sql('task_id', 'a.metadata')}=j.id) "
    "ORDER BY j.created_at DESC LIMIT 50"
)


class Unreadable(RuntimeError):
    """The check could not be made; the note is refused, never passed."""


def _unsettled(audit_db: str) -> list[tuple[str, str]]:
    """(task id, request ref) of each unsettled stopped task. A seat whose audit
    db has no drafting tasks table has none; any other failed read raises."""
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


def conversations(ops: Any) -> Callable[[str], frozenset[str]]:
    """A task's request email's conversation id(s), read from this seat's mailbox
    by its RFC id or Graph id with no reply-target vetting. Empty when the
    mailbox does not hold it or cannot name it; raises ``Unreadable`` only when
    the mailbox could not be read."""

    def thread_of(ref: str) -> frozenset[str]:
        try:
            return msgraph_lookup.conversation_ids(ops, ref)
        except MsGraphRefused:
            return frozenset()  # an id no Graph path can carry names no email in this thread
        except MsGraphTransportError as exc:
            raise Unreadable(str(exc)[:200]) from None

    return thread_of


def waiting(audit_db: str | None, thread: str, thread_of: Callable[[str], frozenset[str]]) -> str | None:
    """The id of a stopped drafting task whose request is in ``thread`` (the
    answered email's conversation id) and whose hand filing is not recorded,
    or None. Raises ``Unreadable`` when it cannot tell."""
    if not audit_db:
        raise Unreadable("this broker has no audit log to read")
    if not thread:
        raise Unreadable("the answered email's thread is not known")
    for task_id, ref in _unsettled(audit_db):
        try:
            if ref and thread in thread_of(ref):
                return task_id
        except Unreadable as exc:
            raise Unreadable(f"the mailbox could not say which thread task {task_id}'s request is in ({exc})") from exc
    return None


def refusal(task_id: str) -> str:
    """The refusal SMD reads (never the firm): the command's own sentence."""
    return (
        f"this thread's drafting task {task_id} was stopped by SMD and its hand filing is not recorded; record it "
        f"first (python -m tasks.drafting.deliver_by_smd {task_id} <record.json>), so a change he asks next "
        "revises the filed documents; or, if it gets no hand filing, record why (python -m "
        f"tasks.drafting.deliver_by_smd {task_id} --no-hand-filing withdrawn|answered_by_email|redone_by_operator). "
        "Nothing was recorded"
    )


def unreadable(why: str) -> str:
    return (
        f"whether this thread waits on a hand filing SMD has not recorded could not be checked ({why}); "
        "nothing was recorded. Run it again; if it repeats, that read is failing"
    )


__all__ = ["Unreadable", "conversations", "refusal", "unreadable", "waiting"]
