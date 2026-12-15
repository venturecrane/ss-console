"""The ``pull_files`` op: a revision's delivered documents by file id, as the firm has them now.

Mixed into RealSeat (seat_calls.py), which gives it ``_ssh_seat`` and, through KeptOps, ``_script`` and
``_audit_paths``. The matter is listed once; with ``lineage`` (seat_revise.py) a delivered file the firm
deleted and replaced with its own copy is read from that copy (revise_lineage.py: found by name, kept only
when its words are ours), and the answer names it in ``current``. Each file is laid out under the name asked
and its sha256 is answered by the id asked.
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
        by the id asked; with ``lineage``, a gone document is read from the firm's copy of it (``current``),
        and a gone note, exhibit or index (revise_lineage ``REFERENCE_ROLES``) from the bytes we filed
        (``gone``), or left out when those are kept nowhere: the revision changes none of them."""
        if len({Path(n).name.casefold() for n in files.values()}) != len(files):
            return {"ok": False, "error": "ambiguous_delivery"}  # two ids, one path: never one over the other
        work = Path(dest).parent / ".pull-delivered"
        listing = self._ssh_seat().list_files(matter_id)  # type: ignore[attr-defined]
        read: dict[str, list[str] | None] = {}

        def same(fid: str, ids: list[str]) -> list[str] | None:
            mine = self._delivered_bytes(matter_id, (lineage or {})["files"][fid], fid, listing, work)
            if "parties" not in read:  # read once, and only when a copy is weighed
                read["parties"] = self._party_names(matter_id)
            parties = read["parties"]
            if mine is None or parties is None:
                return None
            got = self._fetched(matter_id, listing, set(ids), work)
            return [i for i in ids if i in got and revise_lineage.same_document(mine, got[i], parties)]

        found = revise_lineage.resolve(lineage, listing, self._ours_made, same) if lineage else {"current": {}}
        if "error" in found:
            shutil.rmtree(work, ignore_errors=True)
            return {"ok": False, "error": found["error"]}
        current: dict[str, dict[str, str]] = found["current"]
        gone = [f for f in found.get("gone") or [] if f in files]
        read_from = {fid: current[fid]["file_id"] if fid in current else fid for fid in files if fid not in gone}
        fetched = self._fetched(matter_id, listing, set(read_from.values()), work)
        as_filed = {f: self._delivered_bytes(matter_id, (lineage or {})["files"][f], f, listing, work) for f in gone}
        got = {}
        for file_id, name in files.items():
            if file_id in gone:
                data = as_filed[file_id]
                if data is not None:  # read as we filed it; kept nowhere, it is left out, never a hold
                    (Path(dest) / Path(name).name).write_bytes(data)
                    got[file_id] = hashlib.sha256(data).hexdigest()
                continue
            data = fetched.get(read_from[file_id])
            if data is None:
                return {"ok": False, "error": "delivered_file_missing"}
            (Path(dest) / Path(name).name).write_bytes(data)
            got[file_id] = hashlib.sha256(data).hexdigest()
        shutil.rmtree(work, ignore_errors=True)
        laid_gone = sorted(f for f in gone if f in got)
        return {"ok": True, "sha256": got, **({"current": current} if current else {}),
                **({"gone": laid_gone} if laid_gone else {})}  # fmt: skip

    def _fetched(self, matter_id: str, listing: list[dict[str, Any]], ids: set[str], work: Path) -> dict[str, bytes]:
        """The live listed files of ``ids``, fetched over https by the jobs runner's own pull: id -> bytes."""
        from jobs.matter import pull  # pyright: ignore[reportMissingImports] - the jobs runner, from this checkout

        targets = [pull.target(f) for f in listing if not f.get("deleted") and str(f["id"]) in ids]
        here = work / hashlib.sha256(",".join(sorted(ids)).encode()).hexdigest()[:12]  # one pull's own folder
        rows = pull.fetch_all(self._ssh_seat(), matter_id, targets, here, lambda _line: None)  # type: ignore[attr-defined]
        return {str(r["id"]): Path(r["path"]).read_bytes() for r in rows if r.get("ok") and r.get("path")}

    def _delivered_bytes(
        self, matter_id: str, ours: dict[str, Any], fid: str, listing: list[dict[str, Any]], work: Path
    ) -> bytes | None:
        """What we filed as ``fid``: the copy this workspace kept of those exact bytes (readiness_asof), else the
        file itself if the matter still serves it. None when neither can be had."""
        from workrunner_adapters import readiness_asof

        sha, size = str(ours.get("sha256") or ""), str(ours.get("size") or "")
        sizes = {sha: int(size)} if size.isdigit() else {}
        data = readiness_asof.as_filed(sha, sizes, readiness_asof.Where()) if sha else None
        if data is not None:
            return data
        try:
            from jobs.matter import pull  # pyright: ignore[reportMissingImports] - the jobs runner

            row = next((r for r in listing if str(r.get("id")) == fid), {"id": fid, "name": ours.get("name")})
            here = work / f"ours-{hashlib.sha256(fid.encode()).hexdigest()[:12]}"
            seat = self._ssh_seat()  # type: ignore[attr-defined]
            rows = pull.fetch_all(seat, matter_id, [pull.target(row)], here, lambda _line: None)
        except Exception:  # noqa: BLE001 - a deleted file the matter no longer serves: not readable, never guessed
            return None
        fetched = [Path(r["path"]).read_bytes() for r in rows if r.get("ok") and r.get("path")]
        return fetched[0] if fetched and (not sha or hashlib.sha256(fetched[0]).hexdigest() == sha) else None

    def _party_names(self, matter_id: str) -> list[str] | None:
        """The matter's party names as its party records hold them (seat_order ``PARTIES_SCRIPT``, the request
        planner's own read), read only; None when they could not be read."""
        from workrunner_adapters.seat_order import PARTIES_SCRIPT

        got = self._connector(PARTIES_SCRIPT, matter_id)  # type: ignore[attr-defined]
        if not got.get("ok"):
            return None
        return [str(p["name"]) for p in got.get("parties") or [] if isinstance(p, dict) and p.get("name")]

    def _ours_made(self, ids: set[str], jobs: set[str]) -> set[str] | None:
        """Of ``ids``, those we wrote (revise_lineage ``OURS_SCRIPT``), read only; None when the seat's audit db
        could not be read or a delivery of ``jobs`` has a failed proof (what it filed is not known)."""
        paths = json.dumps(self._audit_paths())  # type: ignore[attr-defined]
        args = (paths, json.dumps(sorted(ids)), json.dumps(sorted(jobs)))
        got = self._script(revise_lineage.OURS_SCRIPT, *args, what="proofs")  # type: ignore[attr-defined]
        if not got.get("ok") or got.get("unproven"):
            return None
        return {str(i) for i in got.get("ids") or []}
