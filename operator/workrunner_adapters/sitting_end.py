"""How a seat driver's sitting ends when its job waits on a deferred work run (workrunner/core/work.py
``deferral``), for the document kinds (seat_job.py) and the chronology (seat_chron_job.py) alike: never by
spinning to the wall on a job the runner will not claim again in this sitting.
"""

from __future__ import annotations

import re
from typing import Any

from workrunner.core import store, work


def marker(conn: Any, job_id: int) -> str:
    """How far the job has got, for the pickup's ``continue:`` line: its step and its settled runs."""
    row = store.job(conn, job_id)
    runs = conn.execute("SELECT COUNT(*) FROM calls WHERE job_id = ? AND reply_json IS NOT NULL", (job_id,))
    text = f"{row['cursor_step'] or 'start'}_{int(runs.fetchone()[0])}".lower()
    return re.sub(r"[^a-z0-9_]+", "_", text)[:60]


#: The ending of a sitting with no Claude subscription login for the walled agent to run on: the job waits on
#: SMD (bin/ops-workrunner-run ``needs_smd:*``), never runs on the client's metered key instead.
NO_SUBSCRIPTION = "needs_smd:workrunner_no_subscription"


def deferred_ending(conn: Any, job_id: int, now_marker: str, first_marker: str | None) -> str | None:
    """A sitting that ends on a deferred work run (workrunner/core/work.py ``deferral``): ``no_space`` when
    what a step keeps found the volume full; ``continue:<marker>``
    after no time left (the next sitting claims it at once) or a usage limit met after progress;
    ``waiting_usage:<marker>`` when every account was at its limit and nothing moved this sitting;
    ``NO_SUBSCRIPTION`` when the walled agent found no subscription login to run on."""
    d = work.deferral(conn, job_id)
    if d is None:
        return None
    if d.get("code") == "no_space":
        return "no_space"  # held: SMD frees the volume; the next sitting goes on from the same place
    if d.get("code") == "no_subscription":
        return NO_SUBSCRIPTION
    if d.get("code") == "usage_limit" and now_marker == first_marker:
        return f"waiting_usage:{now_marker}"
    return f"continue:{now_marker}"
