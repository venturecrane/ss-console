"""The client's practice system as the runner sees it, for one seat job: reads and filing on its matter.

Reads are the folders the driver laid out (seat_job ``lay_out``). Filing puts
each document on the job's own matter and reads it back by sha256; any other
matter is refused before the seat is called. On a revision a document that
``revises`` a delivered one is filed as a new version of that file id, in
place (seat_calls ``file_version``); any other is filed new in the delivered
folder. The read-back answers in the payload's own terms, ``revises`` and
``role`` included, since the runner compares the two whole
(workrunner/core/effects.py ``_confirm``).
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any

from workrunner.core.kept import read_kept
from workrunner.core.spend import parse_call_idem_key
from workrunner.ports.errors import ReceiverError
from workrunner_adapters.rehearse_job import library_counts
from workrunner_adapters.seat_calls import SeatCall

#: A filing that failed before any byte reached the seat's connector: safe to try again.
NOTHING_SENT = ("spool_failed", "no_such_op")


class SeatDoorway:
    """The client's practice system as the runner sees it: folders laid out for reads, filing on one matter."""

    def __init__(
        self,
        *,
        seat: SeatCall,
        matter: str,
        matter_id: str,
        folders: dict[str, Path],
        home: Path,
        folder: str = "",
        delivered: dict[str, Any] | None = None,
    ) -> None:
        self.seat, self.matter, self.matter_id, self.folders, self.home = seat, matter, matter_id, folders, home
        self.receipts = home / "filed.json"
        #: The name a new folder is made under; a revision files into its delivered folder instead.
        self.folder = folder
        #: A revision's delivered documents: {"folder_id", "files": {file id: {"name", "base_sha256"}}}.
        self.delivered = delivered

    def read(self, target: str, query: dict[str, Any]) -> Any:
        if target == "library" and query.get("matter") == self.matter:
            return library_counts(self.folders)
        if query.get("matter") != self.matter or target not in self.folders:
            raise KeyError(f"no read {target!r} for this job's matter")
        return {"path": str(self.folders[target])}

    def _held(self) -> dict[str, Any]:
        return json.loads(self.receipts.read_text()) if self.receipts.exists() else {}

    def perform(self, idem_key: str, verb: str, target: str, payload: dict[str, Any]) -> dict[str, Any]:
        if verb != "file_document" or target != self.matter or payload.get("matter") != self.matter:
            raise ReceiverError("refused: a filing for another matter, or not a filing")
        data = read_kept(self.home / "state", parse_call_idem_key(idem_key)[0], payload)
        held = self._held()
        with tempfile.TemporaryDirectory(dir=self.home) as scratch:
            path = Path(scratch) / Path(str(payload["name"])).name
            path.write_bytes(data)
            got = self._file(held, payload, path)
        if not got.get("ok") and got.get("error") in NOTHING_SENT:
            raise ReceiverError(f"filing {got.get('error')}")  # nothing reached the matter: the runner may try again
        if not got.get("ok"):
            # It may be on the matter and was not proven there: never sent again, and the read-back
            # below cannot match, so a person looks (help), never a second copy.
            got = {**got, "name": path.name, "bytes": len(data), "sha256": "unproven"}
        held[idem_key] = {k: got.get(k) for k in ("folder_id", "file_id", "name", "bytes", "sha256")}
        held[idem_key]["role"] = "attorney_notes" if payload.get("role") == "attorney_notes" else "draft"
        # What the payload said, kept so the read-back answers in its terms: the name the document was
        # made under (a new version keeps the file's own name on the matter), and its revises and role.
        held[idem_key]["document"] = path.name
        held[idem_key]["echo"] = {k: payload[k] for k in ("revises", "role") if k in payload}
        self.receipts.write_text(json.dumps(held, indent=1))
        return held[idem_key]

    def _file(self, held: dict[str, Any], payload: dict[str, Any], path: Path) -> dict[str, Any]:
        """One document onto the matter: a new version of the delivered file it revises, else a new file."""
        revises = payload.get("revises")
        if self.delivered is not None and revises:
            # The drafter names the laid-out file; each name stands for one file id (seat_revise.py).
            ids = [fid for fid, e in self.delivered["files"].items() if e["name"] == str(revises)]
            if len(ids) != 1:
                # Names no delivered document: nothing is sent, and the unmatched read-back opens help.
                return {"ok": False, "error": "revises_unknown"}
            entry = self.delivered["files"][ids[0]]
            args = {"matter_id": self.matter_id, "file_id": ids[0], "base_sha256": entry["base_sha256"]}
            return self.seat("file_version", {**args, "path": str(path)})
        # A revision's new file goes in the folder its delivery was recorded in, not wherever staff have
        # since moved a revised file; a fresh draft's go in the one folder its first filing made.
        if self.delivered is not None:
            folder = str(self.delivered["folder_id"])
        else:
            folder = next((r["folder_id"] for r in held.values() if r.get("folder_id")), "")
        args = {"matter_id": self.matter_id, "folder_id": folder, "folder_name": self.folder}
        return self.seat("file", {**args, "name": path.name, "path": str(path)})

    def lookup(self, idem_key: str) -> dict[str, Any] | None:
        return self._held().get(idem_key)

    def read_back(self, idem_key: str, receipt: dict[str, Any]) -> dict[str, Any]:
        """The filing as the seat read it back, in the payload's own terms; a changed sha256 is a mismatch."""
        name = receipt.get("document") or receipt["name"]
        held = {"name": name, "sha256": receipt["sha256"], "size": receipt["bytes"], "matter": self.matter}
        return {**held, **(receipt.get("echo") or {})}
