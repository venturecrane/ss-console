"""Each client ops workspace's requests worked by the eight components' roles (operator/document_deliverables/README.md), read by the
hourly triage in the same listing as its hand-work tasks (work_health_workspace_tasks.py, work-health.py --machines;
2026-12-24).

The workspace's own checkout prints, with no seat call (operator/document_deliverables/coordinator/record.py ``listed``):

* ``EIGHT <row> <step> <seconds since it last moved> <open|how it ended> <run|->``: one line per request, ``run`` while
  a ready-made run (a chronology's measured run) goes on;
* ``EIGHTLISTED`` last, only when it ran.

Ids and codes only. An item, with a stable key per request, NEW once and "still open" after:

* :data:`GIVEN_KIND`: a request that ended with SMD (``person:<code>``) or failed (``stopped:<code>``), or whose record
  cannot be read once it is closed, so how it ended is not known, for :data:`WITHIN` after it ended;
* :data:`STALLED_KIND`: a request still open that has not moved for :data:`UNMOVED_AFTER`. A run going counts as moving
  at the time of the listing: those take hours. A stopped Machine runs nothing, so its last listing ages into an item.
  So is one its seat holds for a reason of its own (a limit that refuses saves, a file it cannot read), at any age.

A ROUTINE (a scheduled run the seat queued, 2026-12-25) is listed the same way and ends ``closed:routine_done``, or
``closed:routine_failed`` when the seat calls it failed: nothing is said of it here. Its row is the seat's own task, which the
seat's reading lists too when it is stuck, waiting or failed: :func:`once` keeps the line here when there is one, which says
where to look, and drops the seat's for the same id. While its program runs the line is the seat's alone.

``filed`` and ``closed`` are fine. A listing without ``EIGHTLISTED`` (an older checkout, no tasks venv, a cut-off call)
is the gap :data:`GAP`, and a line that is not ids and codes is refused and counted in a gap, its words never
repeated: neither reads as "none".
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Any, Optional

from bin.lib import work_health as wh
from bin.lib import work_health_paused as paused_wh
from bin.lib.workspace_python import run_in_checkout
from document_deliverables.plumbing import AWAITING, PAUSED

GIVEN_KIND = "role_request_given_to_smd"
STALLED_KIND = "role_request_not_moving"
#: The seat's own lines about a task (work_health.job_items).
SEAT_KINDS = frozenset({"job_stuck", "job_held", "job_failed", paused_wh.KIND})
#: The one hold that is the client's own. Any other word of ``PAUSED`` is the seat's, and SMD's to mend: the rule
#: operator/document_deliverables/supervisor.py ``resume`` tells SMD by.
CLIENTS_PAUSE = "seat_paused"
RANK = 23
UNMOVED_AFTER = timedelta(hours=2)
#: How long after it ended a request given to SMD is listed, as a held or failed task is.
WITHIN = timedelta(hours=72)
UNREADABLE = "unreadable"
GAP = "requests worked by the workspace's roles not checked: the listing did not run."
#: The listing, from the workspace's checkout and tasks venv, as the structure listing runs. ``$1`` is the seat's app:
#: without it a request no agent has begun may be left out. ``document_deliverables.record`` prints its own ``EIGHTLISTED`` last.
COMMAND = run_in_checkout("record", '--seat-app "${1:-}"')
_LINE = re.compile(
    r"EIGHT ([0-9A-HJKMNP-TV-Z]{26}) ([a-z-]{1,40}) (-?[0-9]{1,12}) "
    r"(open|filed|closed(?::[a-z0-9_:.-]{1,160})?|(?:person|stopped):[a-z0-9_:.-]{1,160}) (run|-)"
)


def parse(text: str) -> Optional[dict[str, Any]]:
    """{requests: [{row, step, idle, how, run}], refused: n} from the listing, or None when it did not run.
    ``refused`` counts the lines that are not ids and codes; nothing of them is kept."""
    lines = [ln.strip() for ln in text.strip().splitlines()]
    if "EIGHTLISTED" not in lines:
        return None
    requests, refused = [], 0
    for line in lines:
        if line.split(" ", 1)[0] != "EIGHT":
            continue
        m = _LINE.fullmatch(line)
        if m is None:
            refused += 1
            continue
        row, step, idle, how, run = m.groups()
        requests.append({"row": row, "step": step, "idle": max(int(idle), 0), "how": how, "run": run == "run"})
    return {"requests": requests, "refused": refused}


def gap(reading: Optional[dict[str, Any]]) -> str:
    """What this hour's listing could not say, or ""."""
    if reading is None:
        return GAP
    n = int(reading["refused"])
    return f"{n} request line(s) of the workspace's roles not read: not ids and codes." if n else ""


