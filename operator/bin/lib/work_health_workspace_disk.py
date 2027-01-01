"""Each client ops workspace's home volume, read by the hourly triage
(work-health.py --machines, run by operator/ops-machine/bin/ops-triage on smd-ops).

WHY (2026-12-10). A client workspace's volume reached 94% used (8.8 GB free of
147 GB) with nothing said: session transcripts, agent checkouts and task folders
grew without bound, and a task or a hand task that runs out of disk fails. The
nightly tidy (operator/ops-machine/bin/ops-workspace-tidy, run by the workspace
sweep) clears what is safe to clear; this check is the early warning for what
it cannot. At ``FLAG_PCT`` used or more the workspace is an item, listed and
deduped like a stuck or failed task (one stable key per workspace, so it is NEW
once and "still open" after). Below it, nothing is said.

READING. ``df -Pk /home/ops`` over ``fly ssh``, only on a Machine that is
already running: the check never wakes a workspace (the miss report in
ops-triage follows the same rule). A stopped Machine writes nothing, so its
last reading still stands: readings are kept in a cache on smd-ops
(``default_cache``) and the last one is used while the Machine is stopped. A
workspace that could not be read while running is a gap in the email's footer
(and its last reading still stands), never an all-clear.

Workspaces are those in operator/ops-machine/workspaces.json; the item is filed
under the seat the workspace serves (``seat_app`` without ``hermes-``).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Optional

from bin.lib import seat_bound
from bin.lib import work_health as wh

FLAG_PCT = 85
KIND = "workspace_disk"
HOME = "/home/ops"
#: How long a fly call here waits; a command it starts on the Machine is stopped there first (seat_bound).
RUN_WAIT_S = 90

#: run(argv, env) -> (returncode, stdout). Replaced in tests.
Runner = Callable[[list[str], dict[str, str]], tuple[int, str]]


def _run(argv: list[str], env: dict[str, str]) -> tuple[int, str]:
    try:
        res = subprocess.run(  # noqa: S603 - list argv, no shell; every caller is a fly command this module builds
            argv, env=env, capture_output=True, text=True, timeout=RUN_WAIT_S, stdin=subprocess.DEVNULL
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, type(exc).__name__
    return res.returncode, res.stdout


def registry(repo: Path) -> list[dict[str, str]]:
    """[{slug, app, seat, seat_app, stock_keeper}] for every workspace in workspaces.json. ``stock_keeper`` is "on" when the
    entry carries ``workrunner.stock_keeper: true`` (the library keeper's switch), else "" (off)."""
    data = json.loads((repo / "operator" / "ops-machine" / "workspaces.json").read_text(encoding="utf-8"))
    out = []
    for slug, ws in sorted((data.get("workspaces") or {}).items()):
        app = str(ws.get("app") or "")
        if not app:
            continue
        seat_app = str(ws.get("seat_app") or "")
        seat = seat_app.removeprefix("hermes-") if seat_app.startswith("hermes-") else slug
        switches = ws.get("workrunner") if isinstance(ws.get("workrunner"), dict) else {}
        stock = "on" if switches.get("stock_keeper") is True else ""
        out.append({"slug": slug, "app": app, "seat": seat, "seat_app": seat_app, "stock_keeper": stock})
    return out


def _env_for(slug: str) -> dict[str, str]:
    """The caller's environment, with the workspace's own sweep token as
    FLY_API_TOKEN when this Machine holds one (as ops-workspace-size does)."""
    env = dict(os.environ)
    suffix = "".join(c for c in slug.upper().replace("-", "_") if c.isalnum() or c == "_")
    token = env.get(f"OPS_FLY_TOKEN__{suffix}")
    if token:
        env["FLY_API_TOKEN"] = token
    return env


def parse_df(text: str) -> Optional[dict[str, int]]:
    """{used_pct, avail_kb, size_kb} from ``df -Pk`` output, or None."""
    for line in reversed(text.strip().splitlines()):
        parts = line.split()
        if len(parts) >= 6 and parts[4].endswith("%") and parts[4][:-1].isdigit() and parts[1].isdigit():
            return {"used_pct": int(parts[4][:-1]), "avail_kb": int(parts[3]), "size_kb": int(parts[1])}
    return None


def read_one(ws: dict[str, str], now: datetime, run: Runner = _run) -> tuple[Optional[dict], str]:
    """(reading, "") from a running Machine; (None, "stopped") when none runs;
    (None, why) when it could not be read."""
    env = _env_for(ws["slug"])
    rc, out = run(["fly", "machine", "list", "-a", ws["app"], "--json"], env)
    if rc != 0:
        return None, f"could not list the Machines of {ws['app']}"
    try:
        started = any(str(m.get("state") or "") == "started" for m in json.loads(out or "[]"))
    except (ValueError, AttributeError):
        return None, f"fly machine list -a {ws['app']} did not print a Machine list"
    if not started:
        return None, "stopped"
    df = seat_bound.bounded(f"df -Pk {HOME}", RUN_WAIT_S)  # stopped on the Machine before _run stops waiting
    rc, out = run(["fly", "ssh", "console", "-a", ws["app"], "-u", "ops", "--pty=false", "-C", df], env)
    reading = parse_df(out) if rc == 0 else None
    if reading is None:
        return None, f"df on {ws['app']} gave no reading"
    return {**reading, "read_at": now.isoformat()}, ""


def load_cache(path: Path) -> dict[str, dict]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save_cache(path: Path, cache: dict[str, dict]) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(cache, indent=1, sort_keys=True), encoding="utf-8")
        tmp.replace(path)
    except OSError:
        pass


