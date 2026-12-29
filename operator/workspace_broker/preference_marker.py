"""The mark on a rule the seat recorded itself from a person's own words: a signer's in their request (2026-12-22),
or any of the client's staff's (``rule_record_stated``). The stored name is older than the second.

When a firm attorney asks for a revision and says, in the same email, how they want every
document of that kind written, the seat records that sentence as a rule scoped to them and
the kind (``preference_record.py``). Nobody was asked to confirm it and nobody is written to,
so the two audit rows the firm's feed would show for it carry this mark in ``actor``: the
``RULE_RECORDED_BY_SMD`` row the recorder writes, and the ``ESTABLISHMENT_RESULT`` row
written once it installs. The portal renders the first as one line that says what happened
and the second as nothing (``src/lib/portal/operator/activity-language.ts``,
``STATED_IN_REVISION_ACTOR``), because the feed is given ``actor`` and never the metadata
(overlay ``shared/runtime_read.py``).

The installed rule carries :data:`APPLIED_AS` as its ``applied_by``, so the rule itself says
how it came in: the purge (``preference_purge.py``) and the root intake's withdraw
(``establish_intake/withdraw.py``) remove only rules that carry it.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from .establishment_validation import build_result_row

#: The ``actor`` of both audit rows (the portal's ``STATED_IN_REVISION_ACTOR``).
MARK = "stated-in-revision"
#: The installed rule's ``applied_by`` (the intake's ``withdraw.APPLIED_AS``).
APPLIED_AS = "operator:stated-in-revision"
RECORDED = "RULE_RECORDED_BY_SMD"


def mark_of(db_path: str | None, *, run_id: str = "", proposal_id: str = "") -> bool | None:
    """Whether a marked recorder row names this run (or this rule); None when the log cannot be read, so no
    caller can take "unread" for "not marked". No key, or no log configured, is False: nothing names it."""
    key, value = ("run_id", run_id) if run_id else ("proposal_id", proposal_id)
    if not db_path or not value:
        return False
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=5.0)
    except sqlite3.Error:
        return None
    try:
        found = conn.execute(
            "SELECT 1 FROM audit_log WHERE action_type=? AND actor=? AND json_extract(metadata, ?)=? LIMIT 1",
            (RECORDED, MARK, f"$.{key}", value),
        ).fetchone()
    except sqlite3.Error:
        return None
    finally:
        conn.close()
    return found is not None


def recorded_from(db_path: str | None, sender: str, email_id: str) -> list[str] | None:
    """The marked rules recorded from ``sender``'s email (its internet message id), by id, taken back since or not;
    None when the log cannot be read."""
    if not db_path:
        return []
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=5.0)
    except sqlite3.Error:
        return None
    try:
        rows = conn.execute(
            "SELECT json_extract(metadata, '$.proposal_id') FROM audit_log WHERE action_type=? AND actor=? "
            "AND json_extract(metadata, '$.source_internet_message_id')=? AND json_extract(metadata, '$.instructed_by')=?",
            (RECORDED, MARK, email_id, sender),
        ).fetchall()
    except sqlite3.Error:
        return None
    finally:
        conn.close()
    return [str(r[0]) for r in rows]


class LogUnread(OSError):
    """The audit log could not be read to say whether a run's rule was stated in a revision."""


def result_row(db_path: str | None, run_id: str, result: dict[str, Any]) -> dict[str, Any]:
    """The run's ``ESTABLISHMENT_RESULT`` row, marked when the rule it installs was recorded from a person's own words. Raises
    :class:`LogUnread` when the log cannot be read to say: no row is written then, rather than a guessed one (an
    unmarked row for a stated rule shows the firm a second line; a marked one for a confirmed rule hides its line).
    The log is the ledger's own WAL database, so a read that fails means the append would too, and each caller
    does what it does when the append fails: ``EstablishmentStore.status`` leaves the result for the next read,
    ``rule_owed_close`` keeps the stamp and logs the lost row."""
    mark = mark_of(db_path, run_id=run_id)
    if mark is None:
        raise LogUnread(f"the audit log cannot be read to mark run {run_id}")
    return build_result_row(run_id, result, actor=MARK if mark else "operator")


__all__ = ["APPLIED_AS", "MARK", "LogUnread", "mark_of", "recorded_from", "result_row"]
