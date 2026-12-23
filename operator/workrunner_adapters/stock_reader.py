"""The library keeper's reader pass: the firm's finished Word papers read ahead of any request, each judged by one
agent run as finished or not, whose, and of what kind in the firm's own words (2026-12-22).

OFF unless this workspace's workspaces.json entry names its caps:

    "workrunner": {"stock_reader": {"first_fill_max_usd": N, "daily_max_usd": M}}

Absent, zero or unreadable is off: it never launches. ``first_fill_max_usd`` is a lifetime total kept in the
keeper's ``reader.json``; ``daily_max_usd`` resets by UTC date. A pass runs only when nothing else runs on the
workspace (no lead, no work-runner job: :func:`others_running`), and yields if a lead starts under it.

A pass gathers at most :data:`MAX_CANDIDATES` papers not judged before (a verdict is cached per file id and
version, so a pass resumes where the last stopped), pulls each through the seat into ``library-keeper/
candidates/`` (deleted at the pass's end and at the next start), and gives their extracts (library_find.extract)
to ONE agent run, launched as a lead is (bin/ops-monitor ``launch``): the ops claude shim, ``-p``, the client's
metered API key (bin/claude, Consumer Terms s.3 item 7), ``--max-budget-usd`` what is left of both caps, the model
``stock:reader`` (packs/law_ca/documents/models.toml). The agent answers with ``stock_keeper keep`` and
``stock_keeper not``; code makes every write (library_find.keep: the exact checks, the caps, the seat's stock
verb), recorded with ``by: reader``. What the run spent is its JSON result's ``total_cost_usd``, or all it was
given when that cannot be read (as bin/ops-monitor counts a lead it cannot read).

Lines for the hourly triage: ``STOCKREADER off``, ``STOCKREADER skipped others_running``, ``STOCKREADER capped
<spent> <left-to-judge>``, ``STOCKREADER none`` (nothing left to judge), ``STOCKREADER ran <judged> <kept>
<spent>``, ``STOCKREADER limit <wall|yielded>``.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from workrunner_adapters import library_find as F
from workrunner_adapters import stock_keeper_state as S

SWITCH = "stock_reader"
STATE = "reader.json"
#: The most papers one pass gives the reader.
MAX_CANDIDATES = 60
#: The wall-clock limit on one reader run.
WALL_S = 1800
WATCH_EVERY_S = 10
MODEL_KEY = "stock:reader"
BRIEF = Path(__file__).resolve().parents[1] / "ops-machine" / "finisher" / "stock-brief.md"


def caps(repo: Path, seat_app: str) -> tuple[float, float] | None:
    """(first-fill cap, daily cap) in dollars, or None: off."""
    try:
        doc = json.loads((repo / "operator" / "ops-machine" / "workspaces.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    for entry in (doc.get("workspaces") or {}).values():
        if isinstance(entry, dict) and entry.get("seat_app") == seat_app:
            got = (entry.get("workrunner") or {}).get(SWITCH)
            if not isinstance(got, dict):
                return None
            try:
                first, daily = float(got.get("first_fill_max_usd") or 0), float(got.get("daily_max_usd") or 0)
            except (TypeError, ValueError):
                return None
            return (first, daily) if first > 0 and daily > 0 else None
    return None


def state(keeper: Path, now: float) -> dict[str, Any]:
    got = S.read_json(keeper / STATE, {})
    day = time.strftime("%Y-%m-%d", time.gmtime(now))
    if got.get("day") != day:
        got = {**got, "day": day, "day_usd": 0.0}
    return {"lifetime_usd": float(got.get("lifetime_usd") or 0), "judged": dict(got.get("judged") or {}), **got}


def left(st: dict[str, Any], limits: tuple[float, float]) -> float:
    return max(0.0, min(limits[0] - float(st["lifetime_usd"]), limits[1] - float(st.get("day_usd") or 0)))


def lead_alive(home: Path = Path.home()) -> bool:
    """A lead runs: one of bin/ops-monitor's lead pid files names a live process."""
    for pid_file in (home / "state" / "monitor").glob("lead-*/pid"):
        try:
            os.kill(int(pid_file.read_text().split()[0]), 0)
            return True
        except (OSError, ValueError, IndexError):
            continue
    return False


def others_running(home: Path = Path.home(), ps: Callable[[], str] | None = None) -> bool:
    """A lead runs, or a work-runner job does, or the processes cannot be listed (never read as "nothing runs")."""
    if lead_alive(home):
        return True
    try:
        listing = ps() if ps else subprocess.run(["ps", "-axww", "-o", "args="], capture_output=True, text=True,
                                                 check=False, timeout=10).stdout  # fmt: skip
    except (OSError, subprocess.SubprocessError):
        return True
    return not listing or "ops-workrunner-run" in listing


def _tag(c: dict[str, Any]) -> str:
    return f"{c['id']}|{c.get('versionId') or ''}"


