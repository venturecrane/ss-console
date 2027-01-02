"""The firm's practice system as a medical chronology sees it, for one client of one seat task.

The reads the kind makes (packs/law_ca/kinds/medical_chronology), each for this
task's matter only:

- ``library``: how many accepted bases and examples were laid out (as the
  document kinds); ``firm_base``, ``examples``, ``rules``: their folders.
- ``records``: the folder holding ``manifest.json`` (chron_records.py).
- ``covered`` (an update): a JSON file ``{"covered": [file ids]}``, the files
  every delivered chronology on the matter covers, as the seat read them at this
  sitting's start.
- ``delivered`` (an update): a folder with the chronology .docx as it stands on
  the matter NOW, fetched again by id at every read, so the version the file
  step inserts into is the one the firm has at filing time; the new version is
  filed only while the matter still holds those bytes (seat_calls
  ``file_version``), so a change the firm makes in between is never overwritten.
- ``stored_pages`` ``{matter, pages: [[file, page], ...]}``: ``{"pages": {"<file>#<page>": text}}``, each asked
  page the workspace's page store already holds a reading of (chron_page_store.py).
- ``model_route`` (any query): whether the kind's single-file runs are direct model calls on this workspace, and
  the stages the firm batches (direct_model.py).
- ``cut_pages`` ``{matter, file, pages}``: a PDF of just those pages; ``{matter, pieces: [{file, pages}]}``:
  pages of several files one after another (an exhibit of one provider's records).

Filing is the drafting doorway's (seat_doorway.py), each filing written down
before it is sent, with two differences: the receipts in ``filed.json`` are kept
per client (a joint matter's clients are one runner task each, in a runner
state of their own, so their filing keys would meet), and a new chronology's
files go in the client's own folder, named as the firm names it.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from document_deliverables.runs.ports.errors import WorkDeferred
from document_deliverables.support import chron_page_store, chron_pages, chron_records
from document_deliverables.support.rehearse_task import library_counts
from document_deliverables.seat.calls.seat_calls import SeatCall
from document_deliverables.seat.calls.seat_doorway import SeatDoorway
from document_deliverables.seat.calls.seat_errors import shown_name
from document_deliverables.seat.calls.seat_home import write_whole

FOLDER_TARGETS = ("firm_base", "examples", "rules", "records")
#: In the delivered folder of an update: the names of the files filed beside the chronology, and its exhibits.
EXHIBITS = "exhibits.json"


class ChronDoorway(SeatDoorway):
    def __init__(
        self,
        *,
        seat: SeatCall,
        matter: str,
        matter_id: str,
        folders: dict[str, Path],
        home: Path,
        unit: str,
        state_dir: Path,
        folder: str = "",
        chronology_id: str = "",
        tools: chron_records.PdfTools | None = None,
        route: dict[str, Any] | None = None,
        page_store: Any = None,
    ) -> None:
        super().__init__(seat=seat, matter=matter, matter_id=matter_id, folders=folders, home=home, folder=folder)
        self.state_dir = state_dir
        #: ``model_route``: whether the kind's single-file runs are direct calls here, and the stages the firm
        #: batches (direct_model.py ``route``). None: agent sessions, as before.
        self.route = route or {"direct": False, "batch": []}
        #: The workspace's store of transcribed pages (chron_page_store.py), read by ``stored_pages``; None: off.
        self.page_store = page_store
        self.unit = unit
        #: An update's delivered chronology, by file id; "" for a new chronology.
        self.chronology_id = chronology_id
        self.tools = tools or chron_records.Poppler()
        #: Set when a picture or a cut found the volume full: the driver ends the sitting no_space.
        self.no_space = False
        if chronology_id:
            kept = self._kept_delivered()
            self.delivered = kept if kept else {"folder_id": "", "files": {}}

    # -- reads ------------------------------------------------------------------------------------

    def read(self, target: str, query: dict[str, Any]) -> Any:
        if target == "model_route":
            return dict(self.route)  # about this workspace, not the matter
        if query.get("matter") != self.matter:
            raise KeyError(f"no read {target!r} for this task's matter")
        if target == "library":
            return library_counts(self.folders)
        if target in FOLDER_TARGETS and target in self.folders:
            return {"path": str(self.folders[target])}
        if target == "covered" and "covered" in self.folders:
            return {"path": str(self.folders["covered"])}
        if target == "delivered" and self.chronology_id:
            return {"path": str(self._fetch_delivered())}
        if target == "stored_pages" and "records" in self.folders:
            asked = [list(p) for p in query.get("pages") or []]
            return {"pages": chron_page_store.stored(self.folders["records"], asked, self.page_store)}
        try:
            return self._made(target, query)
        except WorkDeferred:
            self.no_space = True  # a full volume (chron_pages ``made``): the driver ends the sitting no_space
            raise

    def _made(self, target: str, query: dict[str, Any]) -> Any:
        """A read that makes a file: pages cut, or a page's picture."""
        records, file = self.folders["records"], str(query.get("file") or "")
        if target == "cut_pages" and isinstance(query.get("pieces"), list):
            pieces = list(query["pieces"])
            return chron_pages.made(lambda: chron_pages.cut_files(records, self.cuts_of_unit(), pieces, self.tools))
        if target == "cut_pages":
            pages = [int(p) for p in query.get("pages") or []]
            return chron_pages.made(
                lambda: chron_pages.cut_pages(records, self.cuts_of_unit(), file, pages, self.tools)
            )
        if target == "page_image":
            page = query.get("page")
            return chron_pages.made(lambda: chron_pages.page_image(records, self.home / "cuts", file, page, self.tools))
        raise KeyError(f"no read {target!r} for this task's matter")

    def cuts_of_unit(self) -> Path:
        """This client's own cuts, under the task's one cuts folder: the client's exhibits step removes a cut
        once its exhibit is kept, so a cut is never shared with another client's step that may still need it
        (one task's clients share the task's home). Removed with the rest after delivery (chron_delivery)."""
        return self.home / "cuts" / ("unit-" + re.sub(r"[^A-Za-z0-9_-]", "_", self.unit)[:60])

    def _kept_delivered(self) -> dict[str, Any] | None:
        path = self.home / f"delivered-{self.unit}.json"
        return json.loads(path.read_text()) if path.exists() else None

    def _fetch_delivered(self) -> Path:
        """The delivered chronology fetched by id as the matter holds it now, and its folder and bytes kept
        as the base a new version must still find (``base_sha256``)."""
        folder = self.home / "inputs" / f"delivered-{self.unit}"
        for old in folder.glob("*") if folder.exists() else []:
            old.unlink()
        folder.mkdir(parents=True, exist_ok=True)
        meta = self.seat("read_sha", {"matter_id": self.matter_id, "file_id": self.chronology_id})
        if not meta.get("ok"):
            raise KeyError("the delivered chronology is not readable on the matter")
        name = Path(str(meta["name"])).name
        got = self.seat(
            "pull_files", {"matter_id": self.matter_id, "files": {self.chronology_id: name}, "dest": str(folder)}
        )
        if not got.get("ok"):
            raise KeyError("the delivered chronology could not be fetched")
        files = {self.chronology_id: {"name": name, "base_sha256": got["sha256"][self.chronology_id]}}
        self.delivered = {"folder_id": str(meta.get("folder_id") or ""), "files": files}
        self._list_beside(folder, str(meta.get("folder_id") or ""))
        write_whole(self.home / f"delivered-{self.unit}.json", json.dumps(self.delivered))
        return folder

    def _list_beside(self, folder: Path, folder_id: str) -> None:
        """``exhibits.json`` in the delivered folder: the names of the files filed beside the chronology now,
        and among them the exhibits, so new exhibits continue the numbering. Names only, never bytes."""
        listed = self.seat("matter_listing", {"matter_id": self.matter_id})
        if not listed.get("ok"):
            raise KeyError("the delivered chronology's folder could not be listed")
        beside = [
            shown_name(f)
            for f in listed["files"]
            if str(f.get("folderId") or "") == folder_id and str(f.get("id")) != self.chronology_id
        ]
        exhibits = sorted(n for n in beside if n.casefold().startswith("exhibit"))
        (folder / EXHIBITS).write_text(json.dumps({"exhibits": exhibits, "files": sorted(beside)}), encoding="utf-8")
        for name in exhibits:  # and each as an empty file of its name: the kind numbers on from the folder's names
            (folder / Path(name).name).touch()

    def perform(self, idem_key: str, verb: str, target: str, payload: dict[str, Any]) -> dict[str, Any]:
        if self.chronology_id and not (self.delivered or {}).get("folder_id"):
            self._fetch_delivered()  # an update files beside the chronology it updates, never in a new folder
        return super().perform(idem_key, verb, target, payload)

    # -- receipts, per client ---------------------------------------------------------------------

    def _all(self) -> dict[str, Any]:
        return json.loads(self.receipts.read_text()) if self.receipts.exists() else {}

    def _held(self) -> dict[str, Any]:
        return dict(self._all().get(self.unit) or {})

    def _save(self, held: dict[str, Any]) -> None:
        whole = self._all()
        whole[self.unit] = held
        write_whole(self.receipts, json.dumps(whole, indent=1))


def receipts_of(home: Path) -> dict[str, dict[str, Any]]:
    """Every client's filing receipts of a chronology task: unit -> {filing key: receipt}."""
    path = home / "filed.json"
    return json.loads(path.read_text()) if path.exists() else {}
