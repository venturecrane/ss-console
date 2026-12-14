"""The readiness sweep's per-kind tally and its run-level hold on the disk (readiness_sweep.py, readiness_disk.py).

``Tally``: one kind's replays counted as they end, with what each wrote to the disk. ``not_begun``: why the next
replay is not begun (the sweep's wall, or the disk below its floor). ``evict_snapshots``: the snapshots cache held
to its size at run start, never evicting a snapshot this run may replay. ``disk_low_stop``: the run stopped for
the disk. ``refused``: a run refused at start below the floor. ``ended``: the run's ``disk`` line (what it wrote, the space left), and the lane's data it copied, gone.
Sizes, counts and codes only.
"""

from __future__ import annotations

import argparse
import shutil
from collections import Counter
from pathlib import Path
from typing import Any

from workrunner_adapters import readiness_disk as disk
from workrunner_adapters.readiness_bound import say, write_report
from workrunner_adapters.readiness_finder import Saved
from workrunner_adapters.readiness_snapshot import DEFAULT_CAP_GIB, SnapConfig


class Tally:
    """One kind's replays counted as they end: by outcome and source, stops, crashes, cursors and fallbacks, the
    rows, and what the replays wrote to the disk (``bytes_written``)."""

    def __init__(self) -> None:
        self.counts: Counter[str] = Counter()
        self.by_source: dict[str, Counter[str]] = {}
        self.stops: Counter[str] = Counter()
        self.crashes: Counter[str] = Counter()
        self.cursors: Counter[str] = Counter()
        self.fallbacks: Counter[str] = Counter()
        self.rows: list[dict[str, Any]] = []
        self.bytes_written = 0
        self.disk_low = False

    def not_run(self, s: Saved, code: str, **extra: Any) -> None:
        self.rows.append({"job": s.job_id, "source": s.source, "hand_work": s.hand_work, "outcome": "not_run",
                          "code": code, **extra})  # fmt: skip
        self.counts["not_run"] += 1

    def ended(self, s: Saved, got: dict[str, Any]) -> None:
        self.fallbacks.update((got.get("fallback_steps") or {}).get("steps") or {})
        mine = self.by_source.setdefault(s.source, Counter())
        for c in (self.counts, mine):
            c["replayed"] += 1
            c[got["outcome"]] += 1
        if got["outcome"] in ("stopped", "not_replayable"):
            said = got.get("seat_read") or got.get("base")
            self.stops[f"{got['code']} ({said})" if said else got["code"]] += 1
        if got["outcome"] == "reached_fallback_wall":
            self.stops[got["code"]] += 1
        if got["outcome"] == "crashed":
            self.crashes[f"{got['exception']} at {got['first_frame']}"] += 1
        if got["outcome"] == "reached_saved_cursor":
            self.cursors[got["code"]] += 1
        # Where a home's job id was read, and whether the seat's ledgers hold a row of it: a rebuild's no_record
        # is then read as a mapping fault (an id from a folder's name) or a row the seat does not keep.
        ids = {"id_from": s.id_from, "in_seat_ledger": bool(s.seat_marker)} if s.source == "workspace_home" else {}
        self.rows.append({"job": s.job_id, "source": s.source, "hand_work": s.hand_work, **ids, **got})

    def as_dict(self) -> dict[str, Any]:
        got = {"counts": dict(self.counts), "by_source": {k: dict(v) for k, v in self.by_source.items()},
               "stopped_by_code": dict(self.stops), "crashed_by": dict(self.crashes),
               "saved_cursor_by_state": dict(self.cursors), "replays": list(self.rows),
               "fallback_steps": {"n": sum(self.fallbacks.values()), "steps": dict(self.fallbacks)},
               "bytes_written": self.bytes_written}  # fmt: skip
        return got | ({disk.DISK_LOW: True} if self.disk_low else {})


def not_begun(deadline: float | None, guard: disk.Guard | None) -> tuple[str, dict[str, int]]:
    """Why the next replay is not begun: the sweep's wall, or the disk below its floor; "" when it may run."""
    import time

    if deadline is not None and time.monotonic() >= deadline:
        return "not_run:sweep_wall", {}
    low = guard.low() if guard is not None else None
    return (disk.DISK_LOW, low) if low is not None else ("", {})


def evict_snapshots(p: Any, snaps: SnapConfig | None, kinds: list[str] | None,
                    jobs: list[str] | None = None) -> None:  # fmt: skip
    """The snapshots cache held to its size at run start, least recently used first (readiness_disk ``evict``);
    the snapshot of every request this run may replay (its kinds, or its named jobs) is never evicted."""
    if snaps is None:
        return
    from workrunner_adapters.readiness_snapshot import key_of

    wanted = set(kinds or p.enabled)
    in_use = set()
    for s in p.requests:
        if (s.job_id in set(jobs)) if jobs is not None else (s.kind in wanted):
            try:
                in_use.add(key_of(s))
            except OSError:
                continue
    p.report["snapshots"] = disk.evict(snaps.root, snaps.cap_bytes, in_use)
    write_report(p.path, p.report)


