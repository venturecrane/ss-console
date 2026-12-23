"""The seat's ``pull_files`` op: files of a matter, each by its own id, never through a listing of the matter.

WHY (2026-12-16). The downloader keeps one copy of the same bytes: a byte duplicate's row is ok and names the file
it repeats, with no path of its own. Read as a file that did not come, it refused its whole batch, naming nothing;
and the download folder a refusal left behind remembered the first copy, so the next try, of that file alone, was
refused again. Every reader here takes a row's bytes through :func:`with_paths`, and each call downloads into a
folder of its own, gone when it ends (two fetches at once never take each other's files either).

An id that did not come is named with its reason (seat_errors ``why_not_read``). Each file's details are read by id
(``META_BATCH`` ids to one connector call): a listing of a matter of 46,024 files took 188 s for every fetch.

Mixed into RealSeat (seat_calls.py), which supplies ``_connector`` and ``_ssh_seat``.
"""

from __future__ import annotations

import re
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any

from workrunner_adapters.seat_errors import SeatUnreachable, why_not_read

#: Ids to one connector call: their text stays far under a command line's limit, the reads under the call's bound.
META_BATCH = 40
#: The shape of a file id. An id goes into a request's path and a comma list, so anything else is no file's id.
FILE_ID = re.compile(r"[A-Za-z0-9_-]{1,100}")
#: What a caller that needs every file is answered when one did not come (the revision's and the records' code).
MISSING = "delivered_file_missing"
#: What it is answered when all that stopped it was a file's details not read for a reason time fixes: the seat's
#: unreachable code (seat_errors ``UNREACHABLE``), so it waits and comes back, and never reads the file as gone.
NOT_READ = "seat_unreachable:file_details_not_read"

#: Each file's own record by id, the fields a listing row carries (jobs/seat.py ``normalize_file``). One id the
#: vendor refuses is that id's row, never the batch's.
FILES_META_SCRIPT = """
import json, sys, time
from smokeball_connector.client import build_client_from_env
mid, fids = sys.argv[1:3]
KEYS = ("name", "fileName", "sizeBytes", "size", "fileExtension", "folder", "dateCreated", "dateModified", "isDeleted")
c, out = build_client_from_env(), []
for fid in fids.split(","):
    try:
        m = c.request("GET", "/matters/" + mid + "/documents/files/" + fid) or {}
        out.append({"id": fid, "file": {k: m.get(k) for k in KEYS} if m else None})
    except Exception as exc:
        out.append({"id": fid, "status": getattr(exc, "status", None)})
    time.sleep(0.25)
print("@@SEAT@@" + json.dumps({"ok": True, "files": out}))
"""


#: Refusals a second read can clear: the vendor's rate limit, a timeout, and a token being renewed. Any other 4xx is
#: the file's own, said once: one of GONE is a file the matter does not hold by that id, the rest are refused.
PASSING = frozenset({401, 408, 429})
GONE = frozenset({400, 404, 410})


def _failed(fid: str, status: Any) -> dict[str, Any]:
    """A file's failed row, a permanent refusal as the 404 or 403 the downloader never asks again."""
    if status in GONE:
        status = 404
    elif isinstance(status, int) and 400 <= status < 500 and status not in PASSING:
        status = 403
    return {
        "id": fid,
        "ok": False,
        "http_status": status,
        "error": f"HTTP {status}",
        "passing": status not in (403, 404),
    }


