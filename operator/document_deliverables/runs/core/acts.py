"""What happens when an outside act goes wrong: a receiver that raised, an outcome that cannot be
known, a read-back that does not match. Builder A owns this file.

effects.py sends; it calls here with what it learned from the receiver (whether it keeps a
lookup), so this module never talks to a receiver itself. Each decision, its event and the
help it opens are one transaction.
"""

from __future__ import annotations

import json
import sqlite3

from document_deliverables.runs.core import events, help, store
from document_deliverables.runs.core.runtime import Runtime

ASK_KINDS = ("ask_helper", "ask_approver")
# A receiver with a lookup that raised this many times on one act, each time with the lookup
# saying it was not applied, is not going to take it: a person looks, rather than a loop.
RAISES_BEFORE_HELP = 2
# Where a task can be when one of its effects goes wrong and help may still open for it. A task
# already waiting (on a person, or on help for another obstacle) is not asked again: the
# effect's state records the obstacle, and effects.finish() opens help for it if the task comes back.
_HELP_FROM = ("running", "queued")


def acts_held(conn: sqlite3.Connection) -> set[int]:
    """The tasks none of whose outside acts may be performed now.

    A task waiting on help, or with an act of its current generation whose outcome is unknown or whose
    read-back failed, sends no act until a person settles it (help_cleared): its acts were staged
    together, and doing the later ones over an earlier one that may not have landed is a second wrong
    thing, not a recovery. (Twin, 2026-12-07: a draft cut short by a kill went unknown, and the note
    staged in the same step was still filed, into a second folder, in the same outbox pass.) Requests
    to a helper or an approver are not acts here: help could never be asked if they were held.
    """
    rows = conn.execute(
        "SELECT j.id FROM jobs j WHERE j.state = 'waiting_help' UNION "
        "SELECT e.job_id FROM effects e JOIN jobs j ON j.id = e.job_id WHERE e.generation = j.generation "
        "AND e.act IN ('act', 'prepare') AND e.state IN ('unknown', 'failed')"
    )
    return {int(r[0]) for r in rows}


def on_raise(rt: Runtime, eff: sqlite3.Row, *, has_lookup: bool) -> None:
    """The receiver raised while performing (D14).

    With a lookup, the first raise leaves the act pending and ``attempted`` so the next send
    looks it up before performing, and a task running under a claim goes back to queued for
    that. A second raise on the same act (its lookup having said not applied) is unknown and
    help. Without a lookup the act may or may not have happened, so it is never sent again.
    """
    now = rt.now()
    task_id = int(eff["job_id"])
    data = {"verb": eff["verb"], "effect": eff["id"]}
    with rt.store.tx() as conn:
        events.append(conn, task_id, "effect_raised", now, data)
        raised = conn.execute(
            "SELECT COUNT(*) FROM events WHERE job_id = ? AND type = 'effect_raised' AND data_json = ?",
            (task_id, json.dumps(data, sort_keys=True)),
        ).fetchone()[0]
        if not has_lookup or int(raised) >= RAISES_BEFORE_HELP:
            _record_unknown(rt, conn, eff, now=now)
        elif store.task(conn, task_id)["state"] == "running":
            store.transition(conn, task_id, "queued", "requeued", now=now, bump_epoch=True)


def on_unknown(rt: Runtime, eff: sqlite3.Row) -> None:
    """The outcome cannot be known: ``effect_unknown``, never sent again, help with ``effect_unknown``."""
    with rt.store.tx() as conn:
        _record_unknown(rt, conn, eff, now=rt.now())


def _record_unknown(rt: Runtime, conn: sqlite3.Connection, eff: sqlite3.Row, *, now: float) -> None:
    conn.execute("UPDATE effects SET state = 'unknown', updated_at = ? WHERE id = ?", (now, eff["id"]))
    events.append(conn, int(eff["job_id"]), "effect_unknown", now, {"verb": eff["verb"], "effect": eff["id"]})
    _open_effect_help(rt, conn, eff, "effect_unknown", now=now)


def on_readback_mismatch(rt: Runtime, eff: sqlite3.Row) -> None:
    """Mark the act ``failed``, record ``readback_mismatch`` and open help (D15)."""
    now = rt.now()
    with rt.store.tx() as conn:
        conn.execute("UPDATE effects SET state = 'failed', updated_at = ? WHERE id = ?", (now, eff["id"]))
        events.append(conn, int(eff["job_id"]), "readback_mismatch", now, {"verb": eff["verb"], "effect": eff["id"]})
        _open_effect_help(rt, conn, eff, "readback_mismatch", now=now)


def _open_effect_help(rt: Runtime, conn: sqlite3.Connection, eff: sqlite3.Row, code: str, *, now: float) -> None:
    """Help over one effect, inside the caller's transaction.

    A request to a person (a helper or an approver) whose delivery is unknown opens no help
    of its own: the task already waits on that person, and that wait's deadline decides.
    """
    task_id = int(eff["job_id"])
    if eff["act"] in ASK_KINDS or store.task(conn, task_id)["state"] not in _HELP_FROM:
        return
    help.open_help(rt, conn, task_id, step=eff["step"], stop_code=code, tried=f"{eff['verb']} {eff['id']}", now=now)