def disk_item(ws: dict[str, str], reading: dict[str, Any], now: datetime) -> Optional[wh.Item]:
    """The item for one reading, or None below ``FLAG_PCT``."""
    pct = int(reading.get("used_pct", 0))
    if pct < FLAG_PCT:
        return None
    free_gb = int(reading.get("avail_kb", 0)) / 1048576
    size_gb = int(reading.get("size_kb", 0)) / 1048576
    read_at = wh.parse_ts(reading.get("read_at")) or now
    return wh.item(
        ws["seat"],
        KIND,
        ws["app"],
        read_at,
        f"The ops workspace {ws['app']} has its home volume {pct}% full ({free_gb:.1f} GB free of {size_gb:.0f} GB); "
        "a task or hand finish that runs out of disk fails.",
        "Read ~/logs/workspace-tidy.log on that workspace for what the nightly tidy cleared, then see what is "
        "left (du -sh ~/* ~/.claude/projects). Never clear the text and data the tidy keeps, ~/outbox, ~/inbox or ~/cases. "
        "If what is left is kept work, the volume needs extending, which is spend.",
    )


def items(
    repo: Path, now: datetime, cache_path: Path, run: Runner = _run
) -> tuple[list[wh.Item], dict[str, list[str]]]:
    """(items, gaps) over every workspace."""
    out: list[wh.Item] = []
    gaps: dict[str, list[str]] = {}
    try:
        workspaces = registry(repo)
    except (OSError, ValueError) as exc:
        return [], {"ops workspaces": [f"workspace disk not checked: registry unreadable ({type(exc).__name__})."]}
    cache = load_cache(cache_path)
    for ws in workspaces:
        reading, why = read_one(ws, now, run)
        if reading is not None:
            cache[ws["app"]] = reading
        elif why != "stopped":
            # The last reading still stands (an item stays open, not NEW again
            # next hour); the footer says this hour could not read it.
            gaps.setdefault(ws["seat"], []).append(f"workspace disk not checked: {why}.")
        last = cache.get(ws["app"])
        if last is None:
            continue
        it = disk_item(ws, last, now)
        if it is not None:
            out.append(it)
    save_cache(cache_path, cache)
    return out, gaps


def check(repo: Path, now: datetime, out: list[wh.Item], gaps: dict[str, list[str]]) -> None:
    """work-health.py --machines: add this hour's disk items and gaps in place."""
    if shutil.which("fly") is None:
        gaps.setdefault("ops workspaces", []).append("workspace disk not checked: no fly CLI on this host.")
        return
    disk_items, disk_gaps = items(repo, now, default_cache())
    out += disk_items
    for seat, lines in disk_gaps.items():
        gaps.setdefault(seat, []).extend(lines)


def default_cache() -> Path:
    return Path(os.environ.get("OPS_WORKSPACE_DISK_CACHE") or Path.home() / "state" / "workspace-disk.json")


__all__ = ["FLAG_PCT", "KIND", "check", "disk_item", "items", "parse_df", "read_one", "registry"]
