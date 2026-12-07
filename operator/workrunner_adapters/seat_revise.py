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

A DOCUMENT IS ITS FILE ID. Each is kept by its file id from the envelope to
the new version (``delivered-by-id.json``: id -> the name it is laid out under
and the sha256 it was read at). The drafter sees only names, in the
``delivered`` folder, and names the one a document revises, so each laid-out
name must stand for exactly one file id. Two delivered documents under one
name (one thread holding two deliveries of one set, 2026-12-06: both
"Responses SI 1.docx", their ids and folders different) cannot be told apart
by the drafter, so the run ends ``revise_ambiguous_delivery`` before anything
is fetched or written, never picking one.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from workrunner_adapters.seat_calls import SeatCall

AMBIGUOUS = "revise_ambiguous_delivery"
#: Named for its keying: a file from before the id keying (keyed by name) is never read as this one.
KEPT = "delivered-by-id.json"


def delivered_of(revise: dict[str, Any]) -> dict[str, str]:
    """A revise block's delivered documents: file id -> the name it was filed under."""
    rows = [*(revise.get("units") or []), *(revise.get("files") or [])]
    if isinstance(revise.get("notes"), dict):
        rows.append(revise["notes"])
    return {str(r["file_id"]): Path(str(r["name"])).name for r in rows if r.get("file_id") and r.get("name")}


def shared_names(named: dict[str, str]) -> list[str]:
    """Names more than one file id would be laid out under (compared as a case-blind file system would)."""
    seen: dict[str, int] = {}
    for name in named.values():
        seen[name.casefold()] = seen.get(name.casefold(), 0) + 1
    return sorted(n for n, count in seen.items() if count > 1)


def lay_out_delivered(seat: SeatCall, job: dict[str, Any], inputs: Path) -> dict[str, Any]:
    """A revision's delivered documents fetched by id as the firm has them now.

    Returns {"folder_id", "files": {file id: {"name", "base_sha256"}}}, or {"error": code} when they
    could not all be laid out. The sha256 is what a new version must still find on the matter before it
    is sent (seat_calls ``file_version``).
    """
    revise, kept = job["revise"], inputs / KEPT
    if kept.exists():
        return json.loads(kept.read_text())
    named = delivered_of(revise)
    if not named:
        return {"error": "revise_nothing_delivered"}
    if shared_names(named):
        return {"error": AMBIGUOUS}
    folder = inputs / "delivered"
    folder.mkdir(parents=True, exist_ok=True)
    got = seat("pull_files", {"matter_id": job["matter_id"], "files": named, "dest": str(folder)})
    if not got.get("ok"):
        return {"error": f"revise_{got.get('error') or 'not_pulled'}"}
    shas = got["sha256"]
    files = {fid: {"name": name, "base_sha256": shas[fid]} for fid, name in named.items()}
    out = {"folder_id": str(revise.get("folder_id") or ""), "files": files}
    kept.write_text(json.dumps(out, indent=1))
    return out
