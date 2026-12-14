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
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import shutil
from pathlib import Path
from typing import Any

from workrunner_adapters.readiness_disk import PULL_MANIFEST, PULLS

#: What each cached file was fetched as, by file id: the listing's size and modified time then.
LISTED = "listed.json"
LOG = "pulled.jsonl"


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


class MintStopped(BaseException):
    """Raised past the jobs runner's per-batch handling (it catches ``Exception``): the pull stops where it is."""


class MintBreaker:
    """The jobs runner's seat under ONE pull, which stops at the first link-mint that timed out.

    WHY (2026-12-14, the sweep at 0d332fdd8): a matter pull sat 611 s and 1190 s with no file fetched. Each batch of
    8 files makes one seat call to mint its download links, capped at 300 s and tried twice (jobs/matter/pull.py
    ``LANES``), and a batch whose mint failed is recorded and the pull goes on to the next batch, then tries every
    failed batch twice more (``RETRY_PASSES``): a seat that does not answer the mint costs about 600 s a batch, three
    times over, with nothing fetched (611 s is one batch, 1190 s two). Nothing waits forever, but a 100-file matter
    would wait hours, live or in a sweep. After the first mint that timed out, the next mint stops the whole pull
    (``MintStopped``), which the pull's caller ends as a transport failure: a live sitting waits and is asked again
    (seat_calls ``again``), a snapshot build fails ``snapshot_timeout_expired``, and neither reads a matter with
    files missing as a whole one. Files already fetched stay where the pull keeps them (a build's cache)."""

    def __init__(self, inner: Any) -> None:
        self.inner = inner
        self.tripped = False

    def __getattr__(self, name: str) -> Any:
        return getattr(self.inner, name)

    def mint(self, matter_id: str, ids: list[str]) -> Any:
        import subprocess

        if self.tripped:
            raise MintStopped()
        try:
            return self.inner.mint(matter_id, ids)
        except subprocess.TimeoutExpired:
            self.tripped = True
            raise


def lay(src: Path, dest: Path) -> None:
    """A cached file laid out at ``dest``, the cache keeping its own: a hard link, else a copy."""
    try:
        os.link(src, dest)
    except OSError:
        shutil.copy2(src, dest)


__all__ = ["LISTED", "MintBreaker", "MintStopped", "cache_dir", "lay", "prune", "record"]
