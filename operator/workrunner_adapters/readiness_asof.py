"""A replayed revision's delivered documents as they stood when it was submitted, never as the matter holds them now.

A revision files new versions of the very files it revises (seat_job ``finish_delivery``, a filing that is a new
version of a delivered file). The live job laid those files out at its submit (seat_revise ``lay_out_delivered``:
``pull_files`` by file id) and saw the bytes the earlier delivery filed, the ones its revise block names by sha256
(drafting_ledger ``pair_proven``). A replay of that revision, made after it was delivered, pulls the same ids and
gets the revision's OWN output: the words the request quoted to change are gone, and code pinning the request
(packs/law_ca/documents/revise/named.py ``pin``) finds nothing it names (``revise_not_pinned``). The connector
cannot fetch an earlier version of a file (connectors/smokeball, ``fetch`` of an earlier version not supported).

So, under the replay's dry seat, a ``pull_files`` of a revision's delivered files is checked against the block's
sha256 of each (``base_as_of_submit``). A file the matter holds as filed is kept. One that moved since is taken
from the workspace's own kept copy of those exact bytes (a job's runner state keeps every file a step kept as
``<state>/kept/<job>/<sha256>``, workrunner/core/kept.py), checked against the sha256; with no kept copy the pull
answers ``base_changed_since_submit``, so the replay ends ``revise_base_changed_since_submit``: its inputs could
not be had as the live job had them, never a stop of the job's own. Ids and codes only.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any

SHA = re.compile(r"^[0-9a-f]{64}$")
#: The pull's answer when a delivered file moved since the revision's submit and no kept copy holds its bytes.
CHANGED = "base_changed_since_submit"


def filed_shas(revise: Any) -> dict[str, str]:
    """A revise block's delivered files: file id -> the sha256 the earlier delivery filed (rows that carry one)."""
    if not isinstance(revise, dict):
        return {}
    rows = [*(revise.get("units") or []), *(revise.get("files") or [])]
    if isinstance(revise.get("notes"), dict):
        rows.append(revise["notes"])
    return {str(r["file_id"]): str(r["sha256"]) for r in rows
            if isinstance(r, dict) and r.get("file_id") and SHA.match(str(r.get("sha256") or ""))}  # fmt: skip


def kept_bytes(sha: str, roots: list[Path]) -> bytes | None:
    """Those exact bytes from any job home's kept files under ``roots`` (``<home>/state[/<unit>]/kept/<job>/<sha>``)."""
    for root in roots:
        for pattern in (f"*/state/kept/*/{sha}", f"*/state/*/kept/*/{sha}"):
            for path in sorted(root.glob(pattern)) if root.is_dir() else []:
                data = path.read_bytes()
                if hashlib.sha256(data).hexdigest() == sha:
                    return data
    return None


def base_as_of_submit(
    got: dict[str, Any], args: dict[str, Any], base: dict[str, str], roots: list[Path]
) -> dict[str, Any]:
    """A ``pull_files`` answer with each of the revision's files as the earlier delivery filed it; or
    ``base_changed_since_submit`` when one moved and no kept copy holds its bytes."""
    if not got.get("ok"):
        return got
    files, dest = dict(args.get("files") or {}), Path(str(args.get("dest") or ""))
    shas = dict(got.get("sha256") or {})
    for fid, now in list(shas.items()):
        then = base.get(str(fid))
        if then is None or now == then:
            continue
        data = kept_bytes(then, roots)
        if data is None or str(fid) not in files:
            return {"ok": False, "error": CHANGED}
        (dest / Path(str(files[str(fid)])).name).write_bytes(data)
        shas[fid] = then
    return {**got, "sha256": shas}


__all__ = ["CHANGED", "base_as_of_submit", "filed_shas", "kept_bytes"]
