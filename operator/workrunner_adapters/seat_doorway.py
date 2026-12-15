"""The client's practice system as the runner sees it, for one seat job: reads and filing on its matter.

Reads are the folders the driver laid out (seat_job ``lay_out``). Filing puts
each document on the job's own matter and reads it back by sha256; any other
matter is refused before the seat is called. On a revision a document that
``revises`` a delivered one is filed as a new version of that file id, in
place (seat_calls ``file_version``); any other is filed new in the delivered
folder. The read-back answers in the payload's own terms, ``revises`` and
``role`` included, since the runner compares the two whole
(workrunner/core/effects.py ``_confirm``).

A FILING IS WRITTEN DOWN BEFORE IT IS SENT. Its intent (name, sha256, size,
and for a new version the file id) goes into ``filed.json`` before the seat is
called, and the receipt replaces it when the call returns. A driver killed in
between (a Machine restart during the upload or its read-back) leaves the
intent, and the runner's lookup of that filing never answers None, so it is
never filed a second time. A new version is checked by its own file id's bytes
(seat_calls ``read_sha``): the id is known, so the answer is about that file
alone. A new file is never searched for on the matter: the same name, size and
bytes can be another job's file (a findings note is the same bytes twice), and
taking it would deliver another job's document. It is unknown, which opens
help, and the tick mails it as a filing that may be on the matter.
"""

from __future__ import annotations

import hashlib
import json
import re
import tempfile
from pathlib import Path
from typing import Any

from workrunner.core.kept import read_kept
from workrunner.core.spend import parse_call_idem_key
from workrunner.ports.errors import NotSupported, ReceiverError, WorkDeferred
from workrunner_adapters import doc_pages, form_sets, order_pages, seat_order
from workrunner_adapters.rehearse_job import library_counts
from workrunner_adapters.seat_calls import SeatCall
from workrunner_adapters.seat_home import write_whole

