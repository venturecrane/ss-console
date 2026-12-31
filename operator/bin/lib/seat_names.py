"""A name a seat says two ways, heard as one, for the programs that read seats from outside.

The Product Definition renames what a seat writes. A seat says the new name once its image is released, and other
seats and past entries keep the old one, so a reader has to hear both. Here the new name is turned into the one the
readers already know, and nothing past this file sees two. Two scripts run alone on a seat and cannot import this
file (``participant-fence-replay.py``, ``laptop/requests_digest.py``): they keep their own names, and
``tests/test_stored_names_heard.py`` holds them to these.
"""

from __future__ import annotations

import re
from typing import Any

#: The key of a field in a Record entry or in a file or row that holds a request: the new name, and the known one.
FIELDS = {
    "task_id": "job_id",
    "work_kind": "lane",
    "wake_task_id": "wake_job_id",
    "prior_task_id": "prior_job_id",
    "prior_task": "prior_job",
}
#: ``task_id`` is also Hermes' own id on every tool call's Record entry, and the client's system's id of a task on its
#: calendar. Ours is a ULID and neither of those is, so only a ULID is heard as ours.
_SHARED = "task_id"
_OUR_ID = re.compile(r"\A[0-9A-HJKMNP-TV-Z]{26}\Z")

#: The reason code of a task that waits on the seat for the Document Deliverables System: today's word, and the one
#: a renamed seat writes.
WAITING, WAITING_NEW = "lane_unproven", "task_for_workspace"
#: The codes a reason leads with, the kinds of an owed item, and why a request was handed on.
CODES = {
    WAITING_NEW: WAITING,
    "task_stopped": "job_stopped",
    "drafting_task_stopped": "drafting_job_stopped",
    "medchron_task_stopped": "medchron_job_stopped",
    "demand_task_stopped": "demand_job_stopped",
    "workspace_task_stopped": "workspace_job_stopped",
}
#: A code leads its reason, or follows one of the prefixes a reason may carry.
_CODE = re.compile(rf"\A((?:refused: |proof run: )*)({'|'.join(CODES)})(?![a-z0-9_])")
#: Where a Record entry or an owed item says one of them.
_CODED = ("kind", "reason", "code")
#: The ended task an owed change names in its words, by either word for it.
ENDED_TASK = re.compile(r"\b(?:job|task) (\S+) had ended\b")

#: The seat's open-items page: the key its delivered tasks come under, today's and the renamed one.
OWED_TASKS, OWED_TASKS_NEW = "owed_jobs", "owed_tasks"

#: A folder of the seat's run directory: the new name, and the known one.
FOLDERS = {
    "tasks": "jobs",
    "demand-tasks": "demand-jobs",
    "drafting-tasks": "drafting-jobs",
    "litigation-tasks": "litigation-jobs",
    "negotiation-tasks": "negotiation-jobs",
    "kind-proofs": "lane-proofs",
}
#: A table of the seat's database that a program outside its image names: the new name, and the known one.
TABLES = {"handed_deliveries": "handover_deliveries"}


def heard_reason(reason: Any) -> str:
    """A reason with its code as the readers know it: ``task_for_workspace: <key>`` is
    ``lane_unproven: <key>``. Any other reason comes back as it is, and one that is not text as ""."""
    return _CODE.sub(lambda m: m.group(1) + CODES[m.group(2)], reason) if isinstance(reason, str) else ""


def owed_tasks(page: dict[str, Any]) -> list[Any]:
    """The open-items page's delivered tasks, under whichever key the seat serves them."""
    return page.get(OWED_TASKS_NEW, page.get(OWED_TASKS)) or []


def known_fields(said: Any) -> Any:
    """What a seat said with every field under its known name, at any depth. A field already there under its known
    name stands, and a name this file does not know is left as it is."""
    if isinstance(said, list):
        return [known_fields(v) for v in said]
    if not isinstance(said, dict):
        return said
    out: dict[str, Any] = {}
    for key, value in said.items():
        ours = key in FIELDS and (key != _SHARED or bool(_OUR_ID.match(str(value))))
        if not ours:
            out[key] = known_fields(value)
        elif FIELDS[key] not in said:
            out[FIELDS[key]] = known_fields(value)
    return out


def known_row(said: dict[str, Any]) -> dict[str, Any]:
    """A Record entry's metadata, or a row of what is owed, with its fields and its codes as the readers know them."""
    row: dict[str, Any] = known_fields(said)
    return row | {k: heard_reason(row[k]) for k in _CODED if isinstance(row.get(k), str)}


def known_answer(got: dict[str, Any]) -> dict[str, Any]:
    """The seat's answer to a read of one handed request (its ``row``), the same way, changed in the answer itself. A
    refusal comes back as it is."""
    if isinstance(got.get("row"), dict):
        got["row"] = known_row(got["row"])
    return got


def folder_names(known: str) -> tuple[str, ...]:
    """The names a folder may have on a seat, the new one first; a folder this file does not know, its own."""
    return (*(new for new, old in FOLDERS.items() if old == known), known)


def task_file_paths(path: str) -> tuple[str, ...]:
    """Where a task's file (``<run dir>/<folder>/<task>/<file>``, by the folder's known name) may be, in the order
    to look: a task is moved whole, so the first that is there is the one to read."""
    run, folder, task, name = path.rsplit("/", 3)
    return tuple("/".join((run, f, task, name)) for f in folder_names(folder))
