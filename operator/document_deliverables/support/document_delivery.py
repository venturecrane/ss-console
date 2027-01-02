"""A document filed from a checked dry run, recorded as its seat task's delivery (finish_from.py ``finish_document``): the
queued task ended (``tasks.stop``), and the filed documents recorded with the Operator's own bound reply in the
requester's thread (``deliver_by_smd --notify``, dry run, then confirm)."""

from __future__ import annotations

import re
import time
from typing import Any

from document_deliverables.seat.calls.seat_calls import SeatCall

SHA256 = re.compile(r"[0-9a-f]{64}")


def folder_name(document_class: str, task_id: str, day: time.struct_time) -> str:
    """The folder a new draft is filed in, named by the drafting kind's own code (tasks/drafting/folder.py),
    so a draft is found where the firm finds the old kind's. The task runner is on the path wherever this
    runs: the workspace's PYTHONPATH (bin/ops-coordinator-run) and the tests' conftest."""
    from tasks.drafting import folder  # pyright: ignore[reportMissingImports] - the task runner, from this checkout

    return folder.folder_name(folder.TITLES[document_class], folder.date_stamp(day), task_id)


#: The roles a first delivery's document may be filed under: a Word draft, or a court form code filled.
DOCUMENT_ROLES = ("draft", "form")


def record_problem(files: list[dict[str, Any]], *, revision: bool = False) -> str | None:
    """Why the delivery record could not be recorded, before the seat task is stopped for it: every file
    read back (a file id, its sha256), and a draft among them (deliver_by_smd ``parse_record``). A
    revision that changed only exhibits files no draft: there every filing is a new version of a delivered
    file (``revises``), and the seat accepts that record for a revision alone."""
    if any(not f.get("file_id") or not SHA256.fullmatch(str(f.get("sha256") or "")) for f in files):
        return "deliver_unproven_filing"
    # A filed court form (role ``form``) is the task's document where nothing else is: a
    # request for form interrogatories alone files the form and its note, and no Word draft.
    if any(f["role"] in DOCUMENT_ROLES for f in files) or (revision and all(f.get("revises") for f in files)):
        return None
    return "deliver_no_draft"


def _with_revises(receipt: dict[str, Any]) -> dict[str, Any]:
    """A receipt with the delivered document it is a new version of, as its payload named it (``echo``)."""
    named = receipt.get("revises") or (receipt.get("echo") or {}).get("revises")
    return {**receipt, "revises": named} if named else receipt


def deliver(
    seat: SeatCall, task_id: str, receipts: dict[str, Any], folder_id: str = "", coverage: list[str] | None = None
) -> str:
    """End the seat's task and record the filed documents as its delivery, with the Operator's one reply.

    ``folder_id``: a revision's delivered folder, recorded as before so its next revision routes the same;
    a fresh draft's is the folder its filings made. ``coverage``: a planned task's fixed reply lines (who the
    sets cover and who not, and why), which the seat checks and says in the reply.
    """
    files = [
        {
            "file_id": r.get("file_id"),  # absent on a filing a kill cut short: refused below, nothing stopped
            "name": r.get("name") or r.get("document"),
            "bytes": r.get("bytes"),
            "sha256": r.get("sha256"),
            "role": r.get("role") or "draft",
            **({"revises": r["revises"]} if r.get("revises") else {}),
        }
        for r in (_with_revises(r) for r in receipts.values())
    ]
    if not files:
        return "nothing_filed"
    unproven = record_problem(files, revision=bool(folder_id))
    if unproven:
        return unproven  # the seat task is left waiting, nothing stopped: a filing may be on the matter
    stopped = seat("stop", {"task": task_id})
    if not stopped.get("ok"):
        return f"stop_{stopped.get('error')}"
    record: dict[str, Any] = {"folder_id": folder_id or next(iter(receipts.values()))["folder_id"], "files": files}
    if coverage:
        record["coverage"] = coverage
    dry = seat("deliver", {"task": task_id, "record": record, "confirm": None})
    if dry.get("error") == "already_delivered":
        return "delivered"
    if not dry.get("ok") or not dry.get("digest"):
        return f"deliver_{dry.get('error') or 'no_digest'}"
    live = seat("deliver", {"task": task_id, "record": record, "confirm": dry["digest"]})
    return "delivered" if live.get("ok") else f"deliver_{live.get('error')}"
