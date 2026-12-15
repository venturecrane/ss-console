"""A replayed revision's delivered documents as they stood when it was submitted, never as the matter holds them now.

A revision files new versions of the very files it revises (seat_job ``finish_delivery``, a filing that is a new
version of a delivered file). The live job laid those files out at its submit (seat_revise ``lay_out_delivered``:
``pull_files`` by file id) and saw the bytes the earlier delivery filed, the ones its revise block names by sha256
(drafting_ledger ``pair_proven``). A replay of that revision, made after it was delivered, pulls the same ids and
gets the revision's OWN output: the words the request quoted to change are gone, and code pinning the request
(packs/law_ca/documents/revise/named.py ``pin``) finds nothing it names (``revise_not_pinned``). The connector
cannot fetch an earlier version of a file (connectors/smokeball, ``fetch`` of an earlier version not supported).

So, under the replay's dry seat, a ``pull_files`` of a revision's delivered files is checked against the block's
sha256 of each (``base_as_of_submit``). A file the matter holds as filed is kept. One that moved since, or that
is gone from the matter (``delivered_file_missing``), is taken from a copy of those exact bytes on this
workspace (``Where``), checked against the sha256:

* a job home's kept files: a job's runner state keeps every file a step kept, the filed documents among them,
  as ``<state>/kept/<job>/<sha256>`` (workrunner/core/kept.py), until the daily sweep deletes the home 30 days
  after its delivery;
* hand work's folders (``~/work``, ``~/archive``, ``~/cases``): a document filed by hand is a file there under
  any name, so a file is read only when its size is the one the block names and at most ``LOOSE_MAX_BYTES``,
  and taken only when its sha256 is the block's. Links, code checkouts and venvs are never walked.

With no copy, the sweep's ledger (``~/ledger/*.sha256``, the hash of every file of a home it deleted) says
whether the bytes were on this workspace and deleted under the retention rule: the pull answers ``base_swept``
(the replay ends ``revise_base_swept``). Else a moved file answers ``base_changed_since_submit`` (the replay
ends ``revise_base_changed_since_submit``) and a missing one stays ``delivered_file_missing``. Each is the
replay's inputs, never a stop of the job's own. Ids, sizes and hashes only.
"""

from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

SHA = re.compile(r"^[0-9a-f]{64}$")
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


def _rows(revise: Any) -> list[dict[str, Any]]:
    if not isinstance(revise, dict):
        return []
    rows = [*(revise.get("units") or []), *(revise.get("files") or [])]
    if isinstance(revise.get("notes"), dict):
        rows.append(revise["notes"])
    return [r for r in rows if isinstance(r, dict) and r.get("file_id") and SHA.match(str(r.get("sha256") or ""))]


def filed_shas(revise: Any) -> dict[str, str]:
    """A revise block's delivered files: file id -> the sha256 the earlier delivery filed (rows that carry one)."""
    return {str(r["file_id"]): str(r["sha256"]) for r in _rows(revise)}


def filed_sizes(revise: Any) -> dict[str, int]:
    """A revise block's delivered files: sha256 -> the size the earlier delivery filed (rows that carry one)."""
    return {str(r["sha256"]): int(r["size"]) for r in _rows(revise) if str(r.get("size") or "").isdigit()}


def _if_sha(path: Path, sha: str) -> bytes | None:
    data = path.read_bytes()
    return data if hashlib.sha256(data).hexdigest() == sha else None


def kept_bytes(sha: str, roots: list[Path]) -> bytes | None:
    """Those exact bytes from any job home's kept files under ``roots`` (``<home>/state[/<unit>]/kept/<job>/<sha>``)."""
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
    """Those exact bytes from any copy this workspace keeps: a job home's kept files first, then hand work."""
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
    shas, current = dict(got.get("sha256") or {}), dict(got.get("current") or {})
    for fid, now in list(shas.items()):
        then = base.get(str(fid))
        if then is None or now == then:
            continue
        data = as_filed(then, sizes, where)
        if data is None or str(fid) not in files:
            return _no_copy(then, where, CHANGED)
        (dest / Path(str(files[str(fid)])).name).write_bytes(data)
        shas[fid] = then
        current.pop(str(fid), None)  # as of submit the document was our delivered file, not a later firm copy
    return (
        {k: v for k, v in got.items() if k != "current"} | {"sha256": shas} | ({"current": current} if current else {})
    )


__all__ = ["CHANGED", "MISSING", "SWEPT", "Where", "base_as_of_submit", "filed_shas", "filed_sizes", "kept_bytes",
           "loose_bytes", "swept"]  # fmt: skip