def gather(seat: Any, seat_stock: Any, keeper: Path, st: dict[str, Any]) -> tuple[dict[str, dict[str, Any]], int, str]:
    """(the candidates pulled, how many are left to judge in all, '' or why none)."""
    held, _c, _s, why = F._held(seat_stock, keeper)
    if why:
        return {}, 0, why
    judged = {t.split("|", 1)[0] for t in st["judged"]}
    rows, why = F.candidates(keeper, held | judged, None, limit=10**6)
    if why:
        return {}, 0, why
    dest, got, at = keeper / F.CANDIDATES, {}, 0
    while not got and at < len(rows):  # a chunk the seat gave nothing of is passed over, so the pass reads on
        chunk, at = rows[at : at + MAX_CANDIDATES], at + MAX_CANDIDATES
        got = F.pull(seat, chunk, dest)
        unread = [r for r in chunk if str(r["id"]) not in got]
        if unread:  # passed over at this version: a changed file is read again
            with F._kept_lock(keeper):
                now = state(keeper, time.time())
                now["judged"].update({_tag(r): "unread" for r in unread})
                S.write_json(keeper / STATE, now)
    F.save_found(dest, got)
    return got, len(rows), ""


def dry(workrunner: Path) -> str:
    """Counts only, from what the keeper holds: no seat call, no model call."""
    keeper = S.home(workrunner)
    st = state(keeper, time.time())
    judged = {t.split("|", 1)[0] for t in st["judged"]}
    rows, why = F.candidates(keeper, judged, None, limit=10**6)
    if why:
        return f"STOCKREADER dry {why}"
    n = len(rows)
    return (f"STOCKREADER dry candidates {n} extract_bytes_max {n * F.EXTRACT_MAX_BYTES} "
            f"per_candidate_paragraphs {F.HEAD + F.TAIL} passes {-(-n // MAX_CANDIDATES)}")  # fmt: skip


def message(keeper: Path, workrunner: Path, seat_app: str, got: dict[str, dict[str, Any]]) -> str:
    """The reader's one message: the brief, the kinds the library holds, and every candidate's extract."""
    verb = f"{sys.executable} -m workrunner_adapters.stock_keeper"
    kinds = "\n".join(f"- {k}{f': {d}' if d else ''}" for k, d in F.held_kinds(keeper))
    papers = "\n".join(F.show(c) for c in got.values())
    return (f"{BRIEF.read_text(encoding='utf-8')}\n\nTHE VERBS (run from {Path(__file__).resolve().parents[1]}):\n"
            f"  {verb} keep {workrunner} --seat-app {seat_app} --id <id> --attorney \"<roster name>\" "
            f"--kind \"<kind>\" [--describe \"<one line>\"] --why \"<one line>\"\n"
            f"  {verb} not {workrunner} --id <id> --why \"<one line>\"\n\n"
            f"THE KINDS THE LIBRARY HOLDS:\n{kinds}\n\nTHE PAPERS:\n{papers}")  # fmt: skip


def command(msg: str, budget: float, repo: Path) -> list[str]:
    """The reader's launch line: as bin/ops-monitor launches a lead, on the client's key through the shim."""
    from packs.law_ca.documents import models

    fin = repo / "operator" / "ops-machine" / "finisher"
    return [os.environ.get("OPS_JOB", "/opt/ops/bin/ops-job"), os.environ.get("OPS_CLAUDE_SHIM", "/opt/ops/bin/claude"),
            "-p", msg, "--model", models.of(MODEL_KEY), "--settings", str(fin / "lead-settings.json"),
            "--max-budget-usd", f"{budget:.2f}", "--permission-mode", "auto", "--output-format", "json"]  # fmt: skip


def launch(argv: list[str], repo: Path, home: Path = Path.home()) -> tuple[float | None, str]:
    """(what the run spent, or None unread; '' or the limit that stopped it). It yields to a lead that starts."""
    env = {k: v for k, v in os.environ.items() if k not in ("OPS_HAND_WORK", "FLY_API_TOKEN")}
    proc = subprocess.Popen(  # noqa: S603 - the reader's own fixed argv, no shell, as bin/ops-monitor launches a lead
        argv, cwd=repo, env=env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
        start_new_session=True,
    )  # fmt: skip
    begun, stop = time.monotonic(), ""
    while proc.poll() is None:
        if time.monotonic() - begun > WALL_S:
            stop = "wall"
        elif lead_alive(home):
            stop = "yielded"
        if stop:
            os.killpg(proc.pid, signal.SIGTERM)
            break
        time.sleep(WATCH_EVERY_S)
    out = proc.communicate(timeout=60)[0] if proc.stdout else b""
    try:
        cost = json.loads(out.decode("utf-8", "replace").strip().splitlines()[-1]).get("total_cost_usd")
        return (float(cost) if cost is not None else None), stop
    except (ValueError, IndexError, AttributeError, TypeError):
        return None, stop


