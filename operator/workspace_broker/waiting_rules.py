"""A rule the seat will not keep itself: one task for SMD, then its row ends.

Nothing waits for a yes any more: a rule is recorded as stated or it is SMD's to record by hand. An open row was left
by an older image, which waited for the person or an administrator, or by a crash between a proposal and its commit.
``PendingRuleStore.sweep`` hands each one here before it ends it, and is told which must stay open.

THE EMAIL the task is keyed on is the one the rule came from: its Record entry's when that is an email's id (the agent
wrote it, and it could be any words), else the row's own ``origin_json``, else the rule's id. The task names the rule's
id and never its words; SMD reads those from the row, which is kept while the task is open (:func:`still_owed`). A rule
held for a second reading (``rule_held``) that is not kept comes here too, with why. It closes
when that same rule is installed, whoever recorded it (``rule_owed_close``).

THE TASK FIRST, THEN THE ROW. A crash between the two leaves the row open and the task written; the next sweep finds
the task by the rule's id. A task that could not be written keeps the row open, so the rule is never lost.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from collections.abc import Callable, Iterable
from typing import Any

logger = logging.getLogger(__name__)


def _handed(conn: sqlite3.Connection, envelope: str) -> bool:
    """Whether the rule's task exists, open or closed; under the write lock, so two sweeps write one."""
    from . import smd_owed

    if not conn.in_transaction:
        conn.execute("BEGIN IMMEDIATE")
    found = conn.execute(
        "SELECT 1 FROM smd_owed WHERE kind = ? AND envelope_json = ? LIMIT 1", (smd_owed.KIND_RULE, envelope)
    ).fetchone()
    return found is not None


def _email(db_path: str, row: dict[str, Any]) -> str:
    from core.knowledge_base import rule_held, rule_owed_close
    from . import ops_owed

    if row["kind"] == rule_held.KIND:
        email = (row["payload"] or {}).get("email") or {}
        return str(email.get("internet_message_id") or "") or str(row["proposal_id"])
    ref = ops_owed.lookup_ref(rule_owed_close.proposal_ref(db_path, str(row["proposal_id"])))
    return ref or next(iter(sorted(ops_owed.ask_refs(row["origin_json"]))), "") or str(row["proposal_id"])


def _task(db_path: str, append: Callable[[dict[str, Any]], Any] | None, row: dict[str, Any], why: str) -> bool:
    """Whether the rule's one task is written, by this call or an earlier one."""
    from core.knowledge_base import rule_held, rule_owed_close
    from . import smd_owed

    proposal_id = str(row["proposal_id"])
    # A rule is recorded only for the firm now, so no install is ever this row's when it was for one person.
    ends = (
        "close it in work-health-closed.yaml once that is done"
        if row["scope"] == "person"
        else "this closes itself, else close it in work-health-closed.yaml"
    )
    # The rule on a held row is the seat's own line; the person's words for it, which SMD records, stand beside it.
    words = "from the person's words in" if row["kind"] == rule_held.KIND else "the words of"
    unchanged = "" if row["kind"] == rule_held.KIND else " unchanged"
    envelope = {"proposal_id": proposal_id}
    key = json.dumps(envelope, sort_keys=True)
    smd_owed.record(
        db_path,
        append,
        smd_owed.KIND_RULE,
        _email(db_path, row),
        f"{rule_owed_close.STATED_PREFIX} {why} as rule {proposal_id}; record {words} its "
        f"pending_rules row{unchanged} and {ends}; "
        f"send them nothing; from {row['instructed_by']}",
        envelope=envelope,
        refuse_if=lambda conn: _handed(conn, key),
    )
    # Read back rather than taken from the answer: False is also "it was already there".
    conn = smd_owed._connect(db_path)
    try:
        return _handed(conn, key)
    finally:
        conn.rollback()
        conn.close()


def hand_over(
    db_path: str,
    append: Callable[[dict[str, Any]], Any] | None,
    rows: Iterable[dict[str, Any]],
    why: str = "left waiting for a yes",
) -> set[str]:
    """Write SMD's task for each open rule of ``rows``. Returns the ids that must stay open: those whose task could
    not be written. Never raises."""
    keep: set[str] = set()
    for row in rows:
        try:
            ends = _task(db_path, append, row, why)
        except Exception:  # the row stays open and the next sweep tries again
            logger.exception("waiting_rules: rule %s could not be handed to SMD", row["proposal_id"])
            ends = False
        if not ends:
            keep.add(str(row["proposal_id"]))
    return keep


def still_owed(conn: sqlite3.Connection) -> set[str]:
    """The rules whose task is open: their rows hold the only copy of the words SMD records."""
    from . import smd_owed

    try:
        rows = conn.execute(
            "SELECT json_extract(envelope_json, '$.proposal_id') FROM smd_owed "
            "WHERE kind = ? AND closed_at IS NULL AND envelope_json IS NOT NULL",
            (smd_owed.KIND_RULE,),
        ).fetchall()
    except sqlite3.OperationalError:  # no such table: SMD was never owed anything here
        return set()
    return {str(r[0]) for r in rows if r[0]}


__all__ = ["hand_over", "still_owed"]
