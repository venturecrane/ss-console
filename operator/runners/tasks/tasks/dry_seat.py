"""The seat backend ``dry`` (``TASKS_SEAT=dry``): a task run in a child of a $0 dry sitting reads the real seat and
writes nothing to it.

A task that runs in its own process (the litigation status list on the firm's workspace,
document_deliverables/support/litigation_sitting.py) opens its own seat (seat.py ``open_seat``), so the parent's DrySeat
(document_deliverables/support/dry_sitting.py) never sees its writes. In a dry sitting the parent names this backend:

* every READ goes to the real seat backend underneath (``workspace``: the listing, the folder tree, the mint,
  the https fetch, the connector's GET), unchanged;
* every WRITE (a folder, a file, a new version, a delete, a connector request other than GET) never reaches
  the seat. It is logged as the command it would have sent, one line in ``<out>/seat-writes.log`` (the same
  log the parent's DrySeat writes), and answered in its success shape. A filed file's bytes are copied into
  ``<out>/filed/`` and listed in ``<out>/child-filings.json`` with their size and sha256.

What was written is then read back as the seat would serve it: a folder made here is in the folder tree, a
file filed here is in the matter's listing at its size, and its mint and fetch serve the copied bytes, so the
task's own read-back by hash runs and passes on exactly what it filed, never on a guess.

``TASKS_DRY_OUT`` names the out folder; without it the backend refuses to open (a dry child with nowhere to
log its writes would have to send them). Nothing here names a firm, a matter or a kind of task.
"""

from __future__ import annotations

import hashlib
import json
import os
import shlex
import shutil
from pathlib import Path
from typing import Any

from document_deliverables.seat.wire.seat import SEAT_PROBE_ENV, SEAT_PYTHON, Seat, SeatError

#: The out folder of the dry sitting this child runs in.
DRY_OUT_ENV = "TASKS_DRY_OUT"
#: The log both the parent's DrySeat and this backend append to, one line per write never sent.
WRITES_LOG = "seat-writes.log"
#: What this backend filed, in order: name, folder, dry id, bytes, sha256, the copy kept.
FILINGS = "child-filings.json"
FILED = "filed"
#: A minted url of a file filed here: served from the copy, never fetched over the network.
DRY_URL = "dry-file://"


def _free(folder: Path, name: str) -> Path:
    """``name`` in ``folder``, or ``name (2)``, ``(3)``... where it is taken (the parent keeps its copies here too)."""
    path, stem, suffix, n = folder / name, Path(name).stem, Path(name).suffix, 2
    while path.exists():
        path, n = folder / f"{stem} ({n}){suffix}", n + 1
    return path


class DryClient:
    """The connector client's surface: a GET read from the seat, anything else logged and answered empty."""

    def __init__(self, seat: DryRunSeat) -> None:
        self._seat = seat

    def get(self, path: str, **params: Any) -> Any:
        return self._seat.inner.client.get(path, **params)

    def request(self, method: str, path: str, *, params: dict[str, Any] | None = None, json: Any = None) -> Any:
        if str(method).upper() == "GET":
            inner = self._seat.inner.client
            if hasattr(inner, "request"):
                return inner.request("GET", path, params=params, json=json)
            return inner.get(path, **(params or {}))
        body = {"method": str(method).upper(), "path": path, "params": params or {}, "json": json}
        self._seat.log("_CALL_SCRIPT", _dumps(body))
        return {}


def _dumps(value: Any) -> str:
    return json.dumps(value, sort_keys=True, default=str)


