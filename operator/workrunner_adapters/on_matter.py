"""The facts a hand-over works from: every document on the matter tied to its request, read back now (the
hand-over re-plan, item 1).

A hand-over never resumes the job it took over. It does the whole request again, and code tells it which
documents are already on the matter for it, at the bytes they hold now. This module builds that list,
``request/on_matter.json``, one row per document:

    {"id", "name", "role", "bytes", "sha256_now", "from": "before_request" | "this_request", "sha256_before"?}

The ids come from three places only, and nothing else is inferred from them:

* the thread's deliveries before this request (the row's ``delivered``, from every delivery record:
  ``workspace_broker/thread_deliveries.py``): ``before_request`` while the bytes are the ones delivered;
* the job taken over's own delivery record on the seat (``original.files``) and its filing record on this
  workspace (its ``filed.json``, as SeatDoorway writes it): ``this_request``. A filing cut short whose file id is
  known (a new version of a named file) is read back like any other; one with no file id (a new file cut short,
  or a record that cannot be read) ends the hand-over before any spend: nothing can say whether it is on the
  matter, and a second copy beside it is never made on a guess.

Every id is read back in one seat call (``pull_files``, through ``seat_revise.lay_out_delivered``), which lays
the documents out in ``delivered/`` under unique names and records the sha each was read at, the sha a new
version must still find before it is sent. A document delivered earlier whose bytes now are not the ones
delivered (or whose delivered sha is not known) changed for this request: it is ``this_request`` with its
delivered sha as ``sha256_before``, and its earlier bytes are found by that sha in the earlier delivery's own job
home and laid out in ``before/`` for the second reader; not found, the hand-over ends before any spend. Identity
is (id, sha), never a name or a role.
"""

from __future__ import annotations

import hashlib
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
    seat: SeatCall,
    matter_id: str,
    before: list[dict[str, Any]],
    mine: dict[str, dict[str, Any]],
    inputs: Path,
    home_root: Path | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    """(the facts rows, the doorway's delivered record or None when there are none), written once to
    ``<inputs>/request/on_matter.json``. ``before`` is the thread's deliveries before this request
    (``workspace_broker/thread_deliveries.py``), each with the sha it was delivered at and the delivery that filed
    it. Raises :class:`Unknown` when a document cannot be read back, or when one delivered earlier has changed
    since (or cannot be compared) and its earlier bytes are not at hand for the reader."""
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
        row = {"id": fid, "name": e["name"], "role": e.get("role") or "", "bytes": e.get("bytes"),
               "sha256_now": now, "from": THIS if fid in mine else BEFORE}  # fmt: skip
        if fid in earlier:
            # Delivered earlier: it changes only through proven changes (manifest.refusals), and it is THIS
            # request's when its bytes are not the ones delivered, whoever changed it and whatever the job's
            # own record says. Its earlier bytes go to the reader as its BEFORE, found by their sha.
            row["delivered_before"] = True
            was = str(earlier[fid].get("sha256") or "")
            if was != now:
                row |= {"from": THIS, "sha256_before": was}
                _before_copy(home_root, earlier[fid], was, inputs / BEFORE_DIR / e["name"])
        rows.append(row)
    write_whole(inputs / "request" / FACTS, json.dumps(rows, indent=1))
    return rows, delivered


#: Where the earlier bytes of a document changed since its delivery are laid out, for the second reader.
BEFORE_DIR = "before"
#: The most files one earlier delivery's home is searched through, and the largest one read.
SEARCH_MAX, READ_MAX = 2000, 64 * 1024 * 1024


def _before_copy(home_root: Path | None, found: dict[str, Any], sha: str, dest: Path) -> None:
    """The earlier bytes of a delivered document, by their sha, from the earlier delivery's own job home on this
    workspace (Smokeball serves no older version: ``library_store.py``, ``fetch_version``). Raises
    :class:`Unknown` when the sha is not known or the bytes are not found: the hand-over ends before any spend."""
    job = str(found.get("delivery") or "")
    name = str(found.get("name") or "a delivered document")
    if not sha or home_root is None or not job or "/" in job or job.startswith("."):
        raise Unknown(f"{name} changed since its delivery and its earlier bytes cannot be found")
    if dest.exists() and hashlib.sha256(dest.read_bytes()).hexdigest() == sha:
        return
    for n, path in enumerate(p for p in sorted((home_root / job).rglob("*")) if p.is_file() and not p.is_symlink()):
        if n >= SEARCH_MAX:
            break
        if path.stat().st_size <= READ_MAX:
            data = path.read_bytes()
            if hashlib.sha256(data).hexdigest() == sha:
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(data)
                return
    raise Unknown(f"{name} changed since its delivery and its earlier bytes are not on this workspace")


__all__ = ["BEFORE", "BEFORE_DIR", "FACTS", "THIS", "Unknown", "lay_out", "this_request"]
