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
  start; only provable snapshots are ever deleted, and one this run's requests use never is.
* ``unsafe_root``, ``unsafe_pair``, ``run_lock``: a sweep's folders are never the home folder, above it, or a
  folder of the firm's live work, nor one inside the other; one sweep at a time holds the snapshots root.
* ``tree_bytes``: what each replay and snapshot build wrote, summed into the run's ``disk`` line at its end.

Sizes, counts and codes only.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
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


#: A snapshot's folder name: its key (readiness_snapshot ``key_of``, 32 hex digits).
SNAPSHOT_NAME = re.compile(r"^[0-9a-f]{32}$")
#: The manifest the snapshot builder writes into every whole snapshot (readiness_snapshot ``MANIFEST``).
SNAPSHOT_MANIFEST = "manifest.json"


#: The matter pulls' resumable caches under the snapshots root (pull_cache.py), and each one's manifest.
PULLS = "pulls"
PULL_MANIFEST = "pull.json"


def is_pull_cache(p: Path) -> bool:
    """Provably a matter pull's cache: a real folder named by a key, holding the manifest naming that same key."""
    if p.is_symlink() or not p.is_dir() or not SNAPSHOT_NAME.match(p.name):
        return False
    try:
        manifest = json.loads((p / PULL_MANIFEST).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(manifest, dict) and manifest.get("pull_cache") == p.name


def is_snapshot(p: Path) -> bool:
    """Provably a snapshot: a real folder named by a key, holding the builder's manifest naming that same key.
    Anything else under the snapshots root (a home folder given by mistake, a build under way) is never one."""
    if p.is_symlink() or not p.is_dir() or not SNAPSHOT_NAME.match(p.name):
        return False
    try:
        manifest = json.loads((p / SNAPSHOT_MANIFEST).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(manifest, dict) and manifest.get("key") == p.name


def evict(root: Path, cap_bytes: int, in_use: Iterable[str]) -> dict[str, int]:
    """The snapshots under ``root`` held to ``cap_bytes``, least recently used first (a snapshot's folder time,
    set each time a replay is served from it). Only provable snapshots (``is_snapshot``) are ever deleted: every
    other entry is skipped and counted ``skipped_not_snapshot``; a snapshot named in ``in_use`` is never evicted.

    WHY (review of #4624): an eviction that took any folder oldest-first, under ``--snapshots-dir ~``, deleted the
    live job homes (``~/workrunner``) on a fake home."""
    keep = set(in_use)
    got = {"cap_bytes": cap_bytes, "kept_bytes": 0, "evicted": 0, "freed_bytes": 0, "skipped_not_snapshot": 0}
    if not root.is_dir() or root.is_symlink():
        return got
    entries = []
    pulls = root / PULLS
    caches = list(pulls.iterdir()) if pulls.is_dir() and not pulls.is_symlink() else []
    for p in [*root.iterdir(), *caches]:  # the matter pulls' caches share the cap, least recently used first too
        if is_snapshot(p) or (p.parent == pulls and is_pull_cache(p)):
            entries.append((p.stat().st_mtime, p, tree_bytes(p)))
        elif not p.name.startswith(".sweep") and p != pulls:  # the run lock is the sweep's own
            got["skipped_not_snapshot"] += 1
    total = sum(e[2] for e in entries)
    for _mtime, p, size in sorted(entries, key=lambda e: e[0]):
        if total <= cap_bytes:
            break
        if p.name in keep:
            continue
        shutil.rmtree(p, ignore_errors=True)
        total, got["evicted"], got["freed_bytes"] = total - size, got["evicted"] + 1, got["freed_bytes"] + size
    return got | {"kept_bytes": total}


#: The folders a sweep's ``--out`` or ``--snapshots-dir`` may never be, nor hold: the firm's live work.
LIVE = ("workrunner", "work", "archive", "cases", "inbox", "outbox", ".venvs")
#: The sweep's exits: a root refused (as argparse refuses), and another sweep holding the snapshots' lock.
EXIT_REFUSED, EXIT_BUSY = 2, 4
BUSY = "busy"
LOCK = ".sweep.lock"


def _within(a: Path, b: Path) -> bool:
    """``a`` is ``b`` or inside it."""
    return a == b or a.is_relative_to(b)


def unsafe_root(root: Path, repo: Path) -> str:
    """Why ``root`` may not be a sweep's ``--out`` or ``--snapshots-dir`` (a code), or "": never ``/``, the home
    folder or above it, nor any folder that is, holds or sits inside the firm's live work (``LIVE`` under the home
    folder, and the live jobs venv in the checkout)."""
    home = Path.home().resolve()
    r = root.expanduser().resolve()
    if r == Path(r.anchor) or _within(home, r):
        return "root_is_home_or_above"
    live = [home / name for name in LIVE] + [repo.expanduser().resolve() / "operator" / "runners" / "jobs" / ".venv"]
    for folder in live:
        if _within(folder, r):
            return f"root_holds_live_folder:{folder.name}"
        if _within(r, folder):  # under a live folder (~/work/<firm>/...): its eviction or scratch would be there
            return f"root_inside_live_folder:{folder.name}"
    return ""


def unsafe_pair(out: Path, snaps: Path) -> str:
    """Why ``--out`` and ``--snapshots-dir`` may not sit one in the other (a code), or ""."""
    o, s = out.expanduser().resolve(), snaps.expanduser().resolve()
    if _within(o, s):
        return "snapshots_root_holds_out"
    return "out_holds_snapshots_root" if _within(s, o) else ""


def run_lock(root: Path) -> int | None:
    """An exclusive lock on the snapshots root for the whole run (its file descriptor, held until the process
    ends), or None when another sweep holds it."""
    import fcntl

    root.mkdir(parents=True, exist_ok=True)
    fd = os.open(root / LOCK, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        return None
    return fd


def touch(snap: Path) -> None:
    """A snapshot marked as used now: the cache's recency."""
    with contextlib.suppress(OSError):
        os.utime(snap)


__all__ = ["BUSY", "DISK_LOW", "EXIT_BUSY", "EXIT_DISK_LOW", "EXIT_REFUSED", "GIB", "Guard", "evict", "is_snapshot",
           "PULLS", "PULL_MANIFEST", "is_pull_cache", "low_line", "prune_replay", "run_lock", "touch", "tree_bytes", "unsafe_pair", "unsafe_root"]  # fmt: skip
