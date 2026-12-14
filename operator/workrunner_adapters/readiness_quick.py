"""The readiness sweep's QUICK PASS (readiness_sweep.py ``--quick``): one replay per kind, several kinds at once.

    python -m workrunner_adapters.readiness_sweep --firm <slug> --out <dir> --quick [--parallel 4]

Each switched-on kind (or each of ``--kinds``) gives one TESTED result (readiness_pick.py): its candidates in order
(``quick_pick``: seat ledger rows first, then coverage, then the newest), each checked cheaply before any lay-out
and skipped when it cannot be laid out, a replay that ends on its inputs or at a fallback wall followed by the
next, up to ``MAX_TRIES`` replays, and the best ending of those is the kind's result, through
the same replay, snapshot and gates as the wide run; none left, the kind is ``untested`` with each skip reason
counted, or ``step_changed_since_saved:<step>`` when one stopped on a step no saved answer covers today. The entry records the job picked, the candidates tried and the skips (``selection``). Each kind runs in a CHILD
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
from collections import Counter
from multiprocessing.connection import wait
from pathlib import Path
from typing import Any

from workrunner_adapters import readiness_gates as gates
from workrunner_adapters import readiness_sweep as sweep
from workrunner_adapters.readiness_bound import DEFAULT_TIMEOUT_S, DEFAULT_TOTAL_WALL_S, LIVE, TERM, install_cleanup
from workrunner_adapters.readiness_bound import say, write_report
from workrunner_adapters import readiness_pick as pick
from workrunner_adapters import readiness_run_disk as run_disk
from workrunner_adapters.readiness_fallback import FALLBACK_WALL
from workrunner_adapters.readiness_finder import Saved
from workrunner_adapters.readiness_disk import DISK_LOW, Guard, low_line
from workrunner_adapters.readiness_snapshot import SnapConfig

EMPTY: dict[str, Any] = {"counts": {}, "by_source": {}, "stopped_by_code": {}, "crashed_by": {},
                         "saved_cursor_by_state": {}, "replays": []}  # fmt: skip


#: How many candidates a kind's quick pass replays at most: each one that ends on its inputs or at a fallback wall
#: is followed by the next, up to this many, and the best ending of those tried is the kind's result.
MAX_TRIES = 3
#: A kind whose candidates that reached the runner stopped on a step today's code asks in words no saved answer
#: has (``saved_answer_stale:<step>``): that step changed since its answers were saved, so they cannot test it at
#: $0 and the next real request is its test. Named, never a bare ``untested`` and never a pass.
STEP_CHANGED = "step_changed_since_saved"


def changed_since_saved(skipped: Counter[str]) -> str:
    """``step_changed_since_saved:<step>`` when a tried candidate stopped on a stale saved answer (the step most
    of them stopped on), else ""."""
    stale = Counter({k.split(":", 1)[1]: n for k, n in skipped.items() if k.startswith("saved_answer_stale:")})
    return f"{STEP_CHANGED}:{stale.most_common(1)[0][0]}" if stale else ""


#: The source ranked first: a request from the seat's own ledger, laid out again through the seat by the lane's own
#: code, as a real sitting lays it out now (2026-12-14: the one replay a kind got was a rehearsal's or a runner-only
#: hand-work job's, over its own day's folders, while 11 seat ledger rows waited).
FIRST = "seat_ledger"


def quick_pick(requests: list[Saved], kind: str, registry: Any = None) -> list[Saved]:
    """A kind's candidates for the quick pass: seat ledger rows first, then the most of today's kind covered by
    saved answers (under today's kind version, readiness_pick ``coverage``), then the newest. Hand work is a real
    request and is never skipped, and it never outranks a seat ledger row."""
    ranked = pick.candidates(requests, kind, registry)  # coverage, then newest
    return sorted(ranked, key=lambda s: s.source != FIRST)  # stable: that ranking holds within each


def _result(tried: list[tuple[Any, ...]]) -> tuple[Any, ...]:
    """The kind's result among the replays tried, each ``(rank, ..., outcome)``: the first that ended on a real stop
    of the job's own (a stop or crash: a fallback wall or an input failure is never one), else the best ranked. A
    pass is the kind's only when no tried candidate ended on a real stop (review of #4623)."""
    real = [t for t in tried if _real(t[-1])]
    return real[0] if real else min(tried, key=lambda t: t[0])


def _real(got: dict[str, Any]) -> bool:
    """A replay that ended on the job's own stop or crash: never an input failure, whatever its outcome reads."""
    return str(got.get("outcome") or "") in ("stopped", "crashed") and not pick.input_failure(got)


def _rank(got: dict[str, Any]) -> int:
    """How far a replay got, best first: a pass, a run that reached its end on answers not all exact, the job's own
    stop or crash, a fallback wall, its inputs."""
    outcome = str(got.get("outcome") or "")
    if pick.input_failure(got):
        return 4
    if outcome in ("reached_filing", "reached_saved_cursor"):
        return 0
    if outcome.startswith(("reached_filing_", "reached_saved_cursor_")):
        return 1
    if outcome in ("stopped", "crashed"):
        return 2
    return 3 if outcome == FALLBACK_WALL else 4


def _try(kind: str, n: int, s: Saved, p: sweep.Prepared, seat: Any, out: Path, timeout_s: float,
         snaps: SnapConfig | None, fallback: bool) -> dict[str, Any]:  # fmt: skip
    """One candidate replayed in its own scratch: the kind's sweep of that one request."""
    where = pick.where_of(out, kind, n)
    return sweep.sweep_kind(kind, [s], where, seat, timeout_s, p.lane_data, p.deadline, None, snaps, fallback,
                            p.guard)  # fmt: skip


def quick_kind(kind: str, head: dict[str, Any], picks: list[Saved], p: sweep.Prepared, seat: Any, out: Path,
               timeout_s: float, snaps: SnapConfig | None, fallback: bool = False) -> dict[str, Any]:  # fmt: skip
    """One kind of the quick pass, in its own process: its candidates in order (``quick_pick``), each checked
    cheaply first; each that does not reach its end (its inputs, a fallback wall, the job's own stop) is followed by
    the next, up to ``MAX_TRIES`` replays; the kind's result is the first real stop among them, else the best, through its gates, as the wide run's entry.
    With none replayed, ``untested``, or ``step_changed_since_saved:<step>`` when a candidate stopped on a step asked
    in words no saved answer has (``changed_since_saved``). ``selection`` says what was tried and skipped."""
    tried: list[dict[str, Any]] = []
    skipped: Counter[str] = Counter()
    spent = {"bytes_written": 0}  # every candidate tried, its scratch removed once its row was had
    ran: list[tuple[int, Saved, dict[str, Any], dict[str, Any]]] = []
    for n, s in enumerate(picks, 1):
        if len(tried) >= MAX_TRIES:
            skipped["not_tried:max_tries"] += len(picks) - n + 1
            break
        if time.monotonic() >= p.deadline:
            skipped["not_run:sweep_wall"] += len(picks) - n + 1
            break
        gap = pick.rebuildable(s, seat)
        if gap:
            skipped[gap] += 1
            continue
        swept = _try(kind, n, s, p, seat, out, timeout_s, snaps, fallback)
        spent["bytes_written"] += int(swept.get("bytes_written") or 0)
        got = (swept["replays"] or [{}])[0]
        if swept.get(DISK_LOW):  # the disk below its floor: this kind and the run stop, never a verdict
            skipped[DISK_LOW] += 1
            spent[DISK_LOW] = True
            break
        n_of, m_of = pick.coverage(s, p.registry)
        tried.append({"job": s.job_id, "source": s.source, "coverage": f"{n_of}/{m_of}", "outcome": got.get("outcome"),
                      "code": got.get("code")})  # fmt: skip
        ran.append((_rank(got), s, swept, got))
        if pick.input_failure(got):
            skipped[pick.input_failure(got)] += 1
            continue
        if _rank(got) <= 1:  # it reached its end: nothing a later candidate could add
            break
        # A stop, a crash or a fallback wall: the next candidate is tried too, up to ``MAX_TRIES``. A real stop stays
        # the kind's verdict whatever comes after (``_result``); the others' codes are each read in ``selection``.
    best = _result(ran) if ran else None
    if spent.get(DISK_LOW):  # the disk fell below its floor: a completed real stop stands, the cut tail is no verdict
        best = next((t for t in ran if _real(t[-1])), None)
    if best is not None and best[0] < 4:  # a replay that reached the runner: a real stop, else the best of them
        _rank_of, s, swept, _got = best
        selection = {"picked": s.job_id, "candidates": len(picks), "tried": tried, "skipped": dict(skipped)}
        entry = sweep.kind_entry(kind, head, swept, p, seat, out)
        return {**entry, "hand_work_included": int(s.hand_work), "selection": selection, **spent}
    selection = {"picked": None, "candidates": len(picks), "tried": tried, "skipped": dict(skipped)}
    if not picks:  # why there was nothing to try, never a bare untested
        mine = [s for s in p.requests if s.kind == kind]
        held = Counter(f"envelope_not_rebuilt:{s.lane}" for s in mine if not pick.replayable(s))
        selection["why"] = "no_requests_found" if not mine else "rows_not_rebuildable" if held else "none_replayable"
        selection["skipped"] = {**dict(held), **selection["skipped"]}
    gates_read = sweep.kind_gates(kind, seat, p.common, p.enabled, out)
    verdict = (changed_since_saved(skipped) or "untested") if head["load"]["state"] == "loaded" and picks else None
    if verdict is None:  # nothing to try: the wide run's own verdict (never_requested, refused at load, ...)
        verdict = sweep.verdict(
            head["load"],
            {},
            p.report["found"]["seat_ledger"] == "read",
            sum((head.get("requests_found") or {}).values()),
        )
    return {**head, **EMPTY, "hand_work_included": 0, "verdict": verdict, "gates": gates_read, "selection": selection,
            **spent}  # fmt: skip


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
              fallback: bool = False, guard: Guard | None = None) -> dict[str, Any]:  # fmt: skip
    """The quick pass: each kind's one replay in its own child, ``parallel`` at once, the report kept whole. The
    disk below its floor (``guard``) before a kind starts, or a kind that stopped for it: no further kind starts."""
    p = sweep.prepare(w, seat, out, timeout_s, total_wall_s, pack_roots, guard)
    p.report |= {"mode": "quick", "parallel": parallel}
    run_disk.evict_snapshots(p, snaps, kinds)
    todo = list(kinds or p.enabled)
    ctx = multiprocessing.get_context("fork")
    running: dict[Any, tuple[str, Any, Path, dict[str, Any]]] = {}
    (out / "quick").mkdir(parents=True, exist_ok=True)
    while todo or running:
        while todo and len(running) < max(1, parallel):
            low = guard.low() if guard is not None and not p.report.get("stopped") else None
            if low is not None:
                say(low_line(low) + ": no further kind starts")
            if low is not None or p.report.get("stopped"):
                run_disk.disk_low_stop(p, todo)
                todo = []
                break
            kind = todo.pop(0)
            load = gates.load_state(kind, p.registry)
            picks = quick_pick(p.requests, kind, p.registry) if load["state"] == "loaded" else []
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
            say(f"QUICK {kind} started candidates={len(picks)}")
        for sentinel in wait(list(running)) if running else []:
            kind, proc, result, head = running.pop(sentinel)
            proc.join()
            TERM.discard(int(proc.pid or 0))
            p.report["kinds"][kind] = _ended(head, result, proc.exitcode)
            if p.report["kinds"][kind].get(DISK_LOW):
                p.report["stopped"] = DISK_LOW
            write_report(p.path, p.report)  # rewritten whole as each kind ends: partial results readable
            say(sweep.kind_line(kind, p.report["kinds"][kind]))
    return sweep.end_report(p)


__all__ = ["quick_kind", "quick_pick", "run_quick"]