def disk_low_stop(p: Any, rest: list[str], kind: str = "") -> None:
    """The run stopped for the disk: every kind not begun recorded ``not_run:disk_low``."""
    p.report["stopped"] = disk.DISK_LOW
    for k in rest:
        if k != kind and k not in p.report["kinds"]:
            p.report["kinds"][k] = {"verdict": "not_run:disk_low", "counts": {}, "replays": []}
    write_report(p.path, p.report)


def add_args(ap: argparse.ArgumentParser) -> None:
    """The sweep's disk flags: the snapshots cache's cap and the free-space floor."""
    ap.add_argument("--snapshots-cap-gib", type=float, default=DEFAULT_CAP_GIB,
                    help="the snapshots cache's total size: past it the least recently used go at run start")  # fmt: skip
    ap.add_argument("--min-free-gib", type=float, default=disk.DEFAULT_MIN_FREE_GIB,
                    help="the free-space floor in GiB (the larger of this and --min-free-pct wins)")  # fmt: skip
    ap.add_argument("--min-free-pct", type=float, default=disk.DEFAULT_MIN_FREE_PCT,
                    help="the free-space floor as a percent of the filesystem")  # fmt: skip


def refused(firm: str, out: Path, guard: disk.Guard) -> bool:
    """Whether the run is refused at start, the disk below its floor: said, and a report naming ``disk_low``."""
    low = guard.low()
    if low is None:
        return False
    say(disk.low_line(low) + ": refused to start")
    out.mkdir(parents=True, exist_ok=True)
    write_report(out / "readiness.json", {"firm": firm, "ended": disk.DISK_LOW, "complete": False, "kinds": {},
                                          "disk": low})  # fmt: skip
    return True


OPERATOR = Path(__file__).resolve().parents[1]


def snap_config(a: argparse.Namespace, repo: Path) -> SnapConfig:
    """The snapshots' folder and limits; a folder under the repo is refused: client inputs never go there. Nor
    may it, or ``--out``, be the home folder, above it, or the firm's live work (``refuse_roots``)."""
    root = Path(a.snapshots_dir).expanduser()
    if root.resolve().is_relative_to(repo.resolve()) or root.resolve().is_relative_to(OPERATOR.parent.resolve()):
        raise SystemExit("--snapshots-dir is on the workspace, never under the repo")
    refuse_roots(Path(a.out), root, repo)
    return SnapConfig(root, a.snapshot_timeout_s, a.refresh_snapshots, a.snapshot_max_age_h * 3600.0,
                      int(a.snapshots_cap_gib * disk.GIB))  # fmt: skip


def gate(a: argparse.Namespace, out: Path, repo: Path) -> tuple[SnapConfig, disk.Guard, int] | int:
    """Before anything is read or written: the folders checked (exit 2), the disk's floor (``disk_low``, exit 3)
    and the snapshots root's lock taken for the whole run (``busy``, exit 4: another sweep holds it). Returns the
    snapshots' config, the floor and the lock's descriptor, or the exit."""
    snaps = snap_config(a, repo)
    guard = disk.Guard((out, snaps.root), a.min_free_gib, a.min_free_pct)
    if refused(a.firm, out, guard):  # the firm's own work shares this disk
        return disk.EXIT_DISK_LOW
    lock = disk.run_lock(snaps.root)
    if lock is None:
        say(f"READINESS {disk.BUSY}: another sweep holds {snaps.root}")
        return disk.EXIT_BUSY
    return snaps, guard, lock


def refuse_roots(out: Path, snaps: Path, repo: Path) -> None:
    """``--out`` and ``--snapshots-dir`` checked before anything is read or written (readiness_disk
    ``unsafe_root``, ``unsafe_pair``): a refused one is said with its code and the sweep exits 2."""
    for flag, root in (("--out", out), ("--snapshots-dir", snaps)):
        code = disk.unsafe_root(root, repo)
        if code:
            say(f"READINESS refused {flag} {code}")
            raise SystemExit(disk.EXIT_REFUSED)
    code = disk.unsafe_pair(out, snaps)
    if code:
        say(f"READINESS refused {code}")
        raise SystemExit(disk.EXIT_REFUSED)


def ended(p: Any) -> None:
    """The run's ``disk`` line, on the screen and in the report: what it wrote (every replay, every snapshot it
    built, the lane's data it copied, which then goes) and the free space left beside its floor."""
    lane = p.lane_data.parent
    lane_bytes = disk.tree_bytes(lane) if lane.name == "lane-data" else 0
    if lane.name == "lane-data":
        shutil.rmtree(lane, ignore_errors=True)  # copied for this run's replays alone
    written = lane_bytes + sum(int(k.get("bytes_written") or 0) for k in p.report["kinds"].values())
    space = (p.guard or disk.Guard((p.path.parent,))).space()
    p.report["disk"] = {"bytes_written": written, **space}
    say(f"READINESS disk bytes_written={written} free_bytes={space['free_bytes']} floor_bytes={space['floor_bytes']}")


__all__ = ["Tally", "add_args", "disk_low_stop", "ended", "evict_snapshots", "gate", "not_begun", "refuse_roots", "refused",
           "snap_config"]  # fmt: skip
