"""Each client ops workspace's library keeper, read by the hourly triage beside its hand-work tasks
(work_health_workspace_tasks.py, work-health.py --machines; 2026-12-21).

The keeper (operator/document_deliverables/support/stock_keeper.py) keeps the firm's Document Library stocked with each
roster attorney's own finished papers, and every pass judges again the examples the library holds. Its
``health`` prints, with no seat call and from the workspace's own checkout:

* ``STOCKRUN <epoch of the last complete pass or 0> <code>`` (``off`` when its switch is off);
* ``STOCKBAD <kind> <file id> <code>``: a held example judged the Operator's own paper;
* ``STOCKUNCHECKED <count>``: the held examples it could not check (no matter known for them);
* ``STOCKUNLISTED <count>``: the matters whose listing kept failing, given up for the pass;
* ``STOCKUNRULED <slot> <reason>``: a library slot the keeper has no rule for, each with the reason its code
  gives (``firmbase/hunt_rules.UNRULED``; a slot with none is a failing test, never a line);
* ``STOCKSEATBEHIND <kind>``: a kind the seat's own image did not know yet, so its papers wait for its release;
* ``STOCKREADER <ending>``: the reader pass's last ending (stock_reader.py; absent while it is off);
* ``STOCKKINDS <kinds> <with examples> <signatures not judged>``: the count of the kinds the firm files
  (stock_sample.py);
* ``STOCKKIND new <count>``: how many kinds the firm's papers named this day (their keys, which a reader coined,
  stay in the keeper's report file and never reach this line);
* ``STOCKLISTED`` last, only when it ran.

READING. Its own bounded call (``disk.RUN_WAIT_S``), never inside the task listing's, only on a Machine that is
running, and only for a workspace whose switch is on in the triage's own workspaces.json (``disk.registry``,
``stock_keeper``): off, no call is made and no gap is said, and its cached reading is dropped. Items:

* each ``STOCKBAD``: the library holds a paper the Operator wrote as an attorney's own example;
* ``STOCKRUN ... submit_defect``: the library refused the keeper's own request by its shape, a defect in our
  code (each such file version is sent at most twice, then held out);
* ``STOCKRUN ... no_record``: the seat has no write record yet, so the keeper cannot tell the Operator's files
  apart from the firm's by it (one item per workspace, standing while the code stands);
* a keeper switched on whose last complete pass, or the first hour it was seen switched on, is older than
  :data:`STALE_AFTER`: it has not completed a pass.

``STOCKUNCHECKED``, ``STOCKUNLISTED``, ``STOCKUNRULED`` and ``STOCKSEATBEHIND`` are information, never items:
kept on the reading (``unchecked``, ``unlisted``, ``unruled`` as {slot: reason}, ``behind``), in the triage's cache.

A reading without ``STOCKLISTED`` (an older checkout with no keeper, no jobs venv, a cut-off call) is the gap
"library keeper not checked", never clean. When no reading was taken this hour the last one stands, from the
triage's cache, so a bad example stays flagged.
"""

from __future__ import annotations

import re
import shlex
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from bin.lib import seat_bound
from bin.lib import work_health as wh
from bin.lib import work_health_workspace_disk as disk

BAD_KIND = "library_example_operator_written"
DEFECT_KIND = "library_keeper_request_defect"
NO_RECORD_KIND = "library_keeper_no_record"
STALE_KIND = "library_keeper_stalled"
RANK = 24
STALE_AFTER = timedelta(hours=48)
_RUN = re.compile(r"^STOCKRUN ([0-9]{1,12}) ([a-z0-9_.]{1,80})$")
_UNCHECKED = re.compile(r"^STOCK(UNCHECKED|UNLISTED) ([0-9]{1,6})$")
_BAD = re.compile(r"^STOCKBAD ([a-z0-9_.]{1,80}) ([0-9A-Za-z_.:-]{1,80}) ([a-z0-9_.]{1,80})$")
_UNRULED = re.compile(r"^STOCKUNRULED ([a-z0-9_.]{1,80}) ([a-z0-9_.]{1,80})$")
_BEHIND = re.compile(r"^STOCKSEATBEHIND ([a-z0-9_.]{1,80})$")
_KIND = re.compile(r"^STOCKKIND new ([0-9]{1,4})$")
_READER = re.compile(r"^STOCKREADER ([a-z0-9_. ]{1,200})$")
_KINDS = re.compile(r"^STOCKKINDS ([0-9]{1,6}) ([0-9]{1,6}) ([0-9]{1,8})$")


