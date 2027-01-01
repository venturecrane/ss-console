"""A rehearsed revision's delivered documents as they stood at the case's as-of, never as the matter holds them now.

A revision files new versions of the very files it revises (seat_doorway.py), so a rehearsal made after it was
delivered pulls the same ids and gets later bytes. The connector cannot fetch an earlier version of a file
(connectors/smokeball, ``fetch`` of an earlier version not supported). So the rehearsal's seat (rehearse_seat.py)
checks a ``pull_files`` against the sha256 the case names for each file (``base_as_of_submit``). A file the matter
holds at that sha256 is kept. One that moved since, or that is gone from the matter (``delivered_file_missing``), is
taken from a copy of those exact bytes on this workspace (``Where``), checked against the sha256:

* a task home's kept files: a task's runner state keeps every file a step kept, the filed documents among them,
  as ``<state>/kept/<task>/<sha256>`` (document_deliverables/runs/core/kept.py), until the daily sweep deletes the home 30 days
  after its delivery;
* hand work's folders (``~/work``, ``~/archive``, ``~/cases``) and the case's saved copies: a file there may have any
  name, so it is read only when its size is the one given for that sha256 and at most ``LOOSE_MAX_BYTES``, and
  taken only when its sha256 matches. Links, code checkouts and venvs are never walked.

With no copy, the daily sweep's ledger (``~/ledger/*.sha256``, the hash of every file of a home it deleted) says
whether the bytes were on this workspace and deleted under the retention rule: the pull answers ``base_swept``.
Else a moved file answers ``base_changed_since_submit`` and a missing one stays ``delivered_file_missing``. Ids,
sizes and hashes only.
"""

from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

#: The pull's answer when a delivered file moved since the revision's submit and no copy holds its bytes.
CHANGED = "base_changed_since_submit"
#: The pull's answer when no copy holds them and the sweep's ledger shows the workspace held them and deleted them.
SWEPT = "base_swept"
#: The seat's answer when a delivered file is gone from the matter (seat_calls ``op_pull_files``).
MISSING = "delivered_file_missing"
#: The largest hand-work file read for its sha256: a filed document is far smaller.
LOOSE_MAX_BYTES = 64 * 1024 * 1024
#: Folders under hand work never walked: code, venvs and the like hold no filed document.
SKIP_DIRS = frozenset({".git", "node_modules", "venv", ".venv", "pv", "__pycache__"})


@dataclass
class Where:
    """Where this workspace may hold a delivered file's bytes, and the sweep's ledger of what it deleted."""

    kept: list[Path] = field(default_factory=lambda: [Path.home() / "workrunner"])
    loose: list[Path] = field(default_factory=lambda: [Path.home() / n for n in ("work", "archive", "cases")])
    ledger: Path | None = field(default_factory=lambda: Path.home() / "ledger")


def _if_sha(path: Path, sha: str) -> bytes | None:
    data = path.read_bytes()
    return data if hashlib.sha256(data).hexdigest() == sha else None


def kept_bytes(sha: str, roots: list[Path]) -> bytes | None:
    """Those exact bytes from any task home's kept files under ``roots``
    (``<home>/state[/<unit>]/kept/<task>/<sha>``)."""
    for root in roots:
        for pattern in (f"*/state/kept/*/{sha}", f"*/state/*/kept/*/{sha}"):
            for path in sorted(root.glob(pattern)) if root.is_dir() else []:
                if (data := _if_sha(path, sha)) is not None:
                    return data
    return None


def loose_bytes(sha: str, size: int | None, roots: list[Path]) -> bytes | None:
    """Those exact bytes from a hand-work file under ``roots``: only a file of exactly ``size`` bytes (and at most
    ``LOOSE_MAX_BYTES``) is read; none without a size. Links are never followed."""
    if size is None or not 0 < size <= LOOSE_MAX_BYTES:
        return None
    for root in roots:
        for top, dirs, names in os.walk(root) if root.is_dir() else []:
            dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
            for name in sorted(names):
                path = Path(top) / name
                if path.is_symlink() or not path.is_file() or path.stat().st_size != size:
                    continue
                if (data := _if_sha(path, sha)) is not None:
                    return data
    return None


def swept(sha: str, ledger: Path | None) -> bool:
    """Whether the sweep's ledger lists those bytes: a home holding them was deleted 30 days after its delivery."""
    for path in sorted(ledger.glob("*.sha256")) if ledger is not None and ledger.is_dir() else []:
        with path.open(encoding="utf-8", errors="replace") as fh:
            if any(line.split(maxsplit=1)[:1] == [sha] for line in fh):
                return True
    return False


def as_filed(sha: str, sizes: dict[str, int], where: Where) -> bytes | None:
    """Those exact bytes from any copy this workspace keeps: a task home's kept files first, then hand work."""
    return kept_bytes(sha, where.kept) or loose_bytes(sha, sizes.get(sha), where.loose)


def _no_copy(sha: str, where: Where, otherwise: str) -> dict[str, Any]:
    return {"ok": False, "error": SWEPT if swept(sha, where.ledger) else otherwise}


def _missing(got: dict[str, Any], args: dict[str, Any], base: dict[str, str], sizes: dict[str, int],
             where: Where) -> dict[str, Any]:  # fmt: skip
    """A pull the seat refused because a delivered file is gone: every file laid out from its copy, or the code."""
    files, dest = dict(args.get("files") or {}), Path(str(args.get("dest") or ""))
    if any(str(fid) not in base for fid in files):
        return got
    found = {}
    for fid in files:
        data = as_filed(base[str(fid)], sizes, where)
        if data is None:
            return {"ok": False, "error": SWEPT} if swept(base[str(fid)], where.ledger) else got
        found[fid] = data
    for fid, data in found.items():
        (dest / Path(str(files[fid])).name).write_bytes(data)
    return {"ok": True, "sha256": {fid: base[str(fid)] for fid in files}}


def base_as_of_submit(
    got: dict[str, Any], args: dict[str, Any], base: dict[str, str], where: Where, sizes: dict[str, int] | None = None
) -> dict[str, Any]:
    """A ``pull_files`` answer with each of the revision's files as the earlier delivery filed it; or the code
    that says why its bytes could not be had (the module)."""
    sizes = sizes or {}
    if not got.get("ok"):
        return _missing(got, args, base, sizes, where) if got.get("error") == MISSING else got
    files, dest = dict(args.get("files") or {}), Path(str(args.get("dest") or ""))
    shas = dict(got.get("sha256") or {})
    for fid, now in list(shas.items()):
        then = base.get(str(fid))
        if then is None or now == then:
            continue
        data = as_filed(then, sizes, where)
        if data is None or str(fid) not in files:
            return _no_copy(then, where, CHANGED)
        (dest / Path(str(files[str(fid)])).name).write_bytes(data)
        shas[fid] = then
    return {**got, "sha256": shas}


__all__ = ["CHANGED", "MISSING", "SWEPT", "Where", "base_as_of_submit", "kept_bytes", "loose_bytes", "swept"]  # fmt: skip
