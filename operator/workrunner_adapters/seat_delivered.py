"""The ``pull_files`` op: a revision's delivered documents by file id, as the firm has them now.

Mixed into RealSeat (seat_calls.py), which gives it ``_ssh_seat`` and, through KeptOps, ``_script`` and
``_audit_paths``. The matter is listed once; with ``lineage`` (seat_revise.py) a delivered file the firm
replaced, or has one newer copy of, is read from that copy (revise_lineage.py), and the answer names it in
``current``. Each file is laid out under the name asked and its sha256 is answered by the id asked.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
from typing import Any

from workrunner_adapters import revise_lineage


class DeliveredOps:
    """Mixed into RealSeat."""

    def op_pull_files(
        self, matter_id: str, files: dict[str, str], dest: str, lineage: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """``files``: file id -> the name to lay it out under. Answers each file's sha256 as fetched now, keyed
        by the id asked; with ``lineage``, a file the firm replaced is read from its copy (``current``)."""
        from jobs.matter import pull  # pyright: ignore[reportMissingImports] - the jobs runner, from this checkout

        if len({Path(n).name.casefold() for n in files.values()}) != len(files):
            return {"ok": False, "error": "ambiguous_delivery"}  # two ids, one path: never one over the other
        seat = self._ssh_seat()  # type: ignore[attr-defined]
        listing = seat.list_files(matter_id)
        found = revise_lineage.resolve(lineage, listing, self._operator_filed) if lineage else {"current": {}}
        if "error" in found:
            return {"ok": False, "error": found["error"]}
        current: dict[str, dict[str, str]] = found["current"]
        read_from = {fid: current[fid]["file_id"] if fid in current else fid for fid in files}
        wanted = set(read_from.values())
        targets = [pull.target(f) for f in listing if not f.get("deleted") and str(f["id"]) in wanted]
        work = Path(dest).parent / ".pull-delivered"
        fetched = pull.fetch_all(seat, matter_id, targets, work, lambda _line: None)
        rows = {str(r["id"]): r for r in fetched if r.get("ok") and r.get("path")}
        got = {}
        for file_id, name in files.items():
            row = rows.get(read_from[file_id])
            if row is None:
                return {"ok": False, "error": "delivered_file_missing"}
            data = Path(row["path"]).read_bytes()
            (Path(dest) / Path(name).name).write_bytes(data)
            got[file_id] = hashlib.sha256(data).hexdigest()
        shutil.rmtree(work, ignore_errors=True)
        return {"ok": True, "sha256": got, **({"current": current} if current else {})}

    def _operator_filed(self, ids: set[str]) -> set[str] | None:
        """Of ``ids``, those an Operator delivery proved it filed (revise_lineage ``OPERATOR_FILED_SCRIPT``), read
        only; None when the seat's audit db could not be read."""
        paths = json.dumps(self._audit_paths())  # type: ignore[attr-defined]
        got = self._script(revise_lineage.OPERATOR_FILED_SCRIPT, paths, json.dumps(sorted(ids)), what="proofs")  # type: ignore[attr-defined]
        return {str(i) for i in got.get("ids") or []} if got.get("ok") else None
