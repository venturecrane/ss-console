"""The facts a hand-over works from: every document on the matter tied to its request, read back now (the
hand-over re-plan, item 1).

A hand-over never resumes the job it took over. It does the whole request again, and code tells it which
documents are already on the matter for it, at the bytes they hold now. This module builds that list,
``request/on_matter.json``, one row per document:

    {"id", "name", "role", "bytes", "sha256_now", "from": "before_request" | "this_request", "sha256_before"?}

The ids come from three places only, and nothing else is inferred from them:

* the thread's proven deliveries before this request (the row's ``delivered``): ``before_request``;
* the job taken over's own delivery record on the seat (``original.files``) and its filing record on this
  workspace (its ``filed.json``, as SeatDoorway writes it): ``this_request``. A filing cut short whose file id is
  known (a new version of a named file) is read back like any other; one with no file id (a new file cut short,
  or a record that cannot be read) ends the hand-over before any spend: nothing can say whether it is on the
  matter, and a second copy beside it is never made on a guess.

Every id is read back in one seat call (``pull_files``, through ``seat_revise.lay_out_delivered``), which lays
the documents out in ``delivered/`` under unique names and records the sha each was read at, the sha a new
version must still find before it is sent. A delivered document whose bytes now equal a this-request record's
was versioned for this request: it is ``this_request``, its delivered sha kept as ``sha256_before``. Identity is
(id, sha), never a name or a role.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from workrunner_adapters.seat_calls import SeatCall
from workrunner_adapters.seat_home import write_whole
from workrunner_adapters.seat_revise import lay_out_delivered

FACTS = "on_matter.json"
BEFORE, THIS = "before_request", "this_request"


class Unknown(ValueError):
    """A filing for this request whose outcome cannot be read: the hand-over ends before any spend."""


def this_request(home_root: Path, original: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """File id -> what the job taken over recorded of its filing for this request (``name``, ``role``,
    ``folder_id``, ``sha256``: "" when unproven). Raises :class:`Unknown` for a filing with no file id."""
    out: dict[str, dict[str, Any]] = {}
    for f in original.get("files") or []:
        if isinstance(f, dict) and f.get("file_id"):
            out[str(f["file_id"])] = {k: f.get(k) for k in ("name", "role", "folder_id", "sha256")}
    job = str(original.get("job_id") or "")
    path = home_root / job / "filed.json" if job else None
    if path is None or not path.exists():
        return out
    try:
        receipts = json.loads(path.read_text() or "{}")
    except (OSError, ValueError) as exc:
        raise Unknown("the job's filing record cannot be read") from exc
    for r in receipts.values() if isinstance(receipts, dict) else []:
        fid = str(r.get("file_id") or r.get("version_of") or "") if isinstance(r, dict) else ""
        if not fid:
            raise Unknown("a filing of the job was cut short before it had a file id")
        sha = str(r.get("sha256") or "")
        out[fid] = {
            "name": r.get("document") or r.get("name"),
            "role": r.get("role"),
            "folder_id": r.get("folder_id"),
            "sha256": "" if sha == "unproven" else sha,
        }
    return out


def lay_out(
    seat: SeatCall, matter_id: str, before: list[dict[str, Any]], mine: dict[str, dict[str, Any]], inputs: Path
) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    """(the facts rows, the doorway's delivered record or None when there are none), written once to
    ``<inputs>/request/on_matter.json``. Raises :class:`Unknown` when a document cannot be read back."""
    earlier = {str(f["file_id"]): f for f in before if isinstance(f, dict) and f.get("file_id")}
    files = []
    for fid in [*earlier, *(f for f in mine if f not in earlier)]:
        said = earlier.get(fid) or mine[fid]
        name = Path(str(said.get("name") or "")).name
        if not name:
            raise Unknown("a document for this request is recorded with no name")
        role = {"role": str(said["role"])} if said.get("role") else {}
        files.append({"file_id": fid, "name": name, "folder_id": str(said.get("folder_id") or ""), **role})
    if not files:
        return [], None
    (inputs / "request").mkdir(parents=True, exist_ok=True)
    delivered = lay_out_delivered(seat, {"matter_id": matter_id, "revise": {"files": files, "folder_id": ""}}, inputs)
    if "error" in delivered:
        raise Unknown(str(delivered["error"]))
    rows = []
    for fid, e in delivered["files"].items():
        now = str(e["base_sha256"])
        done_here = fid in mine and (fid not in earlier or mine[fid].get("sha256") == now)
        row = {"id": fid, "name": e["name"], "role": e.get("role") or "", "bytes": e.get("bytes"),
               "sha256_now": now, "from": THIS if done_here else BEFORE}  # fmt: skip
        if fid in earlier:
            row["delivered_before"] = True  # it changes only through proven changes (manifest.refusals)
        if done_here and fid in earlier and earlier[fid].get("sha256"):
            row["sha256_before"] = str(earlier[fid]["sha256"])
        rows.append(row)
    write_whole(inputs / "request" / FACTS, json.dumps(rows, indent=1))
    return rows, delivered


__all__ = ["BEFORE", "FACTS", "THIS", "Unknown", "lay_out", "this_request"]
