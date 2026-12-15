"""Close what a work-runner run left open on the workspace when its request was delivered by hand.

    python -m workrunner_adapters.hand_closed <row or job id> --why <code> [--home ~/workrunner]

Run as ops on the client's workspace. A run that ended needing a person (a hand-over ended could-not, a recipe
job's hand work) leaves its runner's open help request in ``<home>/<id>/state/state.db`` and one hand-work task,
``~/inbox/pending-<stamp>-<id>.md``, which the hourly triage lists until someone takes it
(bin/lib/work_health_workspace_tasks.py). When the request was answered another way (a hand session delivered
it), nothing would ever close either. This does, and touches nothing else:

* every open help request of the run is cancelled, by the runner's own code (workrunner/core/help.py
  ``cancel_open``);
* the row's waiting task is renamed ``closed-<name>`` beside it: ops-start takes and the triage lists only
  ``pending-*`` and ``task-*``, so it is kept, read by nobody;
* ``<home>/<id>/closed.json`` records why and when.

Nothing on the seat is changed. The seat's own row (``smd_owed``), back with SMD after a could-not, is closed
for the triage in operator/contracts/work-health-closed.yaml (``job: <row id>``), reviewed in a PR. Run twice,
the second run finds nothing open and says so.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import time
from pathlib import Path

from workrunner.core import help as runner_help
from workrunner.core import store
from workrunner_adapters.seat_home import write_whole

_ID = re.compile(r"^[0-9A-HJKMNP-TV-Z]{26}$")
_WHY = re.compile(r"^[a-z][a-z0-9_]{1,60}$")


def close(job: str, *, home_root: Path, inbox: Path, why: str) -> dict[str, int]:
    """{"help": help requests cancelled, "tasks": waiting tasks set aside}."""
    home = home_root / job
    cancelled = 0
    db = home / "state" / "state.db"
    if db.exists():
        st = store.Store(db)
        try:
            with st.tx() as conn:
                for row in conn.execute("SELECT DISTINCT job_id FROM help_requests WHERE state = 'open'").fetchall():
                    while runner_help.cancel_open(conn, int(row[0]), now=time.time()):
                        cancelled += 1
        finally:
            st.conn.close()
    tasks = 0
    for task in sorted(inbox.glob(f"pending-*-{job}.md")):
        task.rename(task.with_name(f"closed-{task.name}"))
        tasks += 1
    if home.is_dir():
        write_whole(home / "closed.json", json.dumps({"job": job, "why": why, "at": time.time()}))
    return {"help": cancelled, "tasks": tasks}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m workrunner_adapters.hand_closed")
    ap.add_argument("job")
    ap.add_argument("--why", required=True, help="a code, e.g. delivered_by_hand")
    ap.add_argument("--home", default=str(Path.home() / "workrunner"))
    a = ap.parse_args(argv)
    if not _ID.match(a.job) or not _WHY.match(a.why):
        ap.error("the id is a 26-character ULID and --why is a lower-case code")
    inbox = Path(os.environ.get("OPS_INBOX") or Path.home() / "inbox")
    got = close(a.job, home_root=Path(a.home), inbox=inbox, why=a.why)
    print(f"CLOSED {a.job} help={got['help']} tasks={got['tasks']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