def with_paths(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The downloader's rows, each ok row with the ``path`` of its bytes: a byte duplicate's is its original's
    (jobs/matter/pull.py ``resolve``)."""
    from jobs.matter import pull  # pyright: ignore[reportMissingImports] - the jobs runner, from this checkout

    by_id = {str(r["id"]): r for r in rows}
    return [{**r, "path": str(pull.resolve(by_id, str(r["id"])) or "")} if r.get("ok") else r for r in rows]


class PullOps:
    """``pull_files``; mixed into RealSeat."""

    def _details(self, matter_id: str, ids: list[str]) -> dict[str, dict[str, Any]]:
        """Each id's listing-shaped row, or its failed row: one the matter does not hold, or holds deleted, is a 404."""
        from jobs.seat import normalize_file  # pyright: ignore[reportMissingImports] - the jobs runner, from this checkout

        out = {fid: _failed(fid, 404) for fid in ids if not FILE_ID.fullmatch(fid)}
        asked = [fid for fid in ids if fid not in out]
        for n in range(0, len(asked), META_BATCH):
            batch = asked[n : n + META_BATCH]
            got = self._connector(FILES_META_SCRIPT, matter_id, ",".join(batch))  # type: ignore[attr-defined]
            if not got.get("ok"):
                raise SeatUnreachable("no file details from the seat")
            for r in got["files"]:
                fid = str(r["id"])
                row = normalize_file({**r["file"], "id": fid}) if r.get("file") else None
                out[fid] = (
                    row if row and not row["deleted"] else _failed(fid, r.get("status") if "status" in r else 404)
                )
        return out

    def _by_id(self, matter_id: str, ids: list[str], work: Path, partial: bool) -> dict[str, dict[str, Any]]:
        """Each id's pulled row (jobs/matter/pull.py), with ``created``. Details not read for a reason time fixes are
        read again after a pause, RETRY_PASSES times, as the downloader does its files; still not read, the id is
        named, and, to a caller that needs every file (not ``partial``), nothing is downloaded."""
        from jobs.matter import pull  # pyright: ignore[reportMissingImports] - the jobs runner, from this checkout

        rows = self._details(matter_id, ids)
        stopping = getattr(self, "stopping", None)
        for _n in range(pull.RETRY_PASSES):
            again = [fid for fid, r in rows.items() if "ok" in r and pull.retryable(r)]
            if not again or (stopping is not None and stopping()):
                break  # a stopping caller (library_find.pull) gets no further details pass; fetch_all's own retries remain
            time.sleep(pull.RETRY_PAUSE_SECONDS)
            rows.update(self._details(matter_id, again))
        if not partial and any("ok" in r for r in rows.values()):
            return rows
        found = [r for r in rows.values() if "ok" not in r]
        seat = self._ssh_seat()  # type: ignore[attr-defined]
        pulled = pull.fetch_all(seat, matter_id, [pull.target(f) for f in found], work, lambda _line: None)
        for r in with_paths(pulled):
            rows[str(r["id"])] = {**r, "created": rows[str(r["id"])]["created"]}
        return rows

    def op_pull_files(self, matter_id: str, files: dict[str, str], dest: str, partial: bool = False) -> dict[str, Any]:
        """``files``: file id -> the name to lay it out under in ``dest``. Answers each file's ``sha256`` as fetched
        now and when it was ``created`` there, and ``failed``: each id that did not come, with why.

        Without ``partial`` the caller needs every file: one that did not come is ``delivered_file_missing`` and
        nothing is laid out. With it, every file that came is laid out and the rest are only named."""
        if len({Path(n).name.casefold() for n in files.values()}) != len(files):
            return {"ok": False, "error": "ambiguous_delivery"}  # two ids, one path: never one over the other
        folder, got, failed = Path(dest), {}, {}
        with tempfile.TemporaryDirectory(prefix=".pull-files-", dir=folder.parent, ignore_cleanup_errors=True) as work:
            rows = self._by_id(matter_id, list(files), Path(work), partial) if files else {}
            failed = {f: why_not_read(rows[f]) for f in files if "ok" in rows[f] and not rows[f].get("path")}
            if failed and not partial:
                passing = all(rows[f].get("passing") for f in failed)
                return {"ok": False, "error": NOT_READ if passing else MISSING, "failed": failed}
            for fid in [f for f in files if f not in failed]:
                target = folder / Path(files[fid]).name
                try:
                    shutil.copyfile(rows[fid]["path"], target)
                except OSError as exc:
                    target.unlink(missing_ok=True)
                    if not partial:
                        raise
                    failed[fid] = why_not_read({"error": str(exc)})
                    continue
                got[fid] = str(rows[fid]["sha256"])
        return {"ok": True, "sha256": got, "created": {fid: rows[fid]["created"] for fid in got}, "failed": failed}


__all__ = ["FILES_META_SCRIPT", "FILE_ID", "META_BATCH", "MISSING", "NOT_READ", "PullOps", "with_paths"]
