"""A matter pull's resumable cache, kept per matter across readiness snapshot builds (readiness_snapshot ``Door``).

WHY (2026-12-14): the seat's matter pull clears its own resumable cache before it starts (seat_calls
``op_pull_matter``), and a snapshot build that fails removes its scratch, so every build pulled the matter from
zero: a matter whose pull outran one build's limit failed ``snapshot_timeout:pull_matter`` on every run, whatever
the limit. Under a snapshot build the pull is now handed a cache of its own under the snapshots root
(``<snapshots>/pulls/<matter key>``), and the jobs runner's resumable pull (jobs/matter/pull.py ``fetch_all``)
fetches only what it does not hold, so the next build goes on where the last one stopped.

A cached file is kept only while it is the file the seat holds: before each pull every cached row is checked
(``prune``): its bytes must still hash to the sha256 its row recorded (a partial or damaged file is fetched again),
and the matter's listing must still give the file the size and modified time it had when it was fetched (a file
changed on the seat is fetched again). Anything else is dropped from the cache's log and its bytes removed. The
cache is held under the snapshots root's size cap and evicted least recently used first, as snapshots are
(readiness_disk ``evict``); the sweep's disk floor stops a run before it fills the volume. A live sitting's pull
never gets a cache: it lays its matter out once, as before. Ids, sizes and hashes only.

A FIRM REQUEST'S COPY OF ITS MATTER (2026-12-15) is kept the same way, one per matter, in the prepared matter's own
folder (``~/workrunner/prepared-cache/<matter>/pull/``, ``matter_copy``), under the matter's lock (``matter_lock``,
which prepare_matter holds for the rest of that folder). A copy of 1,800 files had spent its whole hour copying, been
stopped at the wall, and started again from nothing the next time; now each sitting carries on from the last, a
second request on the matter copies only what is new or changed, and the files are laid out by hard link, never a
second copy. That folder's bytes are client documents: ``prepare_matter purge --matter <id>`` removes them with the
rest of the matter's prepared cache (.claude/rules/removal-layers.md).
"""

from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import os
import re
import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from workrunner_adapters.readiness_disk import PULL_MANIFEST, PULLS

#: What each cached file was fetched as, by file id: the listing's size and modified time then.
LISTED = "listed.json"
LOG = "pulled.jsonl"
#: Every matter's prepared folder, under the job runner's home (prepare_reads ``CACHE`` names the same folder).
PREPARED_CACHE = "prepared-cache"
#: A request's copy of its matter, inside the matter's prepared folder.
COPY = "pull"
#: What a matter id may keep in a folder name (prepare_reads uses the same for file names).
SAFE = re.compile(r"[^\w.\- ]+")


def matter_key(matter: str) -> str:
    """The matter's folder name under ``PREPARED_CACHE``."""
    return SAFE.sub("_", matter).replace(" ", "_") or "_"


