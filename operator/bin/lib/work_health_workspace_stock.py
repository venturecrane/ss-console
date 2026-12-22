"""Each client ops workspace's library keeper, read by the hourly triage beside its hand-work tasks
(work_health_workspace_tasks.py, work-health.py --machines; 2026-12-21).

The keeper (operator/workrunner_adapters/stock_keeper.py) keeps the firm's Document Library stocked with each
roster attorney's own finished papers, and every pass judges again the examples the library holds. Its
``health`` prints, with no seat call and from the workspace's own checkout:

* ``STOCKRUN <epoch of the last complete pass or 0> <code>`` (``off`` when its switch is off);
* ``STOCKBAD <kind> <file id> <code>``: a held example judged the Operator's own paper;
* ``STOCKUNCHECKED <count>``: the held examples it could not check (no matter known for them);
* ``STOCKUNLISTED <count>``: the matters whose listing kept failing, given up for the pass;
* ``STOCKLISTED`` last, only when it ran.

READING. Its own bounded call (``disk.RUN_WAIT_S``), never inside the task listing's, only on a Machine that is
running. Items:

* each ``STOCKBAD``: the library holds a paper the Operator wrote as an attorney's own example;
* a keeper switched on whose last complete pass, or the first hour it was seen switched on, is older than
  :data:`STALE_AFTER`: it has not completed a pass.

``STOCKUNCHECKED`` and ``STOCKUNLISTED`` are information, never items: kept on the reading (``unchecked``,
``unlisted``), in the triage's cache.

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
STALE_KIND = "library_keeper_stalled"
RANK = 24
STALE_AFTER = timedelta(hours=48)
_RUN = re.compile(r"^STOCKRUN ([0-9]{1,12}) ([a-z0-9_.]{1,80})$")
_UNCHECKED = re.compile(r"^STOCK(UNCHECKED|UNLISTED) ([0-9]{1,6})$")
_BAD = re.compile(r"^STOCKBAD ([a-z0-9_.]{1,80}) ([0-9A-Za-z_.:-]{1,80}) ([a-z0-9_.]{1,80})$")


def command(seat_app: str) -> str:
    """The health reading, from the workspace's checkout and jobs venv, as the voice listing runs."""
    return (
        'r="$HOME/dev/ss-console/operator"; py="$r/runners/jobs/.venv/bin/python"; [ -x "$py" ] && '
        '(cd "$r" && PYTHONPATH="$r:$r/runners/jobs" "$py" -m workrunner_adapters.stock_keeper health '
        f'"$HOME/workrunner" --seat-app {shlex.quote(seat_app)} 2>/dev/null); echo STOCKEND'
    )


def parse(text: str) -> Optional[dict[str, Any]]:
    """{epoch, code, bad: [{kind, file_id, code}], unchecked, unlisted}, or None when the reading did not finish (no ``STOCKLISTED``).
    A ``STOCKBAD`` line of any other shape is kept, as unknown, never dropped."""
    lines = [ln.strip() for ln in text.strip().splitlines()]
    if "STOCKLISTED" not in lines:
        return None
    out: dict[str, Any] = {"epoch": 0, "code": "unknown", "bad": [], "unchecked": 0, "unlisted": 0}
    for line in lines:
        run, bad, unchecked = _RUN.match(line), _BAD.match(line), _UNCHECKED.match(line)
        if unchecked:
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


__all__ = ["BAD_KIND", "STALE_AFTER", "STALE_KIND", "command", "items", "parse", "read_into"]