#: The roles a filing may say it has beside a draft (the delivery record files it under its role): the firm's
#: note, and an exhibit PDF code cut from the matter's pages (never a draft to revise, never a unit of one).
ROLES = ("attorney_notes", "exhibit", "exhibit_index", "form")
#: The laid-out name of a delivered file that shares its name with another (seat_revise ``laid_names``).
_FILED_COPY = re.compile(r" \(filed copy \d+ of \d+\)$")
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
        state_dir: Path | None = None,
    ) -> None:
        self.seat, self.matter, self.matter_id, self.folders, self.home = seat, matter, matter_id, folders, home
        self.receipts = home / "filed.json"
        #: The runner's state, where the documents it files are kept (one per runner; a chronology's units differ).
        self.state_dir = state_dir or home / "state"
        #: The name a new folder is made under; a revision files into its delivered folder instead.
        self.folder = folder
        #: A revision's delivered documents: {"folder_id", "files": {file id: {"name", "base_sha256"}}}.
        self.delivered = delivered
        #: A hand-over's: the documents the job it took over filed for this request, file id -> role ("" when its
        #: delivery recorded none). A new document the hand-over makes is filed as a new version of the one it
        #: pairs to by role, never as a new file (:meth:`_paired`; review of #4649).
        self.originals: dict[str, str] = {}
        #: A hand-over's: filings of the job it took over whose outcome is unknown (an intent with no receipt):
        #: such a filing has no file id to version, so no new file is made beside it (handover_job.with_own_filings).
        self.unknown_names: list[str] = []

    def read(self, target: str, query: dict[str, Any]) -> Any:
        if target == "library" and query.get("matter") == self.matter:
            inputs = self.folders["firm_base"].parent if "firm_base" in self.folders else None
            return library_counts(self.folders, form_sets.attorney_of(inputs) if inputs else None)
        if target == form_sets.TARGET and query.get("matter") == self.matter:
            # The court's form interrogatories, filled on the firm's own served copy (form_sets.py), for the job's
            # responsible attorney as its lay-out chose them (whose.json beside its inputs).
            attorney = form_sets.attorney_of(self.folders["firm_base"].parent) if "firm_base" in self.folders else None
            return form_sets.serve(query, self.folders, self.home / "forms", attorney)
        if query.get("matter") == self.matter and "matter_files" in self.folders:
            # The request planner's listing and party records, laid out beside the job's inputs (seat_order.py).
            served = seat_order.serve(target, query, self.folders, self.home / "cuts")
            if served is not None:
                return served
        if target == order_pages.TARGET and query.get("matter") == self.matter:
            # The saved emails the job laid out that may show a dismissal, found by their words at $0 (order_pages).
            return order_pages.serve(query, order_pages.laid_files(self.folders))
        if target == order_pages.KEEP and query.get("matter") == self.matter:
            # The planner's paid page readings kept in the workspace's store under the matter, and this job's
            # kept text of those files dropped so the draft reads them (packs/law_ca/work_order/page_read.py).
            files = dict(order_pages.laid_files(self.folders))
            cuts = self.home / "cuts"
            return order_pages.keep(query, files, self.matter_id, getattr(self, "workspace_pages", None),
                                    lambda path: doc_pages.forget(path, cuts))  # fmt: skip
        if target in doc_pages.TARGETS and query.get("matter") == self.matter:
            # A revision's exhibit pages, cut by code from the matter's or the delivered files (doc_pages.py); a
            # file's text by its listing id too, a scanned page as the seat's page store holds it (seat_order.py),
            # else as the workspace's own store holds it (order_pages ``chained``): nothing is paid here. The
            # planner's page read cuts its pages by listing id too.
            tools = getattr(self, "tools", None) or doc_pages.default_tools()
            asked = seat_order.translated(query, self.folders) if target == "file_text" else query
            if target == "cut_pages" and query.get("pieces"):
                asked = {**query, "pieces": [seat_order.translated(p, self.folders) for p in query["pieces"]]}
            pages = order_pages.chained(seat_order.SeatPageStore(self.seat), getattr(self, "workspace_pages", None))
            return doc_pages.serve(target, asked, self.folders, self.home / "cuts", tools, pages)
        if target == "deliveries" and query.get("matter") == self.matter and self.delivered is not None:
            from workrunner_adapters.seat_revise import came_from

            return came_from(self.delivered)
        if target == "delivered_unchanged" and query.get("matter") == self.matter:
            return self.delivered_unchanged([str(n) for n in query.get("files") or []])
        if query.get("matter") != self.matter or target not in self.folders:
            raise KeyError(f"no read {target!r} for this job's matter")
        return {"path": str(self.folders[target])}

    def delivered_unchanged(self, names: list[str]) -> dict[str, Any]:
        """Before a revision's first filing (its file step asks once, with the name of every delivered document
        any of its filings revises): which of them the firm changed since the revision read them. A file still
        at the bytes the revision read, or at the bytes this job already filed over it (a sitting cut short
        after one version landed), is unchanged. ``{"changed": [...], "unknown": [...]}``: anything listed holds
        the job before anything is filed, so one document of a set is never revised over a stale set-mate."""
        if self.delivered is None:
            return {"changed": [], "unknown": names}
        held = self._held().values()
        mine = {r.get("file_id"): r.get("sha256") for r in held if not r.get("in_flight")}
        # A new version cut short before its receipt, which landed: ours too, keyed by the file it versions
        # (review of #4446, 2026-12-08: it was reported as the firm's change and held the job).
        mine |= {r["version_of"]: r.get("sha256") for r in held if r.get("in_flight") and r.get("version_of")}
        changed, unknown = [], []
        for name in names:
            ids = [fid for fid, e in self.delivered["files"].items() if e["name"] == name]
            if len(ids) != 1:
                unknown.append(name)
                continue
            got = self.seat("read_sha", {"matter_id": self.matter_id, "file_id": ids[0]})
            if not got.get("ok"):
                raise WorkDeferred(f"read_sha_{got.get('error') or 'failed'}")  # could not look: never "unchanged"
            if got.get("sha256") not in (self.delivered["files"][ids[0]]["base_sha256"], mine.get(ids[0])):
                changed.append(name)
        return {"changed": changed, "unknown": unknown}

    def _held(self) -> dict[str, Any]:
        return json.loads(self.receipts.read_text()) if self.receipts.exists() else {}

    def _save(self, held: dict[str, Any]) -> None:
        write_whole(self.receipts, json.dumps(held, indent=1))

    def perform(self, idem_key: str, verb: str, target: str, payload: dict[str, Any]) -> dict[str, Any]:
        if verb != "file_document" or target != self.matter or payload.get("matter") != self.matter:
            raise ReceiverError("refused: a filing for another matter, or not a filing")
        version_of = self._revises(payload)  # a hand-over's document that cannot be paired holds here
        if self.unknown_names and version_of is None and not payload.get("revises"):
            # A hand-over of a job whose own filing may already be on the matter (its intent has no receipt, so
            # no file id to version): no new file is made beside it on a guess. Unknown at once; a person looks.
            raise NotSupported("a filing by the job taken over may already be on the matter")
        data = read_kept(self.state_dir, parse_call_idem_key(idem_key)[0], payload)
        held = self._held()
        if self._folder_lost(held, idem_key):
            # An earlier filing of this job was cut short before its receipt, so the folder it made (if it
            # made one) is not known: a new file would make a second folder of the same name. Nothing is
            # sent, and never will be on a helper's word that the first one landed (the folder is still not
            # known): the act is unknown at once, and a person finishes the job.
            raise NotSupported("the job's folder is not known after a filing cut short; a person finishes the job")
        name = Path(str(payload["name"])).name
        intent = {"in_flight": True, "document": name, "sha256": hashlib.sha256(data).hexdigest()}
        intent |= {"bytes": len(data), "version_of": version_of, **self._said(payload)}
        held[idem_key] = intent
        self._save(held)
        with tempfile.TemporaryDirectory(dir=self.home) as scratch:
            path = Path(scratch) / name
            path.write_bytes(data)
            got = self._file(held, payload, path)
        if not got.get("ok") and got.get("error") in NOTHING_SENT:
            del held[idem_key]  # nothing reached the matter: no intent is left, and the runner may try again
            self._save(held)
            raise ReceiverError(f"filing {got.get('error')}")
        if not got.get("ok"):
            # It may be on the matter and was not proven there: never sent again, and the read-back
            # below cannot match, so a person looks (help), never a second copy.
            got = {**got, "name": path.name, "bytes": len(data), "sha256": "unproven"}
        held[idem_key] = {**{k: got.get(k) for k in ("folder_id", "file_id", "name", "bytes", "sha256")}}
        held[idem_key] |= {"document": name, **self._said(payload)}
        self._save(held)
        return held[idem_key]

    def _folder_lost(self, held: dict[str, Any], idem_key: str) -> bool:
        """A fresh draft's new file whose folder no receipt names while another filing is cut short."""
        if self.delivered is not None:
            return False  # a revision files into its delivered folder, known from the start
        if any(r.get("folder_id") for r in held.values() if not r.get("in_flight")):
            return False
        return any(r.get("in_flight") for k, r in held.items() if k != idem_key)

    @staticmethod
    def _said(payload: dict[str, Any]) -> dict[str, Any]:
        """What the payload said, kept so the read-back answers in its terms (its revises and role), and the
        role the delivery record files it under."""
        role = str(payload["role"]) if payload.get("role") in ROLES else "draft"
        echo = {k: payload[k] for k in ("revises", "role", "beside", form_sets.FINGERPRINT) if k in payload}
        # A filed form's fill fingerprint, in the filing record (filed.json): the stock tool reads it there.
        printed = {form_sets.FINGERPRINT: payload[form_sets.FINGERPRINT]} if form_sets.FINGERPRINT in payload else {}
        return {"role": role, "echo": echo, **printed}

    def _revises(self, payload: dict[str, Any]) -> str | None:
        """The file id of the delivered document this payload's document is a new version of, if any: the one it
        names (``revises``), or on a hand-over the job's own filing it pairs to (:meth:`_paired`)."""
        revises = payload.get("revises")
        if self.delivered is None:
            return None
        if not revises:
            return self._paired(payload)
        ids = [fid for fid, e in self.delivered["files"].items() if e["name"] == str(revises)]
        return ids[0] if len(ids) == 1 else None

    def _paired(self, payload: dict[str, Any]) -> str | None:
        """THE RULE for a document a hand-over makes (review of #4649): when the job it took over already filed a
        document of the same role for this request, the new one is a NEW VERSION of that filed document, never a
        new file, whatever it is named ("Brief v2.docx" versions "Brief.docx"). Identity is the document's role,
        never its name: a name is at most a pre-filter among several filings of one role (case-blind, the laid
        out "(filed copy N of M)" set aside). A filing whose role its delivery did not record pairs with every
        role. None when the job filed nothing of this role (a document of a new kind is filed new); held (unknown
        at once, a person looks) when it pairs to more than one."""
        if not self.originals or self.delivered is None:
            return None
        role = self._said(payload)["role"]
        files = self.delivered["files"]
        same = [fid for fid, r in self.originals.items() if r in (role, "")]
        if not same:
            return None  # the job filed nothing of this kind: a document of a new kind is filed new
        if any(fid not in files for fid in same):
            raise NotSupported("the job taken over filed a document of this kind that is not laid out to version")
        if len(same) > 1:
            name = _plain(str(payload.get("name") or ""))
            same = [fid for fid in same if _plain(str(files[fid].get("name") or "")) == name]
        if len(same) != 1:
            raise NotSupported("a new document does not pair to exactly one document the job taken over filed")
        return same[0]

    def _folder_of(self, name: str) -> str:
        """The folder the delivered file ``name`` was filed in, as its delivery recorded it; "" when unknown."""
        if not name or self.delivered is None:
            return ""
        found = [e.get("folder_id") for e in self.delivered["files"].values() if e["name"] == name]
        return str(found[0] or "") if len(found) == 1 else ""

    def _file(self, held: dict[str, Any], payload: dict[str, Any], path: Path) -> dict[str, Any]:
        """One document onto the matter: a new version of the delivered file it revises, else a new file."""
        if self.delivered is not None and (payload.get("revises") or self._revises(payload)):
            # The drafter names the laid-out file; each name stands for one file id (seat_revise.py).
            file_id = self._revises(payload)
            if file_id is None:
                # Names no delivered document: nothing is sent, and the unmatched read-back opens help.
                return {"ok": False, "error": "revises_unknown"}
            entry = self.delivered["files"][file_id]
            args = {"matter_id": self.matter_id, "file_id": file_id, "base_sha256": entry["base_sha256"]}
            return self.seat("file_version", {**args, "path": str(path)})
        # A revision's new file goes in the folder its delivery was recorded in, not wherever staff have
        # since moved a revised file: a new exhibit in the folder of the set it belongs to (``beside``, review
        # of #4446, 2026-12-08), anything else in the revision's. A fresh draft's go in the one folder its
        # first filing made.
        if self.delivered is not None:
            folder = self._folder_of(str(payload.get("beside") or "")) or str(self.delivered["folder_id"])
        else:
            folder = next((r["folder_id"] for r in held.values() if r.get("folder_id")), "")
        args = {"matter_id": self.matter_id, "folder_id": folder, "folder_name": self.folder}
        return self.seat("file", {**args, "name": path.name, "path": str(path)})

    def lookup(self, idem_key: str) -> dict[str, Any] | None:
        """The filing's receipt. For one a kill cut short: a new version read back by its file id, and
        anything else unknown (help), never None."""
        held = self._held()
        entry = held.get(idem_key)
        if entry is None or not entry.get("in_flight"):
            return entry
        if not entry.get("version_of"):
            raise NotSupported("a new file cut short is never looked for by name: a person looks")
        got = self.seat("read_sha", {"matter_id": self.matter_id, "file_id": entry["version_of"]})
        if not got.get("ok") or got.get("sha256") != entry["sha256"]:
            raise NotSupported("a new version cut short is not on its file now: it may yet land, so a person looks")
        found = {"file_id": entry["version_of"], "folder_id": got.get("folder_id"), "name": got.get("name")}
        keep = {k: entry[k] for k in ("document", "role", "echo")}
        held[idem_key] = {**found, "bytes": entry["bytes"], "sha256": entry["sha256"], **keep}
        self._save(held)
        return held[idem_key]

    def read_back(self, idem_key: str, receipt: dict[str, Any]) -> dict[str, Any]:
        """The filing as the seat read it back, in the payload's own terms; a changed sha256 is a mismatch."""
        name = receipt.get("document") or receipt["name"]
        held = {"name": name, "sha256": receipt["sha256"], "size": receipt["bytes"], "matter": self.matter}
        return {**held, **(receipt.get("echo") or {})}


def _plain(name: str) -> str:
    """A file name as a case-blind pre-filter compares it: the laid-out "(filed copy N of M)" set aside."""
    path = Path(name)
    return (_FILED_COPY.sub("", path.stem) + path.suffix).casefold()
