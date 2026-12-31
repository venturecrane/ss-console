"""Each client ops workspace's waiting hand-work tasks, read by the hourly triage
(work-health.py --machines, run by operator/ops-machine/bin/ops-triage on smd-ops).

WHY (the Captain, 2026-12-14: stalled work must not "just sit"). A job the
workspace could not finish, or a hand-over it could not finish, leaves one task
file in the workspace's ``~/inbox`` (bin/ops-coordinator-run ``hand_work_task``),
which a person's ``ops <client>`` session takes (bin/ops-start renames it
``task-<stamp>-<pid>.md``) and answers in ``~/outbox`` under the same name.
Nothing scheduled may open that session, and nothing told anyone a task was
waiting: a recipe job's hand work is not mailed at all, so its task could sit
for days unseen. Now every task is an item here once it has waited too long:

* a task nobody took (``pending-*.md``) past :data:`PENDING_AFTER`;
* a task taken with no outcome written (``task-*.md`` and no ``~/outbox`` file
  of the same name) past :data:`TAKEN_AFTER` from when it was taken.

A waiting task is over once its row is settled after the task was left: delivered (``.DELIVERED`` in the row's
home, written when its reply went) or closed another way (``closed.json``; document_deliverables/support/recipe_state.py
``settled``), or closed by SMD in ``work-health-closed.yaml``. The row's claim says nothing here: it reads done when
the RUN ended, and a run that ended could-not is what leaves the task.

Each is a stable key per task, so it is NEW once and "still open" after, until
the task is taken or answered.

And one line for each open row the check holds on the firm's own sections and tables
(``STRUCTURE`` lines, work_health_workspace_structure.py, 2026-12-21), and one for each
signer's preference that was not kept (``PREFERENCE`` lines,
work_health_workspace_preferences.py, 2026-12-23).

And one for each request the workspace's roles gave to SMD, failed, or left unmoved (``EIGHT`` lines,
work_health_workspace_eight.py, 2026-12-24).

And one line for a delivered row that filed a new Word document (not a note or
an exhibit copy) whose kept record (``staged/staged.json`` ``library[].voice``,
library_lead.record) shows a drafting kind's voice not laid out (``none``) or
not read (its code), delivered inside :data:`VOICE_WITHIN` (2026-12-21). A voice
not read is let through by the check, so this line is where it is seen. A
revision-only row and a record with no ``voice`` key (from before the voice was
kept) are not judged.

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
from bin.lib import work_health_workspace_eight as eight
from bin.lib import work_health_workspace_preferences as prefs
from bin.lib import work_health_workspace_stock as stock
from bin.lib import work_health_workspace_structure as structure

KIND = "hand_work_waiting"
#: A request that has ended, by its row: SMD closing it with a reason ends its line. One still open is listed whatever
#: the file says, because closing it here stops nothing on the workspace.
_ENDED = frozenset({eight.GIVEN_KIND, prefs.KIND})
RANK = 23
PENDING_AFTER = timedelta(hours=2)
TAKEN_AFTER = timedelta(hours=8)
#: How long after delivery a row with no voice is listed: NEW once, then still open, then gone.
VOICE_WITHIN = timedelta(hours=24)
VOICE_KIND = "delivered_without_voice"
#: One line per delivered row whose record filed a new Word document (never a note or an exhibit copy) while a
#: drafting kind's voice was not laid out or not read: ``NOVOICE <delivered epoch> <row> <codes>``, judged by the
#: workspace's own checkout (document_deliverables/support/handed.py ``unvoiced``), as its job runner runs it. Ids and codes
#: only; nothing of the record is printed. ``VOICELISTED`` follows only when it ran: without it the reading says the
#: voice was not checked, never that no row lacked one.
NO_VOICE = (
    'r="$HOME/dev/ss-console/operator"; py="$r/runners/tasks/.venv/bin/python"; [ -x "$py" ] && '
    '(cd "$r" && PYTHONPATH="$r:$r/runners/jobs" "$py" -m document_deliverables.support.handed unvoiced "$HOME/workrunner" '
    "2>/dev/null && echo VOICELISTED); "
)
_VOICE = re.compile(r"^NOVOICE ([0-9]{1,12}) ([0-9A-Za-z_.-]{1,80}) ([0-9a-z_,]{1,200})$")
#: One line per task file: ``TASK <mtime epoch> <out|-> <file name>``. Names and times only. ``$1`` is the seat's app.
#: ``out``: answered, or its row (the id in ``pending-<stamp>-<row>[-person].md``) settled after it was left.
LIST = (
    'cd "$HOME" && for f in inbox/pending-*.md inbox/task-*.md; do [ -e "$f" ] || continue; '
    'b=$(basename "$f"); o=-; [ -e "outbox/$b" ] && o=out; '
    'r="${b#pending-*-}"; r="workrunner/${r%%[-.]*}"; '
    '{ [ "$r/.DELIVERED" -nt "$f" ] || [ "$r/closed.json" -nt "$f" ]; } && o=out; '
    'echo "TASK $(stat -c %Y "$f") $o $b"; done; '
    + NO_VOICE
    + structure.COMMAND
    + prefs.COMMAND
    + eight.COMMAND
    + "echo LISTED"
)
_LINE = re.compile(r"^TASK ([0-9]{1,12}) (out|-) ((?:pending|task)-[0-9A-Za-z_.-]{1,120}\.md)$")
_ROW = re.compile(r"^pending-[0-9TZ]+-([0-9A-Z]{26})(?:-person)?\.md$")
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


def parse_voice(text: str) -> list[dict[str, Any]]:
    """[{row, delivered, codes}] of the listing's delivered rows with no voice kept (``NOVOICE`` lines)."""
    found = (_VOICE.match(line.strip()) for line in text.strip().splitlines())
    return [{"row": m.group(2), "delivered": int(m.group(1)), "codes": m.group(3)} for m in found if m]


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
    cmd = seat_bound.bounded(shlex.join(["bash", "-c", LIST, "tasks", ws["seat_app"]]), disk.RUN_WAIT_S)
    rc, out = run(["fly", "ssh", "console", "-a", ws["app"], "-u", "ops", "--pty=false", "-C", cmd], env)
    tasks = parse(out) if rc == 0 else None
    if tasks is None:
        return None, f"the hand-work tasks on {ws['app']} could not be listed"
    voiced = "VOICELISTED" in out.split()
    held, kept = structure.parse(out), prefs.parse(out)
    return {"tasks": tasks, "no_voice": parse_voice(out), "voice_read": voiced, "structure": held or {},
            "structure_read": held is not None, "stock_gaps": structure.stock_gaps(out),
            "preferences": kept or [], "preferences_read": kept is not None,
            "eight": eight.parse(out), "read_at": now.isoformat()}, ""  # fmt: skip


