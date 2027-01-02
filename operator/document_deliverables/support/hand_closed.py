"""Close what a workspace run left open on the workspace when its request was answered another way.

    python -m document_deliverables.support.hand_closed <row or task id> --why <code> [--home ~/workrunner]
        [--seat-app hermes-<slug> --repo ~/dev/ss-console --end-row <could-not code>]

Run as ops on the client's workspace. A run that ended needing a person (a handed request ended could-not or staged
for a check, a recipe task's hand work) leaves its runner's open help request in ``<home>/<id>/state/state.db``
and one hand-work task, ``~/inbox/pending-<stamp>-<id>.md``, which the hourly triage lists until someone takes
it (bin/lib/work_health_workspace_tasks.py). When the request was answered another way (a hand session
delivered it, or the staged result failed its check), nothing would ever close either. This does:

* every open help request of the run is cancelled, by the runner's own code (document_deliverables/runs/core/help.py
  ``cancel_open``);
* the row's waiting task is renamed ``closed-<name>`` beside it: ops-start takes and the triage lists only
  ``pending-*`` and ``task-*``, so it is kept, read by nobody;
* ``<home>/<id>/closed.json`` records why and when, and the row's laid-out matter (``.matter/<id>``, any recipe run
  it kept included) is deleted (seat_home ``drop_matter_side``);
* with ``--end-row <code>`` and the seat named: a handed request row still open and the workspace's (a staged one) is
  ended could-not with that code on the seat (``handover_end``: back to SMD, paged), so the triage's staged line
  clears by its one rule (the row is no longer open and the workspace's). A row already closed or SMD's is left.

The seat's own row, once back with SMD, is closed for the triage in operator/contracts/work-health-closed.yaml
(``job: <row id>``), reviewed in a PR. Run twice, the second run finds nothing open and says so.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from pathlib import Path

from document_deliverables.runs.core import help as runner_help
from document_deliverables.runs.core import store
from document_deliverables.seat.calls.seat_calls import SeatCall
from document_deliverables.seat.calls.seat_home import drop_matter_side, write_whole

_ID = re.compile(r"^[0-9A-HJKMNP-TV-Z]{26}$")
_WHY = re.compile(r"^[a-z][a-z0-9_]{1,60}$")


def set_aside_tasks(inbox: Path, task: str) -> int:
    """The row's waiting tasks renamed ``closed-<name>``; how many."""
    found = sorted(inbox.glob(f"pending-*-{task}.md")) if inbox.is_dir() else []
    for left in found:
        left.rename(left.with_name(f"closed-{left.name}"))
    return len(found)


def end_row(seat: SeatCall, task: str, code: str) -> str:
    """The seat's handed request row ended could-not when it is still open and the workspace's: ``ended``, or why
    not."""
    row = seat("handover_row", {"owed_id": task})
    if not row.get("ok"):
        return f"left:{row.get('error') or 'unread'}"  # closed, SMD's already, or not a handed row
    got = seat("handover_end", {"owed_id": task, "code": code})
    return "ended" if got.get("ok") else f"not_ended:{got.get('error') or 'refused'}"


def close(
    task: str, *, home_root: Path, inbox: Path, why: str, seat: SeatCall | None = None, end_code: str = ""
) -> dict[str, object]:
    """{"help": help requests cancelled, "tasks": waiting tasks set aside, "row": what was done on the seat}."""
    home = home_root / task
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
    row_done = end_row(seat, task, end_code) if seat is not None and end_code else "not_asked"
    tasks = set_aside_tasks(inbox, task)
    if home.is_dir():
        write_whole(home / "closed.json", json.dumps({"job": task, "why": why, "row": row_done, "at": time.time()}))
    drop_matter_side(home)  # the row's laid-out matter and any recipe run it kept: answered, nothing resumes them
    return {"help": cancelled, "tasks": tasks, "row": row_done}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m document_deliverables.support.hand_closed")
    ap.add_argument("task")
    ap.add_argument("--why", required=True, help="a code, e.g. delivered_by_hand")
    ap.add_argument("--home", default=str(Path.home() / "workrunner"))
    ap.add_argument("--seat-app", default=None)
    ap.add_argument("--repo", default=str(Path.home() / "dev" / "ss-console"))
    ap.add_argument("--end-row", default="", help="a could-not code: end a handed request row still the workspace's")
    a = ap.parse_args(argv)
    if not _ID.match(a.task) or not _WHY.match(a.why) or (a.end_row and not _WHY.match(a.end_row)):
        ap.error("the id is a 26-character ULID; --why and --end-row are lower-case codes")
    if a.end_row and not a.seat_app:
        ap.error("--end-row needs --seat-app")
    seat = None
    if a.seat_app:
        from document_deliverables.seat.calls.seat_calls import RealSeat

        scratch = Path(a.home) / a.task / "readback"
        seat = RealSeat(a.seat_app, Path(a.repo), log=lambda line: print(line, file=sys.stderr), scratch=scratch)
    inbox = Path(os.environ.get("OPS_INBOX") or Path.home() / "inbox")
    got = close(a.task, home_root=Path(a.home), inbox=inbox, why=a.why, seat=seat, end_code=a.end_row)
    print(f"CLOSED {a.task} help={got['help']} tasks={got['tasks']} row={got['row']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