def items(ws: dict[str, str], reading: dict[str, Any], now: datetime, paused: bool = False) -> list[wh.Item]:
    """An item for each request of the listing that ended with SMD, or is open and has not moved. ``paused``: the client
    has the Operator paused, so an open one, and one the pause stopped, waits on their resume."""
    read_at = wh.parse_ts(reading.get("read_at")) or now
    out = []
    for got in (reading.get("eight") or {}).get("requests") or []:
        since = read_at if got["run"] else read_at - timedelta(seconds=got["idle"])
        waited = now - since
        hold = _hold(got["how"])
        if hold == AWAITING:  # it waits on the firm, and the seat's own line says so (work_health_owed KIND_AWAITING)
            found = None
        elif hold and hold != CLIENTS_PAUSE:
            found = _held(ws, got, since, hold)
        elif hold and paused:
            found = _paused(ws, got, since)
        elif got["how"] == "open" and paused:
            found = _paused(ws, got, since) if waited >= UNMOVED_AFTER else None
        elif got["how"] == "open" or hold:  # their pause, on a seat read as not paused: it goes on at the next look
            found = _stalled(ws, got, since, waited) if waited >= UNMOVED_AFTER else None
        else:
            found = _given(ws, got, since) if waited <= WITHIN else None
        if found is not None:
            found.rank = RANK  # beside a held task: a request nobody is finishing
            out.append(found)
    return out


def _hold(how: str) -> str:
    """The word a request is held by, which supervisor.py begins again at every look, or ""."""
    word, _, code = how.partition(":")
    code = code.removeprefix("seat_error_")
    return code if word == "stopped" and code in PAUSED else ""


def _held(ws: dict[str, str], got: dict[str, Any], since: datetime, hold: str) -> wh.Item:
    """Held by the seat itself. Never "finish it": a save by hand is refused at the same place."""
    what = (
        f"MISS: request {got['row']} on the ops workspace {ws['app']} is held by its seat ({hold}): nothing is saved or "
        "sent for it until the seat allows it."
    )
    todo = (
        f"Mend the seat {ws['seat']}, not the request: its limit for saves, or the settings or stop file it could not "
        f"read, as {hold} says. Saving by hand is refused at the same place. The request goes on by itself once the "
        f"seat allows saves and the task about it in that workspace's ~/inbox (ops {ws['slug']}) is ended."
    )
    return wh.item(ws["seat"], STALLED_KIND, f"{ws['app']}:{got['row']}", since, what, todo, task=got["row"])


def _paused(ws: dict[str, str], got: dict[str, Any], since: datetime) -> wh.Item:
    what = f"Request {got['row']} on the ops workspace {ws['app']}: "
    key = f"{ws['app']}:{got['row']}"
    return paused_wh.waits(wh.item(ws["seat"], STALLED_KIND, key, since, what, "", task=got["row"]))


def once(found: list[wh.Item]) -> list[wh.Item]:
    """``found`` with one line for a task both the seat's reading and the workspace's list: the workspace's."""
    ours = {i.task for i in found if i.kind in (GIVEN_KIND, STALLED_KIND)}
    return [i for i in found if not (i.kind in SEAT_KINDS and i.task in ours)]


def _stalled(ws: dict[str, str], got: dict[str, Any], since: datetime, waited: timedelta) -> wh.Item:
    step = "before its first step" if got["step"] == "-" else f"at the step {got['step']}"
    what = (
        f"MISS: request {got['row']} on the ops workspace {ws['app']} is open and has not moved for "
        f"{int(waited.total_seconds() // 3600)} hours ({step}): it is neither filed nor closed."
    )
    todo = (
        f"Open a session on that workspace (ops {ws['slug']}): the request's record is "
        f"~/state/monitor/eight/{got['row']}, and ~/logs/monitor.log says what stopped it. Get it going again, or "
        "finish it by hand, and fix what stopped it."
    )
    return wh.item(ws["seat"], STALLED_KIND, f"{ws['app']}:{got['row']}", since, what, todo, task=got["row"])


def _given(ws: dict[str, str], got: dict[str, Any], since: datetime) -> Optional[wh.Item]:
    word, _, code = got["how"].partition(":")
    if word == "person":
        how = f"was given to SMD ({code}): the workspace's roles did not finish it"
    elif word == "stopped":
        how = f"failed ({code}): the workspace's roles did not finish it"
    elif got["step"] == UNREADABLE:
        how = "is closed and its record cannot be read, so how it ended is not known"
    else:
        return None
    what = f"MISS: request {got['row']} on the ops workspace {ws['app']} {how}."
    todo = (
        f"Open a session on that workspace (ops {ws['slug']}): a request given to SMD leaves a task in ~/inbox that "
        f"says why, and its record is ~/state/monitor/eight/{got['row']}. Finish the request if nobody has, and fix "
        "what stopped it."
    )
    return wh.item(ws["seat"], GIVEN_KIND, f"{ws['app']}:{got['row']}", since, what, todo, task=got["row"])


__all__ = ["COMMAND", "GAP", "GIVEN_KIND", "STALLED_KIND", "UNMOVED_AFTER", "WITHIN", "gap", "items", "once", "parse"]