def _taken_at(name: str, mtime: int) -> datetime:
    m = _TAKEN.match(name)
    if m:
        try:
            return datetime.strptime(m.group(1), "%Y%m%dT%H%M%S").replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    return datetime.fromtimestamp(mtime, tz=timezone.utc)


def task_items(
    ws: dict[str, str], reading: dict[str, Any], now: datetime, closed: set[tuple[str, str]]
) -> list[wh.Item]:
    """The items for one listing: each task waiting past its bound. ``closed``: the (seat, row) pairs SMD closed."""
    out = []
    for task in reading.get("tasks") or []:
        name = str(task.get("name") or "")
        row = _ROW.match(name)
        if task.get("answered") or (row and (ws["seat"], row.group(1)) in closed):
            continue
        pending = name.startswith("pending-")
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


def voice_items(ws: dict[str, str], reading: dict[str, Any], now: datetime) -> list[wh.Item]:
    """An item for each row delivered inside :data:`VOICE_WITHIN` whose new document had no voice kept."""
    out = []
    for got in reading.get("no_voice") or []:
        since = datetime.fromtimestamp(int(got.get("delivered") or 0), tz=timezone.utc)
        if now - since > VOICE_WITHIN:
            continue
        row, codes = str(got.get("row") or ""), str(got.get("codes") or "none")
        what = (
            f"MISS: row {row} on the ops workspace {ws['app']} delivered a new document whose record shows the "
            f"signer's voice not laid out or not read ({codes}): it may not read as the attorney's own."
        )
        todo = (
            f"Read the delivered document against the signer's own finished papers (ops {ws['slug']}, row_tools "
            "library on that row); send a corrected version if it does not read as theirs."
        )
        out.append(wh.item(ws["seat"], VOICE_KIND, f"{ws['app']}:{row}", since, what, todo))
    return out