def run(workrunner: Path, seat_app: str, repo: Path, seat: Any = None, seat_stock: Any = None,
        launcher: Callable[[list[str], Path], tuple[float | None, str]] | None = None, now: float | None = None,
        running: Callable[[], bool] = others_running) -> str:  # fmt: skip
    """One reader pass (module doc): its triage line."""
    limits = caps(repo, seat_app)
    if limits is None:
        return "STOCKREADER off"
    keeper, at = S.home(workrunner), time.time() if now is None else now
    F.drop(keeper / F.CANDIDATES)  # a killed pass's papers
    if running():
        return "STOCKREADER skipped others_running"
    st = state(keeper, at)
    budget = left(st, limits)
    if seat is None:
        from workrunner_adapters.seat_calls import RealSeat
        from workrunner_adapters.seat_stock import StockSeat

        seat = RealSeat(seat_app, repo, log=lambda _m: None)
        seat_stock = StockSeat(seat)
    if budget <= 0:
        judged = {t.split("|", 1)[0] for t in st["judged"]}
        return f"STOCKREADER capped {st['lifetime_usd']:.2f} {len(F.candidates(keeper, judged, None, 10**6)[0])}"
    try:
        got, _total, why = gather(seat, seat_stock, keeper, st)
        if why or not got:
            return f"STOCKREADER none {why}".strip()
        argv = command(message(keeper, workrunner, seat_app, got), budget, repo)
        spent, stop = (launcher or launch)(argv, repo)
        cost = budget if spent is None else spent
        st = state(keeper, at)  # the verbs wrote verdicts while it ran
        st["lifetime_usd"], st["day_usd"] = st["lifetime_usd"] + cost, float(st.get("day_usd") or 0) + cost
        S.write_json(keeper / STATE, st)
        judged = sum(1 for c in got.values() if _tag(c) in st["judged"])
        kept = sum(1 for c in got.values() if str(st["judged"].get(_tag(c), "")).startswith("kept"))
        return f"STOCKREADER limit {stop}" if stop else f"STOCKREADER ran {judged} {kept} {cost:.2f}"
    finally:
        F.drop(keeper / F.CANDIDATES)


def remember(workrunner: Path, line: str) -> None:
    """The pass's ending, for the hourly triage (``stock_keeper health``): kept only when the reader is on."""
    if line == "STOCKREADER off":
        return
    keeper = S.home(workrunner)
    with F._kept_lock(keeper):
        S.write_json(keeper / STATE, {**state(keeper, time.time()), "last": line})


def verdict(workrunner: Path, fid: str, said: str) -> None:
    """A candidate's verdict, cached per file id and version so a later pass does not read it again."""
    keeper = S.home(workrunner)
    cand = F.found(keeper / F.CANDIDATES).get(fid)
    if cand is None:
        return
    with F._kept_lock(keeper):
        st = state(keeper, time.time())
        st["judged"][_tag(cand)] = said
        S.write_json(keeper / STATE, st)


def keep(workrunner: Path, seat_app: str, fid: str, attorney: str, kind: str, why: str, describe: str,
         seat_stock: Any = None) -> str:  # fmt: skip
    """The reader's keep: only a candidate of this pass, checked and written by code (library_find.keep)."""
    keeper = S.home(workrunner)
    cand = F.found(keeper / F.CANDIDATES).get(fid)
    if cand is None:
        return "refused not_a_candidate"
    if seat_stock is None:
        from workrunner_adapters.seat_calls import RealSeat
        from workrunner_adapters.seat_stock import StockSeat

        seat_stock = StockSeat(RealSeat(seat_app, Path(os.environ.get("OPS_REPO") or "."), log=lambda _m: None))
    said = F.keep(seat_stock, keeper, cand, attorney, kind, why, "reader", describe)
    if said.startswith("seat_behind"):
        print(f"STOCKSEATBEHIND {said.split()[1]}")
    else:
        verdict(workrunner, fid, said)  # a seat behind is judged again once it takes the release
    return said


def cli(args: Any, repo: Path) -> int:
    """``stock_keeper reader | reader-dry | keep | not`` (stock_keeper.READER_CMDS)."""
    if args.cmd == "reader-dry":
        print(dry(args.workrunner))
    elif args.cmd == "reader":
        line = run(args.workrunner, args.seat_app, repo)
        remember(args.workrunner, line)
        print(line)
    elif args.cmd == "not":
        verdict(args.workrunner, args.id, "not")
        print("STOCKREADER not")
    else:
        print(
            f"EXAMPLE {keep(args.workrunner, args.seat_app, args.id, args.attorney, args.kind, args.why, args.describe)}"
        )
    return 0


__all__ = [
    "MAX_CANDIDATES",
    "SWITCH",
    "WALL_S",
    "caps",
    "cli",
    "command",
    "dry",
    "keep",
    "lead_alive",
    "remember",
    "others_running",
    "run",
    "verdict",
]
