"""Files SMD added by hand to a chronology already delivered, recorded as an addition to that delivery.

2026-12-10: a chronology the firm's workspace delivered reached the firm with no exhibits, and SMD filed the
exhibits by hand. The delivery record step (``tasks.medchron.deliver_by_smd --addition``) refused a task already
delivered, so the hand fix had no delivery record. An addition is a same-state record on the delivered row carrying
``delivery_addition``: the row's ``delivery_json`` keeps its original record whole (its files, exhibits,
covered set, pages, cost and bar unchanged) and gains one entry under ``additions``.

* Only a delivered row takes one, and it never moves the row's state, pages, cost or coverage.
* The same addition recorded again (a lost answer's repeat) changes nothing; one that names a file the
  delivery or an earlier addition already holds, with other files, is refused.
* Its audit row is ``MEDCHRON_DELIVERY_ADDED`` (ids, sizes, hashes and names), never a second
  ``MEDCHRON_TASK_DELIVERED``: the firm's feed and SMD's monitors read that as a delivery.
"""

from __future__ import annotations

import json
import re
from typing import Any

#: The record field that carries an addition.
FIELD = "delivery_addition"
#: The audit type of an addition (declared in adapter/audit_log.py and the vocabulary contract).
ADDED_AUDIT_TYPE = "MEDCHRON_DELIVERY_ADDED"
_SHA256 = re.compile(r"\A[0-9a-f]{64}\Z")


def _file(f: Any) -> dict[str, Any]:
    if not isinstance(f, dict) or not str(f.get("file_id") or "").strip():
        raise ValueError("every added file needs its file_id")
    size = f.get("bytes")
    if not isinstance(size, int) or isinstance(size, bool) or size <= 0:
        raise ValueError("every added file needs its read-back size in bytes")
    sha = str(f.get("sha256") or "")
    if not _SHA256.match(sha):
        raise ValueError("every added file needs its read-back sha256")
    return {"file_id": str(f["file_id"]).strip(), "name": str(f.get("name") or ""), "bytes": size, "sha256": sha}


def checked(addition: Any) -> dict[str, Any]:
    """The addition as stored: ``{files, exhibits, by}``. ValueError on any other shape."""
    if not isinstance(addition, dict):
        raise ValueError("delivery_addition must be an object")
    files = addition.get("files")
    if not isinstance(files, list) or not files:
        raise ValueError("delivery_addition.files must list the files added")
    clean = [_file(f) for f in files]
    ids = [f["file_id"] for f in clean]
    if len(set(ids)) != len(ids):
        raise ValueError("delivery_addition.files names one file twice")
    exhibits = addition.get("exhibits") or []
    if not isinstance(exhibits, list) or not all(isinstance(x, str) and x in ids for x in exhibits):
        raise ValueError("delivery_addition.exhibits must name added files by their file ids")
    by = str(addition.get("by") or "").strip()
    if not by:
        raise ValueError("delivery_addition.by must say who added the files")
    return {"files": clean, "exhibits": list(exhibits), "by": by[:160]}


def _held_ids(delivery: dict[str, Any]) -> set[str]:
    """Every file id the delivery and its additions already hold."""
    held = {str(f.get("file_id")) for f in delivery.get("files") or [] if isinstance(f, dict)}
    held |= {str(x) for x in delivery.get("exhibits") or []}
    for a in delivery.get("additions") or []:
        held |= {str(f.get("file_id")) for f in (a or {}).get("files") or [] if isinstance(f, dict)}
    return held


def added(delivery_json: str | None, addition: Any) -> tuple[str, bool]:
    """The row's ``delivery_json`` with ``addition`` added, and whether it was new: the same addition already
    there is no change. ValueError when the row has no delivery record or the addition overlaps it."""
    try:
        delivery = json.loads(delivery_json or "")
    except ValueError:
        delivery = None
    if not isinstance(delivery, dict):
        raise ValueError("the delivered row has no delivery record to add to")
    add = checked(addition)
    prior = [a for a in delivery.get("additions") or [] if isinstance(a, dict)]
    if any(a.get("files") == add["files"] for a in prior):
        return json.dumps(delivery, sort_keys=True), False
    overlap = sorted(_held_ids(delivery) & {f["file_id"] for f in add["files"]})
    if overlap:
        raise ValueError(f"file {overlap[0]} is already part of this delivery; nothing was added")
    return json.dumps({**delivery, "additions": [*prior, add]}, sort_keys=True), True


def audit_meta(addition: dict[str, Any]) -> dict[str, Any]:
    """The addition's audit fields: each file's id, name, size and hash, and who added them."""
    files = [{k: f.get(k) for k in ("file_id", "name", "bytes", "sha256")} for f in addition.get("files") or []]
    return {"added_files": files[:50], "added_by": addition.get("by")}


__all__ = ["ADDED_AUDIT_TYPE", "FIELD", "added", "audit_meta", "checked"]
