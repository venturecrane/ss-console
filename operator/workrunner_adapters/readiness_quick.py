"""The readiness sweep's QUICK PASS (readiness_sweep.py ``--quick``): one replay per kind, several kinds at once.

    python -m workrunner_adapters.readiness_sweep --firm <slug> --out <dir> --quick [--parallel 4]

Each switched-on kind (or each of ``--kinds``) replays one request: its newest replayable one (``quick_pick``:
a request with saved answers first, then the seat's kept envelopes, then a ledger row of a lane whose envelope
a replay rebuilds), through the same replay, snapshot and gates as the wide run. Each kind runs in a CHILD
PROCESS of its own (no module state is shared between kinds: a replay's wall and pause are set in its own
process, readiness_replay ``replay_wall``), at most ``--parallel`` at once, and ``<out>/readiness.json`` is
rewritten whole as each kind ends, so what has finished is readable while the rest run. A kind whose child
crashes is recorded ``crashed`` (its exception's class and where, never its message) and the others go on.
Kinds not begun by the sweep's total wall are recorded ``not_run:sweep_wall``.
"""

from __future__ import annotations

import json
import multiprocessing
import os
import time
import traceback
from multiprocessing.connection import wait
from pathlib import Path
from typing import Any

from workrunner_adapters import readiness_gates as gates
from workrunner_adapters import readiness_sweep as sweep
from workrunner_adapters.readiness_bound import DEFAULT_TIMEOUT_S, DEFAULT_TOTAL_WALL_S, LIVE, TERM, install_cleanup
from workrunner_adapters.readiness_bound import say, write_report
from workrunner_adapters.readiness_finder import SOURCES, Saved
from workrunner_adapters.readiness_snapshot import SnapConfig

EMPTY: dict[str, Any] = {"counts": {}, "by_source": {}, "stopped_by_code": {}, "crashed_by": {},
                         "saved_cursor_by_state": {}, "replays": []}  # fmt: skip


def replayable(s: Saved) -> bool:
    """A request a replay can run: anything but a ledger row of a lane whose envelope is never rebuilt."""
    return s.source != "seat_ledger" or s.lane in sweep.rebuilt_lanes()


def quick_pick(requests: list[Saved], kind: str) -> list[Saved]:
    """A kind's one request for the quick pass: its newest replayable one, saved answers first (SOURCES)."""
    mine = [s for s in requests if s.kind == kind and replayable(s)]
    order = {source: n for n, source in enumerate(SOURCES)}
    mine.sort(key=lambda s: s.job_id, reverse=True)  # ids sort by time: the newest first among equals
    mine.sort(key=lambda s: (order.get(s.source, len(order)), -s.mtime))
    return mine[:1]


def quick_kind(kind: str, head: dict[str, Any], picks: list[Saved], p: sweep.Prepared, seat: Any, out: Path,
               timeout_s: float, snaps: SnapConfig | None, fallback: bool = False) -> dict[str, Any]:  # fmt: skip
    """One kind of the quick pass, in its own process: its replay and its gates, as the wide run's entry."""
    swept = sweep.sweep_kind(kind, picks, out, seat, timeout_s, p.lane_data, p.deadline, None, snaps, fallback)
    return sweep.kind_entry(kind, head, swept, p, seat, out)


def _kind_child(args: tuple[Any, ...], result: Path) -> None:
    """A kind's child: its own session (its replay children go with it when it is stopped), its own result."""
    os.setsid()
    LIVE.clear()  # the parent's children are not this child's to kill
    TERM.clear()
    install_cleanup()
    try:
        got = quick_kind(*args)
    except BaseException as exc:  # noqa: BLE001 - a kind's own crash is its result, never the sweep's end
        frames = traceback.extract_tb(exc.__traceback__)
        where = f"{Path(frames[-1].filename).name}:{frames[-1].lineno} {frames[-1].name}" if frames else "unknown"
        got = {"crash": {"exception": type(exc).__name__, "first_frame": where}}
    tmp = result.with_name(f".{result.name}.tmp")
    tmp.write_text(json.dumps(got, default=str), encoding="utf-8")
    os.replace(tmp, result)


def _ended(head: dict[str, Any], result: Path, exitcode: int | None) -> dict[str, Any]:
    """A kind's entry from its child's result; a crash (or a child that left none) as ``crashed``."""
    got = json.loads(result.read_text(encoding="utf-8")) if result.is_file() else None
    if got is None:
        got = {"crash": {"exception": "KindChildExited", "first_frame": f"exit {exitcode}"}}
    if "crash" in got:
        c = got["crash"]
        return {**head, **EMPTY, "crashed_by": {f"{c['exception']} at {c['first_frame']}": 1}, "verdict": "crashed"}
    return dict(got)


def run_quick(w: sweep.Where, seat: Any, out: Path, *, kinds: list[str] | None = None, parallel: int = 4,
              timeout_s: float = DEFAULT_TIMEOUT_S, total_wall_s: float = DEFAULT_TOTAL_WALL_S,
              pack_roots: list[Path] | None = None, snaps: SnapConfig | None = None,
              fallback: bool = False) -> dict[str, Any]:  # fmt: skip
    """The quick pass: each kind's one replay in its own child, ``parallel`` at once, the report kept whole."""
    p = sweep.prepare(w, seat, out, timeout_s, total_wall_s, pack_roots)
    p.report |= {"mode": "quick", "parallel": parallel}
    todo = list(kinds or p.enabled)
    ctx = multiprocessing.get_context("fork")
    running: dict[Any, tuple[str, Any, Path, dict[str, Any]]] = {}
    (out / "quick").mkdir(parents=True, exist_ok=True)
    while todo or running:
        while todo and len(running) < max(1, parallel):
            kind = todo.pop(0)
            load = gates.load_state(kind, p.registry)
            picks = quick_pick(p.requests, kind) if load["state"] == "loaded" else []
            head = sweep.kind_head(kind, load, p.requests, picks)
            if time.monotonic() >= p.deadline:
                p.report["kinds"][kind] = {**head, **EMPTY, "verdict": "not_run:sweep_wall"}
                write_report(p.path, p.report)
                continue
            result = out / "quick" / f"{kind}.json"
            proc = ctx.Process(
                target=_kind_child, args=((kind, head, picks, p, seat, out, timeout_s, snaps, fallback), result)
            )
            proc.start()
            TERM.add(int(proc.pid or 0))
            running[proc.sentinel] = (kind, proc, result, head)
            p.report["kinds"][kind] = {**head, **EMPTY, "verdict": "in_progress"}
            write_report(p.path, p.report)
            say(f"QUICK {kind} started picks={len(picks)}")
        for sentinel in wait(list(running)) if running else []:
            kind, proc, result, head = running.pop(sentinel)
            proc.join()
            TERM.discard(int(proc.pid or 0))
            p.report["kinds"][kind] = _ended(head, result, proc.exitcode)
            write_report(p.path, p.report)  # rewritten whole as each kind ends: partial results readable
            say(sweep.kind_line(kind, p.report["kinds"][kind]))
    return sweep.end_report(p)


__all__ = ["quick_kind", "quick_pick", "replayable", "run_quick"]