def command(seat_app: str) -> str:
    """The health reading, from the workspace's checkout and jobs venv, as the voice listing runs."""
    return (
        'r="$HOME/dev/ss-console/operator"; py="$r/runners/tasks/.venv/bin/python"; [ -x "$py" ] && '
        '(cd "$r" && PYTHONPATH="$r:$r/runners/jobs" "$py" -m document_deliverables.support.stock_keeper health '
        f'"$HOME/workrunner" --seat-app {shlex.quote(seat_app)} 2>/dev/null); echo STOCKEND'
    )


def parse(text: str) -> Optional[dict[str, Any]]:
    """{epoch, code, bad: [{kind, file_id, code}], unchecked, unlisted, unruled, behind}, or None when the reading did not finish (no ``STOCKLISTED``).
    A ``STOCKBAD`` line of any other shape is kept, as unknown, never dropped."""
    lines = [ln.strip() for ln in text.strip().splitlines()]
    if "STOCKLISTED" not in lines:
        return None
    out: dict[str, Any] = {
        "epoch": 0, "code": "unknown", "bad": [], "unchecked": 0, "unlisted": 0, "unruled": {}, "behind": [],
        "new_kinds": 0, "reader": "", "kinds": None,
    }  # fmt: skip
    for line in lines:
        if reader := _READER.match(line):
            out["reader"] = reader.group(1)
        if count := _KINDS.match(line):
            out["kinds"] = {"kinds": int(count.group(1)), "with_examples": int(count.group(2)),
                            "unjudged_signatures": int(count.group(3))}  # fmt: skip
        if kind := _KIND.match(line):
            out["new_kinds"] = int(kind.group(1))
        run, bad, unchecked = _RUN.match(line), _BAD.match(line), _UNCHECKED.match(line)
        unruled, behind = _UNRULED.match(line), _BEHIND.match(line)
        if unruled:
            out["unruled"][unruled.group(1)] = unruled.group(2)
        elif behind:
            out["behind"].append(behind.group(1))
        elif unchecked:
            out[unchecked.group(1).lower()] = int(unchecked.group(2))
        elif run:
            out["epoch"], out["code"] = int(run.group(1)), run.group(2)
        elif bad:
            out["bad"].append({"kind": bad.group(1), "file_id": bad.group(2), "code": bad.group(3)})
        elif line.startswith("STOCKBAD"):
            out["bad"].append({"kind": "unknown", "file_id": "unknown", "code": "unknown"})
    return out


def read_into(ws: dict[str, str], now: datetime, cache: dict[str, Any], run: disk.Runner) -> str:
    """This hour's reading into ``cache`` (its key ``<app>#stock``), the first hour seen switched on kept; the
    gap's words when it could not be taken, else ""."""
    cmd = seat_bound.bounded(shlex.join(["bash", "-c", command(f"hermes-{ws['seat']}")]), disk.RUN_WAIT_S)
    rc, out = run(
        ["fly", "ssh", "console", "-a", ws["app"], "-u", "ops", "--pty=false", "-C", cmd], disk._env_for(ws["slug"])
    )
    reading = parse(out) if rc == 0 else None
    if reading is None:
        return "library keeper not checked: its health reading did not finish (an older checkout, or no jobs venv)."
    key = f"{ws['app']}#stock"
    last = cache.get(key) or {}
    on_since = last.get("on_since") if reading["code"] != "off" else None
    reading.update(
        read_at=now.isoformat(), on_since=on_since or (now.isoformat() if reading["code"] != "off" else None)
    )
    reading["seen"] = {
        b["file_id"]: (last.get("seen") or {}).get(b["file_id"]) or now.isoformat() for b in reading["bad"]
    }
    cache[key] = reading
    return ""


