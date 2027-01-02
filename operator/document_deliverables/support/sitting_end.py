"""How a seat driver's sitting ends when its task waits on a deferred work run (document_deliverables/runs/core/work.py
``deferral``), for the document kinds (seat_task.py) and the chronology (seat_chron_task.py) alike: never by
spinning to the wall on a task the runner will not claim again in this sitting.
"""

from __future__ import annotations

import re
from typing import Any

from document_deliverables.runs.core import store, work
from document_deliverables.seat.calls.seat_errors import unreachable


def marker(conn: Any, task_id: int) -> str:
    """How far the task has got, for the pickup's ``continue:`` line: its step and its settled runs."""
    row = store.task(conn, task_id)
    runs = conn.execute("SELECT COUNT(*) FROM calls WHERE job_id = ? AND reply_json IS NOT NULL", (task_id,))
    text = f"{row['cursor_step'] or 'start'}_{int(runs.fetchone()[0])}".lower()
    return re.sub(r"[^a-z0-9_]+", "_", text)[:60]


#: The ending of a sitting with no Claude subscription login for the walled agent to run on: the task waits on
#: SMD (bin/ops-coordinator-run ``needs_smd:*``), never runs on the client's metered key instead.
NO_SUBSCRIPTION = "needs_smd:no_subscription"


#: The code a seat read ends with when it ran past its wait (seat_errors ``error_code`` of ``TimeoutExpired``).
READ_TIMED_OUT = "timeout_expired"
#: The ending of a scheduled kind's slot whose read timed out (lane_sitting ``slot_not_laid_out``): its seat row is
#: ended failed and the next slot reads again; bin/ops-coordinator-take holds it only on the third in a row.
NEXT_SLOT = "next_slot:"


# THE RULE for an ending that gives a task back to wait or ends its seat row (sitting.py ``not_laid_out`` and
# ``after``, lane_sitting ``slot_not_laid_out``): a quiet ending (``continue:``, ``next_slot:``: nothing
# mailed) only when that write answered ok. Otherwise the task is held and mailed (``could_not_release:``,
# ``could_not_end:``), because a row the seat still shows as running is never offered or ended again.


def read_ending(name: str, error: object) -> str:
    """How a sitting ends when its read ``name`` of the seat failed with ``error``.

    A read that only timed out changed nothing on the seat or the firm's records, so it is a wait, not a
    fault for SMD: ``continue:<name>_timeout_expired``. The claim offers the task again with nothing mailed,
    and holds it only when the same read times out three times running (bin/ops-coordinator-take, the
    ``continue`` marker's STALLS); a scheduled kind's slot is ended failed instead, and the next slot reads
    again (lane_sitting ``run_lane_job``, ``NEXT_SLOT``). Any other failure is ``<name>_<error>``, as
    before. WHY: a negotiation plan read past the 900 s seat-call wait ended the slot held for SMD
    (``plan_timeout_expired``) with nothing done, a person in the loop for a wait (2026-12-13).
    A read that could not reach the seat at all, through the restart the call waited out (seat_calls
    ``RESTART_PAUSES``), is the same wait (seat_errors ``unreachable``): 2026-12-14, a slot claimed as a
    release restarted the seat ended held, its plan read unanswered."""
    code = f"{name}_{error}"
    waits = str(error) == READ_TIMED_OUT or unreachable(error)
    return f"continue:{re.sub(r'[^a-z0-9_]+', '_', code.lower()).strip('_')[:60]}" if waits else code


def unreached(*answers: dict[str, Any]) -> str | None:
    """A document task's inputs not laid out because a read could not reach the seat: the first such read's
    ending (``read_ending``, a wait: ``continue:inputs_<code>``), else None (the cause is the task's own)."""
    codes = [a.get("error") for a in answers if not a.get("ok")]
    return next((read_ending("inputs", c) for c in codes if unreachable(c)), None)


def deferred_ending(conn: Any, task_id: int, now_marker: str, first_marker: str | None) -> str | None:
    """A sitting that ends on a deferred work run (document_deliverables/runs/core/work.py ``deferral``): ``no_space`` when
    what a step keeps found the volume full; ``continue:<marker>``
    after no time left (the next sitting claims it at once) or a usage limit met after progress;
    ``waiting_usage:<marker>`` when every account was at its limit and nothing moved this sitting;
    ``NO_SUBSCRIPTION`` when the walled agent found no subscription login to run on."""
    d = work.deferral(conn, task_id)
    if d is None:
        return None
    if d.get("code") == "no_space":
        return "no_space"  # held: SMD frees the volume; the next sitting goes on from the same place
    if d.get("code") == "no_subscription":
        return NO_SUBSCRIPTION
    if d.get("code") == "usage_limit" and now_marker == first_marker:
        return f"waiting_usage:{now_marker}"
    return f"continue:{now_marker}"


#: The worker's error code for a run whose output held a credential (worker_cli): the task is held for SMD.
CREDENTIAL_IN_OUTPUT = "credential_in_output"


def ending(conn: Any, task_id: int, first_marker: str | None = None) -> str:
    row = store.task(conn, task_id)
    state = str(row["state"])
    if state == "finished":
        return "finished"
    deferred = deferred_ending(conn, task_id, marker(conn, task_id), first_marker)
    if deferred is not None:
        return deferred
    wait = conn.execute("SELECT code FROM waits WHERE job_id = ? AND state = 'open'", (task_id,)).fetchone()
    helped = conn.execute(
        "SELECT stop_code, tried FROM help_requests WHERE job_id = ? AND state = 'open'", (task_id,)
    ).fetchone()
    if wait is not None:
        return f"needs_firm:{wait[0]}"
    if helped is not None and CREDENTIAL_IN_OUTPUT in str(helped[1] or ""):
        # A run's output held a credential: nothing of it came back. Named, so the held claim's mail says so.
        return f"help_{CREDENTIAL_IN_OUTPUT}"
    if helped is not None:
        return f"help_{helped[0]}"
    return f"{state}_{row['reason_code'] or 'none'}"
