"""A revision's delivered documents: which they are (the broker's revise block) and where they are laid out.

A seat revise job's envelope carries ``revise`` from the broker's routing
(workspace_broker/drafting_route.py ``route``): ``prior_job_id``,
``folder_id``, and the delivered documents by file id, as ``units`` for a
discovery response or a propounded set (one per filed set, deduplicated by file
id across the thread's deliveries, drafting_revise_units.py) and as ``files``
(role ``draft`` or ``attorney_notes``) for any other class, plus ``notes`` (the
newest attorney notes) when a set delivery filed them. Each is fetched by id as
the firm has it now, whoever filed it, so a revision of the old lane's draft is
the same as one of ours.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from workrunner_adapters.seat_calls import SeatCall


def delivered_of(revise: dict[str, Any]) -> dict[str, str]:
    """A revise block's delivered documents: file id -> the name it was filed under."""
    rows = [*(revise.get("units") or []), *(revise.get("files") or [])]
    if isinstance(revise.get("notes"), dict):
        rows.append(revise["notes"])
    return {str(r["file_id"]): Path(str(r["name"])).name for r in rows if r.get("file_id") and r.get("name")}


def lay_out_delivered(seat: SeatCall, job: dict[str, Any], inputs: Path) -> dict[str, Any] | None:
    """A revision's delivered documents fetched by id as the firm has them now; None when any could not be.

    Kept beside them (``delivered.json``): each name's file id and the sha256 it was read at, which a new
    version must still find on the matter before it is sent (seat_calls ``file_version``).
    """
    revise, kept = job["revise"], inputs / "delivered.json"
    if kept.exists():
        return json.loads(kept.read_text())
    named = delivered_of(revise)
    folder = inputs / "delivered"
    folder.mkdir(parents=True, exist_ok=True)
    got = seat("pull_files", {"matter_id": job["matter_id"], "files": named, "dest": str(folder)})
    if not got.get("ok") or not named:
        return None
    shas = got["sha256"]
    files = {name: {"file_id": fid, "base_sha256": shas[fid]} for fid, name in named.items()}
    out = {"folder_id": str(revise.get("folder_id") or ""), "files": files}
    kept.write_text(json.dumps(out, indent=1))
    return out
