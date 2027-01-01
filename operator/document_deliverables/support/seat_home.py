"""What a seat task keeps in its home on the workspace (~/workrunner/<task>), and when it lets it go.

A task's home holds the matter's files laid out once, the runner's state and the documents it kept. The
files a pull could not fetch are listed among the matter's files for the drafter and counted for the
run's ending line; at delivery the copies go and the rest is marked as delivered work, which the daily
sweep deletes 30 days later. A held task keeps everything: a person finishes it from there.
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import time
from pathlib import Path
from typing import Any


#: The list of matter files a task could not fetch, laid out among the matter's files so the drafter reads
#: it there (the kind's brief names it). Only written when there is something on it.
NOT_READ = "_files not read.txt"
WHY_NOT_READ = {
    "refused": "the practice system refused to give it",
    "not_held": "the practice system no longer holds it",
    "changed_while_read": "it changed while it was being read",
    "not_served": "the practice system gave no download for it",
    "too_large": "it is too large to fetch",
    "not_downloaded": "it could not be downloaded",
}


def count_not_read(home: Path, n: int) -> None:
    """How many papers the task could not read, kept for its ending line (seat_task.py ``main``), whatever its kind."""
    (home / "pull.json").write_text(json.dumps({"not_read": n}))


def note_not_read(matter: Path, home: Path, not_read: list[dict[str, Any]]) -> None:
    """The files a pull could not fetch: listed for the drafter, and counted for the run's ending
    line. A task still drafts without them, never silently."""
    count_not_read(home, len(not_read))
    if not not_read:
        return
    lines = [f"{f['name']} - {WHY_NOT_READ.get(f['why'], WHY_NOT_READ['not_downloaded'])}" for f in not_read]
    head = "These files are on the matter but could not be read for this task, so they are not in this folder:"
    (matter / NOT_READ).write_text("\n".join([head, *lines]) + "\n", encoding="utf-8")


def write_whole(path: Path, text: str) -> None:
    """A file replaced whole or not at all: a full disk mid-write leaves the old one, never an empty file
    that every later read fails on."""
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def keep_as_delivered(home: Path) -> None:
    """Delivered work kept as the workspace keeps all delivered work (docs/handbook/ops-machine.md,
    "Delivered work is kept 30 days after delivery, then deleted"): the marker ``ops-deliver`` writes,
    the date it was delivered, at the top of the task's directory, which the daily sweep (bin/ops-sweep)
    finds and deletes 30 days later. The matter's files and every run's working copies go now: the
    delivered documents are on the matter and kept here, and nothing reads the inputs again."""
    for copy in (home / "inputs", home / "state" / "work"):
        shutil.rmtree(copy, ignore_errors=True)  # first: on a full disk this is what makes room
    drop_matter_side(home)
    write_whole(home / ".DELIVERED", time.strftime("%Y-%m-%d") + "\n")


def drop_matter_side(home: Path) -> bool:
    """A workspace row's laid-out matter (prepare_reads ``matter_side``, ``~/workrunner/.matter/<row>``: its page
    texts, attachments, claims and every recipe run kept unfinished, client text) deleted with the row's settlement:
    nothing removed it before (2026-12-21). Left while a run beside the lead holds the row (side_run.py): that run's
    own ending deletes it (side_run ``release``, for prepare and recipe alike), and for a delivered row the daily sweep
    deletes it with the row's home (bin/ops-sweep) should that run have been killed. True when it is gone."""
    from document_deliverables.support import side_run
    from document_deliverables.support.prepare_reads import matter_side

    from document_deliverables.support.row_examples import drop_all

    drop_all(home)  # the firm's papers a find pulled for the lead (row_examples.py), whatever holds the row
    side = matter_side(home)
    if not side.exists():
        return True
    if side_run.holder(home) is not None:
        return False
    shutil.rmtree(side, ignore_errors=True)
    return not side.exists()


def second_rounds(home: Path, task_id: str) -> int:
    """How many times the second agent sent this seat task's step back to run with its note (workrunner
    core/second.py): ``second=<n>`` on the run's ending line, so a kind of work leaning on it is seen. 0 when the task
    has no runner state yet, or state from before the second agent."""
    db = home / "state" / "state.db"
    if not db.exists():
        return 0
    conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        row = conn.execute(
            "SELECT COUNT(*) FROM help_requests h JOIN jobs j ON j.id = h.job_id WHERE j.submit_key = ? "
            "AND h.cleared_by = 'second'",
            (task_id,),
        ).fetchone()
    except sqlite3.OperationalError:
        return 0  # a state file from before the column
    finally:
        conn.close()
    return int(row[0])