def off(ws: dict[str, str], cache: dict[str, Any]) -> str:
    """The workspace's switch is off: no reading, no gap, and no reading of an earlier switched-on time kept."""
    cache.pop(f"{ws['app']}#stock", None)
    return ""


_CODE_ITEMS = {
    "submit_defect": (
        DEFECT_KIND,
        "MISS: the library keeper on the ops workspace {app} sent a paper the library refused by the request's own "
        "shape: a defect in the keeper's code, and that paper is not stocked.",
        'Read its counts (ops {slug}; finisher.md, "The library keeper") for submit_ codes, fix the request, and '
        "let the next pass send it again.",
    ),
    "no_record": (
        NO_RECORD_KIND,
        "MISS: the library keeper cannot tell the Operator's files apart on this seat ({app}): the seat has no "
        "write record yet, so files before one are judged by their owner alone.",
        "Nothing to stock by hand: the record starts with the Operator's next filing. Check the keeper's dry run "
        "(ops {slug}) if this stands after one.",
    ),
}


def _code_item(ws: dict[str, str], reading: dict[str, Any]) -> list[wh.Item]:
    got = _CODE_ITEMS.get(str(reading.get("code")))
    if got is None:
        return []
    kind, what, todo = got
    since = datetime.fromtimestamp(int(reading.get("epoch") or 0), tz=timezone.utc)
    item = wh.item(ws["seat"], kind, ws["app"], since, what.format(**ws), todo.format(**ws))
    item.rank = RANK
    return [item]


def _when(value: Any, default: datetime) -> datetime:
    try:
        return datetime.fromisoformat(str(value))
    except ValueError:
        return default


def items(ws: dict[str, str], cache: dict[str, Any], now: datetime) -> list[wh.Item]:
    """The items of the workspace's last reading (this hour's, or the last one taken)."""
    reading = cache.get(f"{ws['app']}#stock")
    if not isinstance(reading, dict):
        return []
    out = []
    for bad in reading.get("bad") or []:
        fid, kind, code = str(bad.get("file_id")), str(bad.get("kind")), str(bad.get("code"))
        what = (
            f"MISS: the Document Library behind the ops workspace {ws['app']} holds a {kind} example (file {fid}) "
            f"judged the Operator's own paper ({code}): drafts of that kind would follow our words as the attorney's."
        )
        todo = (
            'Retire it from the library (docs/runbooks/operator/finisher.md, "The library keeper", with '
            "library_retire), then let the keeper's next pass stock a firm final in its place."
        )
        since = _when((reading.get("seen") or {}).get(fid), now)
        item = wh.item(ws["seat"], BAD_KIND, f"{ws['app']}:{fid}", since, what, todo)
        item.rank = RANK
        out.append(item)
    out += _code_item(ws, reading)
    if reading.get("code") not in (None, "off"):
        done = datetime.fromtimestamp(int(reading.get("epoch") or 0), tz=timezone.utc)
        since = max(done, _when(reading.get("on_since"), now))
        if now - since > STALE_AFTER:
            what = (
                f"MISS: the library keeper on the ops workspace {ws['app']} has not completed a pass in "
                f"{int((now - since).total_seconds() // 3600)} hours ({reading.get('code')}): the firm's newest "
                "finished papers are not reaching its Document Library."
            )
            todo = f'Read its state (ops {ws["slug"]}; finisher.md, "The library keeper") and run `dry` there.'
            out.append(wh.item(ws["seat"], STALE_KIND, ws["app"], since, what, todo))
    return out


__all__ = [
    "BAD_KIND",
    "DEFECT_KIND",
    "NO_RECORD_KIND",
    "STALE_AFTER",
    "STALE_KIND",
    "command",
    "items",
    "off",
    "parse",
    "read_into",
]
