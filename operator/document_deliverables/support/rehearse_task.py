"""Rehearse one medical chronology on a saved case folder, with the agent program as the worker.

    python -m document_deliverables.support.rehearse_task --kind medical_chronology --case <folder>
        --out <dir> --state <dir> [--worker-cmd "<command>"] [--cap-usd <n>]

The case is run and scored by case_folder.py; nothing is filed anywhere. Prints ONE JSON line of codes and
counts, never document text. :class:`FolderDoorway`, a Doorway over given folders whose filing copies each
document into ``<out>/filed/`` and reads it back, is the case's (case_folder.py).

ITS AGENT RUN IS A MODEL RUN: on a client workspace the default agent runs on the firm's own metered key
(the claude shim), and a command given may bill anything, so there the rehearsal is refused before its agent
runs (paid_guard.py); it is $0 only on a Machine with no client key.
"""

from __future__ import annotations

import argparse
import email
import email.policy
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

from document_deliverables.coordinator import limit
from document_deliverables.runs.core import kept, spend
from document_deliverables.runs.ports.errors import NotSupported
from document_deliverables.support import doc_pages, form_sets

PACK_KINDS = Path(__file__).resolve().parents[2] / "packs" / "law_ca" / "kinds"
KIND = "medical_chronology"


# -- the matter folder ------------------------------------------------------------------------------


def _attachments_eml(path: Path) -> list[tuple[str, bytes]]:
    message = email.message_from_bytes(path.read_bytes(), policy=email.policy.default)
    out = []
    for part in message.walk():
        name, data = part.get_filename(), part.get_payload(decode=True)
        if name and isinstance(data, bytes):
            out.append((name, data))
    return out


# -- the Doorway: the folders as the firm's system, filing into out/filed ---------------------------


def library_counts(folders: dict[str, Path], attorney: str | None = None) -> dict[str, Any]:
    """How many accepted bases and finished examples the run was given, and how many of the firm's served court
    forms and whether one is on the revision the filler fills (form_sets.py): the kind's ``library`` step reads it."""

    def count(key: str) -> int:
        folder = folders.get(key)
        return sum(1 for p in folder.iterdir() if p.suffix.lower() == ".docx") if folder and folder.is_dir() else 0

    return {
        "base": count("firm_base"),
        "examples": count("examples"),
        **form_sets.counts(folders.get(form_sets.FOLDER), attorney),  # ``attorney``: the task's, by printed name
    }


class FolderDoorway:
    def __init__(
        self, *, matter: str, folders: dict[str, Path], filed: Path, state_dir: Path, attorney: str | None = None
    ) -> None:
        self.matter, self.folders, self.filed, self.state_dir = matter, folders, filed, state_dir
        self.receipts = filed / "receipts.json"
        #: The task's responsible attorney by name, for the court form's attorney block (form_sets.py).
        self.attorney = attorney

    def read(self, target: str, query: dict[str, Any]) -> Any:
        if target == "library" and query.get("matter") == self.matter:
            return library_counts(self.folders, self.attorney)
        if target == form_sets.TARGET and query.get("matter") == self.matter:
            # The court's form interrogatories, filled on the firm's own served copy as the seat's doorway fills them.
            return form_sets.serve(query, self.folders, self.filed.parent / "forms", self.attorney)
        if target in doc_pages.TARGETS and query.get("matter") == self.matter:
            # A revision's exhibit pages, cut as the seat's doorway cuts them (doc_pages.py).
            tools = getattr(self, "tools", None) or doc_pages.default_tools()
            return doc_pages.serve(target, query, self.folders, self.filed.parent / "cuts", tools)
        if target == "delivered_unchanged" and query.get("matter") == self.matter and "delivered" in self.folders:
            # A rehearsal's delivered files are the folder it was given, which nothing changes while it runs:
            # only a name the folder lacks is unknown.
            have = {p.name for p in self.folders["delivered"].iterdir() if p.is_file()}
            return {"changed": [], "unknown": [n for n in query.get("files") or [] if n not in have]}
        if query.get("matter") != self.matter or target not in self.folders:
            raise KeyError(f"no read {target!r} for matter {query.get('matter')!r}")
        return {"path": str(self.folders[target])}

    def _held(self) -> dict[str, Any]:
        return json.loads(self.receipts.read_text()) if self.receipts.exists() else {}

    def perform(self, idem_key: str, verb: str, target: str, payload: dict[str, Any]) -> dict[str, Any]:
        if verb != "file_document":
            raise NotSupported(f"this Doorway files documents only, not {verb}")
        data = kept.read_kept(self.state_dir, spend.parse_call_idem_key(idem_key)[0], payload)
        self.filed.mkdir(parents=True, exist_ok=True)
        (self.filed / Path(str(payload["name"])).name).write_bytes(data)
        held = self._held()
        # What a revision's filing carries beside the document (the file it replaces, a note's role) is kept
        # with the receipt and read back with it, as a receiver that files in place would.
        extra = {k: payload[k] for k in ("revises", "role", "beside", form_sets.FINGERPRINT) if k in payload}
        held[idem_key] = {"name": Path(str(payload["name"])).name, **extra}
        self.receipts.write_text(json.dumps(held, indent=1))
        return held[idem_key]

    def lookup(self, idem_key: str) -> dict[str, Any] | None:
        return self._held().get(idem_key)

    def read_back(self, idem_key: str, receipt: dict[str, Any]) -> dict[str, Any]:
        """What is filed now, in the payload's own terms, so the runner compares it with what it sent."""
        data = (self.filed / str(receipt["name"])).read_bytes()
        sha = hashlib.sha256(data).hexdigest()
        extra = {k: receipt[k] for k in ("revises", "role", "beside", form_sets.FINGERPRINT) if k in receipt}
        return {"name": receipt["name"], "sha256": sha, "size": len(data), "matter": self.matter, **extra}


# -- the run ----------------------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="python -m document_deliverables.support.rehearse_task")
    ap.add_argument("--case", required=True, help="a medical chronology's saved case folder (case_folder.py)")
    ap.add_argument("--pages-left", type=int, default=100_000, help="a chronology's pages left in the cycle")
    ap.add_argument("--approved-pages", type=int, default=0, help="a chronology's overage pages SMD approved")
    ap.add_argument("--kind", default=KIND, choices=[KIND], help="the law pack's kind to rehearse")
    ap.add_argument("--client", default=None, help="a chronology case's client to run, on a joint matter")
    ap.add_argument("--out", required=True, help="an empty folder: the matter laid out, and what is filed")
    ap.add_argument("--state", required=True, help="an empty folder for the runner's state")
    ap.add_argument("--worker-cmd", default=None, help="run this instead of the default agent command")
    ap.add_argument("--cap-usd", type=float, default=limit.REHEARSAL_LIMIT_USD, help="the task's cost cap")
    ap.add_argument("--timeout-s", type=float, default=6 * 3600.0)
    return ap


def main(argv: list[str] | None = None) -> int:
    from document_deliverables.support import case_folder  # it imports this module's doorway

    args = build_parser().parse_args(argv if argv is not None else sys.argv[1:])
    line = case_folder.run_case(args)
    print(json.dumps(line, sort_keys=True))
    return 0 if line["ending"]["state"] == "finished" else 1


if __name__ == "__main__":
    raise SystemExit(main())