@contextlib.contextmanager
def matter_lock(cache: Path) -> Iterator[bool]:
    """The matter's prepared-cache folder held by this row alone (two rows on one matter at once), or False."""
    cache.mkdir(parents=True, exist_ok=True)
    fd = os.open(cache / ".lock", os.O_RDWR | os.O_CREAT, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
            return
        yield True
    finally:
        os.close(fd)


def matter_copy(home_root: Path, matter_id: str) -> Path:
    """A request's copy of its matter (the module): ``<home>/prepared-cache/<matter>/pull``, made."""
    d = home_root / PREPARED_CACHE / matter_key(str(matter_id)) / COPY
    d.mkdir(parents=True, exist_ok=True)
    return d


def copied(work: Path) -> int:
    """How many files the cache holds fetched (its log's ok rows)."""
    log = work / LOG
    if not log.is_file():
        return 0
    return sum(
        1 for line in log.read_text(encoding="utf-8").splitlines() if line.strip() and json.loads(line).get("ok")
    )


def cache_dir(snapshots_root: Path, matter_id: str) -> Path:
    """The matter's pull cache under the snapshots root, made provable (its manifest names its key) and marked used."""
    key = hashlib.sha256(str(matter_id).encode()).hexdigest()[:32]
    d = snapshots_root / PULLS / key
    d.mkdir(parents=True, exist_ok=True)
    if not (d / PULL_MANIFEST).is_file():
        (d / PULL_MANIFEST).write_text(json.dumps({"pull_cache": key}), encoding="utf-8")
    with contextlib.suppress(OSError):
        os.utime(d)
    return d


def _as_listed(f: dict[str, Any]) -> dict[str, Any]:
    return {"size": f.get("size"), "modified": f.get("modified")}


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def prune(work: Path, listed: list[dict[str, Any]]) -> dict[str, int]:
    """The cache's rows kept only where they are still the seat's file (the module); counts of kept and dropped."""
    log = work / LOG
    if not log.is_file():
        return {"kept": 0, "dropped": 0}
    then = json.loads((work / LISTED).read_text(encoding="utf-8")) if (work / LISTED).is_file() else {}
    now = {str(f["id"]): _as_listed(f) for f in listed}
    rows = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines() if line.strip()]
    good: dict[str, dict[str, Any]] = {}
    for row in rows:
        fid = str(row.get("id"))
        if not row.get("ok") or then.get(fid) != now.get(fid) or row.get("duplicate_of"):
            continue
        path = Path(str(row.get("path") or ""))
        if path.is_file() and path.resolve().is_relative_to(work.resolve()) and _sha(path) == row.get("sha256"):
            good[fid] = row
    for row in rows:  # a duplicate stands only while the file it names does
        fid = str(row.get("id"))
        if row.get("ok") and row.get("duplicate_of") in good and then.get(fid) == now.get(fid):
            good[fid] = row
    keep_paths = {str(r.get("path")) for r in good.values() if r.get("path")}
    for f in (work / "raw").iterdir() if (work / "raw").is_dir() else []:
        if str(f) not in keep_paths:
            f.unlink(missing_ok=True) if f.is_file() else shutil.rmtree(f, ignore_errors=True)
    log.write_text("".join(json.dumps(r) + "\n" for r in good.values()), encoding="utf-8")
    return {"kept": len(good), "dropped": len(rows) - len(good)}


def record(work: Path, listed: list[dict[str, Any]]) -> None:
    """The listing this pull works from (each file's size and modified time), written BEFORE it fetches: every row it
    adds, even in a pull cut short, was fetched as this listing gives it, and the next ``prune`` checks against it."""
    (work / LISTED).write_text(json.dumps({str(f["id"]): _as_listed(f) for f in listed}, sort_keys=True),
                               encoding="utf-8")  # fmt: skip


def fetch(
    seat: Any, matter_id: str, listed: list[dict[str, Any]], targets: list[dict[str, Any]], work: Path,
    until: float | None = None,
) -> list[dict[str, Any]]:  # fmt: skip
    """The pull resumed in ``work``: its rows checked against ``listed`` first (``prune``), the listing recorded,
    then the jobs runner's resumable pull, ``AT_ONCE`` files at a time, starting nothing past ``until``."""
    from jobs.matter import pull  # pyright: ignore[reportMissingImports] - the jobs runner, on a seat call's path

    prune(work, listed)
    record(work, listed)
    return pull.fetch_all(seat, matter_id, targets, work, lambda _line: None, at_once=pull.AT_ONCE, until=until)


def lay(src: Path, dest: Path) -> None:
    """A cached file laid out at ``dest``, the cache keeping its own: a hard link, else a copy."""
    try:
        os.link(src, dest)
    except OSError:
        shutil.copy2(src, dest)


__all__ = [
    "COPY",
    "LISTED",
    "PREPARED_CACHE",
    "SAFE",
    "cache_dir",
    "copied",
    "lay",
    "matter_copy",
    "matter_key",
    "matter_lock",
    "prune",
    "record",
]