def items(
    repo: Path,
    now: datetime,
    cache_path: Path,
    run: disk.Runner = disk._run,
    paused: frozenset[str] = frozenset(),
) -> tuple[list[wh.Item], dict[str, list[str]]]:
    """(items, gaps) over every workspace. ``paused``: the seats whose client has the Operator paused."""
    out: list[wh.Item] = []
    gaps: dict[str, list[str]] = {}
    try:
        workspaces = disk.registry(repo)
    except (OSError, ValueError) as exc:
        return [], {"ops workspaces": [f"hand-work tasks not checked: registry unreadable ({type(exc).__name__})."]}
    closed = wh.load_closed(repo / "operator" / "contracts" / wh.CLOSED_PATH.name)
    cache = disk.load_cache(cache_path)
    for ws in workspaces:
        reading, why = read_one(ws, now, run)
        if reading is not None:
            reading["structure_seen"] = structure.seen(cache.get(ws["app"]), reading["structure"], now)
            cache[ws["app"]] = reading
            if not reading.get("structure_read"):
                gaps.setdefault(ws["seat"], []).append(structure.GAP)
            if not reading.get("preferences_read"):
                gaps.setdefault(ws["seat"], []).append(prefs.GAP)
            if eight_gap := eight.gap(reading["eight"]):
                gaps.setdefault(ws["seat"], []).append(eight_gap)
            if not reading.get("voice_read"):
                gaps.setdefault(ws["seat"], []).append(
                    "delivered documents' voice not checked: the listing did not run."
                )
            # Its own bounded call, on the running Machine; none at all while the workspace's switch is off.
            stock_gap = stock.read_into(ws, now, cache, run) if ws.get("stock_keeper") else stock.off(ws, cache)
            if stock_gap:
                gaps.setdefault(ws["seat"], []).append(stock_gap)
        elif why != "stopped":
            gaps.setdefault(ws["seat"], []).append(f"hand-work tasks not checked: {why}.")
        last = cache.get(ws["app"])
        if last is not None:
            out += task_items(ws, last, now, closed) + voice_items(ws, last, now) + structure.items(ws, last, now)
            rows = prefs.items(ws, last, now) + eight.items(ws, last, now, ws["seat"] in paused)
            out += [i for i in rows if i.kind not in _ENDED or (i.seat, i.job) not in closed]
        out += stock.items(ws, cache, now)  # this hour's reading, or the last one taken
    disk.save_cache(cache_path, cache)
    return out, gaps


def check(
    repo: Path,
    now: datetime,
    out: list[wh.Item],
    gaps: dict[str, list[str]],
    paused: frozenset[str] = frozenset(),
) -> None:
    """work-health.py --machines: add this hour's waiting-task items and gaps in place."""
    if shutil.which("fly") is None:
        gaps.setdefault("ops workspaces", []).append("hand-work tasks not checked: no fly CLI on this host.")
        return
    found, found_gaps = items(repo, now, default_cache(), paused=paused)
    out[:] = eight.once(out + found)
    for seat, lines in found_gaps.items():
        gaps.setdefault(seat, []).extend(lines)


def default_cache() -> Path:
    return Path(os.environ.get("OPS_WORKSPACE_TASKS_CACHE") or Path.home() / "state" / "workspace-tasks.json")


__all__ = [
    "KIND",
    "PENDING_AFTER",
    "TAKEN_AFTER",
    "VOICE_KIND",
    "VOICE_WITHIN",
    "check",
    "items",
    "parse",
    "parse_voice",
    "read_one",
    "task_items",
    "voice_items",
]
