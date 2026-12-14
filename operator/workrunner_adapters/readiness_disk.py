"""The readiness sweep's hold on the workspace's disk (readiness_sweep.py, readiness_quick.py, readiness_snapshot.py).

WHY (2026-12-14): one quick run on a firm's ops workspace wrote about 11G, and ``~/readiness`` had grown to 71G
(run outputs about 45G, snapshots 25G), filling the workspace's home disk to 100%: the disk the firm's live jobs
and hand work run on. The sweep never removed a replay's laid-out home once its row was written, kept every
snapshot it ever built, and never looked at the space left. So:

* ``prune_replay``: once a replay's row is had, everything it laid out (the re-laid inputs, the delivered and
  examples folders, the runner state's work folders) is removed, in a ``finally``, so a crash or a cut does too.
  Only the replay's small result files stay (``KEEP_SUFFIXES``, each at most ``KEEP_MAX_BYTES``).
* ``Guard``: a free-space floor, by default the larger of 20 GiB and 15% of the filesystem. A run below it is
  refused at start (``disk_low``, exit ``EXIT_DISK_LOW``); it is read again before every replay, and a replay
  due below it ends ``disk_low`` (an input failure, never the job's verdict) and the run stops.
* ``evict``: the snapshots cache held to a total size (default 15 GiB), least recently used first, at run
  start; a snapshot this run's requests use is never evicted.
* ``tree_bytes``: what each replay and snapshot build wrote, summed into the run's ``disk`` line at its end.

Sizes, counts and codes only.
"""

from __future__ import annotations

import contextlib
import os
import shutil
import time
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

GIB = 1 << 30
DEFAULT_MIN_FREE_GIB = 20.0
DEFAULT_MIN_FREE_PCT = 15.0
DEFAULT_SNAPSHOTS_CAP_GIB = 15.0
#: The code a replay, a kind and a run end with when the disk is below the floor.
DISK_LOW = "disk_low"
#: The sweep's exit when it was refused, or stopped, for the disk.
EXIT_DISK_LOW = 3
#: A replay's own result files, kept after its lay-out is removed (replay-result.json, seat-ops.log, ...).
KEEP_SUFFIXES = (".json", ".log", ".txt")
KEEP_MAX_BYTES = 1 << 20
#: A snapshot build folder younger than this may be another sweep's build under way: never evicted.
BUSY_BUILD_S = 3 * 3600.0


def tree_bytes(path: Path) -> int:
    """Every file's size under ``path`` (links counted as links, never followed); 0 when there is none."""
    if not path.exists() and not path.is_symlink():
        return 0
    if not path.is_dir() or path.is_symlink():
        return path.lstat().st_size
    total = 0
    for root, _dirs, files in os.walk(path):
        for name in files:
            try:
                total += os.lstat(os.path.join(root, name)).st_size
            except OSError:
                continue
    return total


def _kept(p: Path) -> bool:
    try:
        return p.is_file() and not p.is_symlink() and p.suffix in KEEP_SUFFIXES and p.stat().st_size <= KEEP_MAX_BYTES
    except OSError:
        return False


def prune_replay(where: Path) -> None:
    """A replay's scratch reduced to its small result files: every folder it laid out and every other file
    removed. Safe on a scratch that was never made or is already pruned."""
    if not where.is_dir():
        return
    for p in where.iterdir():
        if _kept(p):
            continue
        if p.is_dir() and not p.is_symlink():
            shutil.rmtree(p, ignore_errors=True)
        else:
            with contextlib.suppress(OSError):
                p.unlink(missing_ok=True)


def _existing(path: Path) -> Path:
    """``path`` or its nearest folder that exists: the filesystem a folder not yet made will be on."""
    p = path.expanduser().absolute()
    while not p.exists() and p != p.parent:
        p = p.parent
    return p


@dataclass(frozen=True)
class Guard:
    """The free-space floor over the folders the sweep writes (its out folder, the snapshots)."""

    paths: tuple[Path, ...] = ()
    min_free_gib: float = DEFAULT_MIN_FREE_GIB
    min_free_pct: float = DEFAULT_MIN_FREE_PCT

    def floor(self, total: int) -> int:
        return max(int(self.min_free_gib * GIB), int(total * self.min_free_pct / 100.0))

    def space(self) -> dict[str, int]:
        """The lowest free space over every path's filesystem, and that filesystem's floor."""
        worst: dict[str, int] = {}
        for path in self.paths or (Path.home(),):
            usage = shutil.disk_usage(_existing(path))
            row = {
                "free_bytes": int(usage.free),
                "total_bytes": int(usage.total),
                "floor_bytes": self.floor(usage.total),
            }
            if not worst or row["free_bytes"] - row["floor_bytes"] < worst["free_bytes"] - worst["floor_bytes"]:
                worst = row
        return worst

    def low(self) -> dict[str, int] | None:
        """The space read now when it is below the floor, else None."""
        got = self.space()
        return got if got["free_bytes"] < got["floor_bytes"] else None


def low_line(got: dict[str, int]) -> str:
    return f"READINESS {DISK_LOW} free_bytes={got['free_bytes']} floor_bytes={got['floor_bytes']}"


def evict(root: Path, cap_bytes: int, in_use: Iterable[str], now: float | None = None) -> dict[str, int]:
    """The snapshots under ``root`` held to ``cap_bytes``, least recently used first (a snapshot's folder time,
    set each time a replay is served from it); a snapshot named in ``in_use`` is never evicted, nor a build
    folder young enough to be under way."""
    keep = set(in_use)
    now = time.time() if now is None else now
    if not root.is_dir():
        return {"cap_bytes": cap_bytes, "kept_bytes": 0, "evicted": 0, "freed_bytes": 0}
    entries = []
    for p in root.iterdir():
        if p.is_dir() and not p.is_symlink():
            entries.append((p.stat().st_mtime, p, tree_bytes(p)))
    total = sum(e[2] for e in entries)
    evicted = freed = 0
    for mtime, p, size in sorted(entries, key=lambda e: e[0]):
        if total <= cap_bytes:
            break
        busy = p.name.startswith(".build-") and now - mtime < BUSY_BUILD_S
        if p.name in keep or busy:
            continue
        shutil.rmtree(p, ignore_errors=True)
        total, evicted, freed = total - size, evicted + 1, freed + size
    return {"cap_bytes": cap_bytes, "kept_bytes": total, "evicted": evicted, "freed_bytes": freed}


def touch(snap: Path) -> None:
    """A snapshot marked as used now: the cache's recency."""
    with contextlib.suppress(OSError):
        os.utime(snap)


__all__ = ["DISK_LOW", "EXIT_DISK_LOW", "GIB", "Guard", "evict", "low_line", "prune_replay", "touch", "tree_bytes"]