class DryRunSeat:
    """The real seat for reads, every write logged and kept here (module docstring)."""

    def __init__(self, inner: Any, out: Path, *, slug: str = "", probe: str = "") -> None:
        self.inner: Any = inner  # a Seat with the connector client beside it (workspace_seat ``client``)
        self.out = Path(out)
        self.slug, self.probe = slug or str(getattr(inner, "customer_slug", "") or ""), probe
        self.client = DryClient(self)
        self.writes: list[str] = []
        #: matter id -> the folders made here (tree rows) and the files filed here (listing rows).
        self.folders: dict[str, list[dict[str, Any]]] = {}
        self.files: dict[str, list[dict[str, Any]]] = {}
        self.kept: dict[str, Path] = {}
        self.filings: list[dict[str, Any]] = []
        self.out.mkdir(parents=True, exist_ok=True)

    # -- what it would have sent --------------------------------------------------------------------

    def log(self, script: str, *args: str) -> str:
        """The connector command line the workspace backend would run (workspace_seat.py), its script by name."""
        line = shlex.join([self.probe or "<seat-probe.sh>", self.slug or "<slug>", SEAT_PYTHON, "-c",
                           f"<workspace_seat.{script}>", *args])  # fmt: skip
        self.writes.append(line)
        with (self.out / WRITES_LOG).open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")
        return line

    # -- reads, with what was written here ----------------------------------------------------------

    def list_files(self, matter_id: str) -> list[dict[str, Any]]:
        return [*self.inner.list_files(matter_id), *(dict(r) for r in self.files.get(matter_id, []))]

    def folder_tree(self, matter_id: str) -> list[dict[str, Any]]:
        return [*self.inner.folder_tree(matter_id), *(dict(r) for r in self.folders.get(matter_id, []))]

    def mint(self, matter_id: str, file_ids: list[str]) -> list[dict[str, Any]]:
        mine = [f for f in file_ids if f in self.kept]
        theirs = [f for f in file_ids if f not in self.kept]
        got = {str(r.get("id")): r for r in (self.inner.mint(matter_id, theirs) if theirs else [])}
        for fid in mine:
            got[fid] = {"id": fid, "url": DRY_URL + fid, "size": self.kept[fid].stat().st_size}
        return [got.get(str(f), {"id": f, "error": "not found"}) for f in file_ids]

    def fetch(self, url: str, dest: Path, expected_size: int | None) -> int:
        if not url.startswith(DRY_URL):
            return self.inner.fetch(url, dest, expected_size)
        src = self.kept[url.removeprefix(DRY_URL)]
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dest)
        got = dest.stat().st_size
        if expected_size and got != expected_size:
            dest.unlink(missing_ok=True)
            raise SeatError(f"size mismatch: got {got}, expected {expected_size}; re-pull")
        return got

    def file_meta(self, matter_id: str, file_id: str) -> dict[str, Any]:
        for row in self.files.get(matter_id, []):
            if row["id"] == file_id:
                return {**row, "versionId": row.get("versionId") or "dry-version-1"}
        return self.inner.file_meta(matter_id, file_id)

    # -- writes, never sent -------------------------------------------------------------------------

    def create_folder(self, matter_id: str, name: str) -> dict[str, Any]:
        self.log("_FOLDER_SCRIPT", matter_id, name)
        fid = f"dry-folder-{sum(len(v) for v in self.folders.values()) + 1}"
        self.folders.setdefault(matter_id, []).append({"id": fid, "name": name, "parentId": None, "path": name})
        return {"id": fid}

    def _keep(self, matter_id: str, folder_id: str, name: str, data: bytes, kind: str) -> dict[str, Any]:
        sha = hashlib.sha256(data).hexdigest()
        folder = self.out / FILED
        folder.mkdir(parents=True, exist_ok=True)
        copy = _free(folder, Path(name).name)
        copy.write_bytes(data)
        fid = f"dry-file-{len(self.filings) + 1}"
        self.kept[fid] = copy
        stem, dot, tail = name.rpartition(".")
        row = {"id": fid, "name": stem if dot else name, "ext": f".{tail}" if dot else "", "size": len(data),
               "folderId": folder_id, "created": None, "modified": None, "deleted": False}  # fmt: skip
        self.files.setdefault(matter_id, []).append(row)
        self.filings.append({"kind": kind, "matter_id": matter_id, "folder_id": folder_id, "name": name,
                             "dry_file_id": fid, "bytes": len(data), "sha256": sha, "kept": copy.name})  # fmt: skip
        tmp = self.out / f".{FILINGS}.tmp"
        tmp.write_text(json.dumps(self.filings, indent=1, sort_keys=True), encoding="utf-8")
        os.replace(tmp, self.out / FILINGS)
        return row

    def add_file(self, matter_id: str, folder_id: str, name: str, data: bytes) -> dict[str, Any]:
        path = f"/tmp/smd-workspace-{hashlib.sha256(data).hexdigest()[:16]}"
        self.log("_ADD_SCRIPT", matter_id, folder_id, name, path)
        row = self._keep(matter_id, folder_id, name, data, "new")
        return {"fileId": row["id"], "id": row["id"]}

    def add_file_version(self, matter_id: str, file_id: str, data: bytes, **kw: Any) -> dict[str, Any]:
        self.log("add_file_version", matter_id, file_id, _dumps(kw))
        row = self._keep(matter_id, str(kw.get("expected_folder") or ""), str(kw.get("expected_name") or file_id),
                         data, "version")  # fmt: skip
        return {"fileId": row["id"], "id": row["id"]}

    def delete_file(self, matter_id: str, file_id: str) -> Any:
        self.log("delete_file", matter_id, file_id)
        return {"ok": True, "dry": True}


def open_dry(customer_slug: str, inner: Seat | None = None) -> DryRunSeat:
    """The ``dry`` backend over the workspace backend (``inner`` for a test), its out folder from ``TASKS_DRY_OUT``."""
    out = (os.environ.get(DRY_OUT_ENV) or "").strip()
    if not out:
        raise SeatError(f"{DRY_OUT_ENV} must name the dry sitting's out folder for the dry seat backend")
    probe = str(os.environ.get(SEAT_PROBE_ENV) or "")
    if inner is None:
        from document_deliverables.seat.wire.workspace_seat import WorkspaceSeat

        inner = WorkspaceSeat(customer_slug, probe=probe or None)
    return DryRunSeat(inner, Path(out), slug=customer_slug, probe=probe)


__all__ = ["DRY_OUT_ENV", "DRY_URL", "FILED", "FILINGS", "WRITES_LOG", "DryClient", "DryRunSeat", "open_dry"]
