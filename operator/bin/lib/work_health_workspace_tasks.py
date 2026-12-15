"""Each client ops workspace's waiting hand-work tasks, read by the hourly triage
(work-health.py --machines, run by operator/ops-machine/bin/ops-triage on smd-ops).

WHY (the Captain, 2026-12-14: stalled work must not "just sit"). A job the
workspace could not finish, or a hand-over it could not finish, leaves one task
file in the workspace's ``~/inbox`` (bin/ops-workrunner-run ``hand_work_task``),
which a person's ``ops <client>`` session takes (bin/ops-start renames it
``task-<stamp>-<pid>.md``) and answers in ``~/outbox`` under the same name.
Nothing scheduled may open that session, and nothing told anyone a task was
waiting: a recipe job's hand work is not mailed at all, so its task could sit
for days unseen. Now every task is an item here once it has waited too long:

* a task nobody took (a person's ``pending-*.md``, or the monitor agent's
  ``monitor-*.md``, which only it takes: bin/ops-monitor) past :data:`PENDING_AFTER`;
* a task taken with no outcome written (``task-*.md`` and no ``~/outbox`` file
  of the same name) past :data:`TAKEN_AFTER` from when it was taken.

Each is a stable key per task, so it is NEW once and "still open" after, until
the task is taken or answered.

READING. One listing over ``fly ssh``, only on a Machine that is already
running (never woken), as the disk check reads (``work_health_workspace_disk``):
file names and times only, never a task's words. A stopped Machine's last
listing still stands, from a cache on smd-ops: a task cannot be taken while its
Machine is stopped, so it stays flagged. A workspace that could not be read
while running is a gap in the email's footer, never an all-clear.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

from bin.lib import seat_bound
from bin.lib import work_health as wh
from bin.lib import work_health_workspace_disk as disk

KIND = "hand_work_waiting"
RANK = 23
PENDING_AFTER = timedelta(hours=2)
TAKEN_AFTER = timedelta(hours=8)
#: One line per task file: ``TASK <mtime epoch> <out|-> <file name>``. Names and times only.
LIST = (
    'cd "$HOME" && for f in inbox/pending-*.md inbox/monitor-*.md inbox/task-*.md; do [ -e "$f" ] || continue; '
    'b=$(basename "$f"); o=-; [ -e "outbox/$b" ] && o=out; echo "TASK $(stat -c %Y "$f") $o $b"; done; echo LISTED'
)
_LINE = re.compile(r"^TASK ([0-9]{1,12}) (out|-) ((?:pending|monitor|task)-[0-9A-Za-z_.-]{1,120}\.md)$")
_TAKEN = re.compile(r"^task-([0-9]{8}T[0-9]{6})-")


def parse(text: str) -> Optional[list[dict[str, Any]]]:
    """[{name, mtime, answered}] from the listing, or None when it did not finish (no ``LISTED``)."""
    lines = text.strip().splitlines()
    if not lines or lines[-1].strip() != "LISTED":
        return None
    out = []
    for line in lines[:-1]:
        m = _LINE.match(line.strip())
        if m:
            out.append({"name": m.group(3), "mtime": int(m.group(1)), "answered": m.group(2) == "out"})
    return out


def read_one(ws: dict[str, str], now: datetime, run: disk.Runner = disk._run) -> tuple[Optional[dict], str]:
    """(reading, "") from a running Machine; (None, "stopped") when none runs; (None, why) when unread."""
    env = disk._env_for(ws["slug"])
    rc, out = run(["fly", "machine", "list", "-a", ws["app"], "--json"], env)
    if rc != 0:
        return None, f"could not list the Machines of {ws['app']}"
    try:
        started = any(str(m.get("state") or "") == "started" for m in json.loads(out or "[]"))
    except (ValueError, AttributeError):
        return None, f"fly machine list -a {ws['app']} did not print a Machine list"
    if not started:
        return None, "stopped"
    cmd = seat_bound.bounded(shlex.join(["bash", "-c", LIST]), disk.RUN_WAIT_S)
    rc, out = run(["fly", "ssh", "console", "-a", ws["app"], "-u", "ops", "--pty=false", "-C", cmd], env)
    tasks = parse(out) if rc == 0 else None
    if tasks is None:
        return None, f"the hand-work tasks on {ws['app']} could not be listed"
    return {"tasks": tasks, "read_at": now.isoformat()}, ""


def _taken_at(name: str, mtime: int) -> datetime:
    m = _TAKEN.match(name)
    if m:
        try:
            return datetime.strptime(m.group(1), "%Y%m%dT%H%M%S").replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    return datetime.fromtimestamp(mtime, tz=timezone.utc)


def task_items(ws: dict[str, str], reading: dict[str, Any], now: datetime) -> list[wh.Item]:
    """The items for one listing: each task waiting past its bound."""
    out = []
    for task in reading.get("tasks") or []:
        name = str(task.get("name") or "")
        if task.get("answered"):
            continue
        pending = name.startswith(("pending-", "monitor-"))
        since = _taken_at(name, int(task.get("mtime") or 0))
        waited = now - since
        if waited < (PENDING_AFTER if pending else TAKEN_AFTER):
            continue
        hours = int(waited.total_seconds() // 3600)
        if pending:
            what = (
                f"MISS: a hand-work task on the ops workspace {ws['app']} has waited {hours} hours with nobody taking "
                f"it ({name}): a held job or a hand-over that could not finish, which no one is working on."
            )
            todo = (
                f"Open a session on that workspace (ops {ws['slug']}); it takes the oldest waiting task. The task "
                "file says what stopped and where the run's work is kept."
                if name.startswith("pending-")
                else f"The workspace's monitor agent has not opened a worker on it: attach (ops {ws['slug']}) and "
                "read its monitor window and ~/logs/monitor.log."
            )
        else:
            what = (
                f"MISS: a hand-work task on the ops workspace {ws['app']} was taken {hours} hours ago and has "
                f"written no outcome ({name}): the session working it has stopped or stalled."
            )
            todo = (
                f"Attach to that workspace (ops {ws['slug']}) and read the task's window: carry it on, or write its "
                "outcome to the outbox file of the same name once it is answered."
            )
        waiting = wh.item(ws["seat"], KIND, f"{ws['app']}:{name}", since, what, todo)
        waiting.rank = RANK  # beside a held job: work nobody is doing
        out.append(waiting)
    return out


def items(
    repo: Path, now: datetime, cache_path: Path, run: disk.Runner = disk._run
) -> tuple[list[wh.Item], dict[str, list[str]]]:
    """(items, gaps) over every workspace."""
    out: list[wh.Item] = []
    gaps: dict[str, list[str]] = {}
    try:
        workspaces = disk.registry(repo)
    except (OSError, ValueError) as exc:
        return [], {"ops workspaces": [f"hand-work tasks not checked: registry unreadable ({type(exc).__name__})."]}
    cache = disk.load_cache(cache_path)
    for ws in workspaces:
        reading, why = read_one(ws, now, run)
        if reading is not None:
            cache[ws["app"]] = reading
        elif why != "stopped":
            gaps.setdefault(ws["seat"], []).append(f"hand-work tasks not checked: {why}.")
        last = cache.get(ws["app"])
        if last is not None:
            out += task_items(ws, last, now)
    disk.save_cache(cache_path, cache)
    return out, gaps


def check(repo: Path, now: datetime, out: list[wh.Item], gaps: dict[str, list[str]]) -> None:
    """work-health.py --machines: add this hour's waiting-task items and gaps in place."""
    if shutil.which("fly") is None:
        gaps.setdefault("ops workspaces", []).append("hand-work tasks not checked: no fly CLI on this host.")
        return
    found, found_gaps = items(repo, now, default_cache())
    out += found
    for seat, lines in found_gaps.items():
        gaps.setdefault(seat, []).extend(lines)


def default_cache() -> Path:
    return Path(os.environ.get("OPS_WORKSPACE_TASKS_CACHE") or Path.home() / "state" / "workspace-tasks.json")


__all__ = ["KIND", "PENDING_AFTER", "TAKEN_AFTER", "check", "items", "parse", "read_one", "task_items"]
