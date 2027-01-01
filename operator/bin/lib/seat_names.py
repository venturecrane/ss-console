"""A name a seat says two ways, heard as one, for the programs that read seats from outside.

A seat says the Product Definition's names once its image is released, and other seats and past entries keep the ones
before, so a reader has to hear both. Here the name before is turned into the one the readers hold, and nothing past
this file sees two. What the workspace says TO a seat goes through :func:`said_to`, since the workspace is released
first. Two scripts run alone on a seat and cannot import this file (``participant-fence-replay.py``,
``laptop/requests_digest.py``): they keep their own names, and ``tests/test_stored_names_heard.py`` holds them to these.
"""

from __future__ import annotations

import re
from typing import Any

#: The key of a field in a Record entry or in a file or row that holds a request: the name, and the one before.
FIELDS = {
    "task_id": "job_id",
    "work_kind": "lane",
    "wake_task_id": "wake_job_id",
    "prior_task_id": "prior_job_id",
    "prior_task": "prior_job",
}
_FIELD = {was: name for name, was in FIELDS.items()}
#: ``task_id`` is also Hermes' own id on every tool call's Record entry, and the client's system's id of a task on its
#: calendar. Ours is a ULID and neither of those is, so only a ULID is heard as ours, or what an alert says beside its
#: ``work_kind`` and ``code``: one about no single task (a month's cost limit) names there what it is about.
_SHARED = "task_id"
_OUR_ID = re.compile(r"\A[0-9A-HJKMNP-TV-Z]{26}\Z")

#: The reason code of a task that waits on the seat for the Document Deliverables System: the word the misses are
#: filed under (``contracts/miss-signatures.yaml``), and the one a seat will write (slice F2).
WAITING, WAITING_NEW = "lane_unproven", "task_for_workspace"
#: The codes a reason leads with, the kinds of an owed item, and why a request was handed on.
CODES = {
    "task_stopped": "job_stopped",
    "drafting_task_stopped": "drafting_job_stopped",
    "medchron_task_stopped": "medchron_job_stopped",
    "demand_task_stopped": "demand_job_stopped",
    "workspace_task_stopped": "workspace_job_stopped",
}
_CODE_NOW = {was: code for code, was in CODES.items()} | {WAITING_NEW: WAITING}
#: A code leads its reason, or follows one of the prefixes a reason may carry.
_CODE = re.compile(rf"\A((?:refused: |proof run: )*)({'|'.join(_CODE_NOW)})(?![a-z0-9_])")
#: Where a Record entry or an owed item says one of them.
_CODED = ("kind", "reason", "code")
#: The ended task an owed change names in its words, by either word for it.
ENDED_TASK = re.compile(r"\b(?:job|task) (\S+) had ended\b")

#: The seat's open-items page: the key its delivered tasks come under, and the one a seat will serve (slice F2).
OWED_TASKS, OWED_TASKS_NEW = "owed_jobs", "owed_tasks"

#: A folder of the seat's run directory: the name, and the one before.
FOLDERS = {
    "tasks": "jobs",
    "demand-tasks": "demand-jobs",
    "drafting-tasks": "drafting-jobs",
    "litigation-tasks": "litigation-jobs",
    "negotiation-tasks": "negotiation-jobs",
    "kind-proofs": "lane-proofs",
}
#: A table of the seat's database that a program outside its image names: the name, and the one before.
TABLES = {"handed_deliveries": "handover_deliveries"}
#: THE VERBS A SEAT OF THE RELEASE BEFORE HEARS IN THE NAMES BEFORE, and no other: it reads ``job_id`` of a stopped
#: task. It reads what drafting cost by today's ``work_kind``, and no other verb is sent a field of :data:`FIELDS`. A
#: seat of this release hears both, so this and :func:`said_to` go once every seat runs it. Held to that release by
#: ``runners/tasks/tests/test_workspace_cross_version.py``.
HEARD_BEFORE = frozenset({"stop-open"})


def heard_reason(reason: Any) -> str:
    """A reason with its code as the readers know it: ``job_stopped: <why>`` is
    ``task_stopped: <why>``. Any other reason comes back as it is, and one that is not text as ""."""
    return _CODE.sub(lambda m: m.group(1) + _CODE_NOW[m.group(2)], reason) if isinstance(reason, str) else ""


def kept_code(code: str) -> str:
    """A code as a kept key says it: in the word before. The hourly check knows an item it already reported by a hash
    of its key, and a miss by its own, so a key in today's word would list a known one again, after a release and
    after a put-back. Today's word is written in slice F2."""
    return CODES.get(code, code)


def owed_tasks(page: dict[str, Any]) -> list[Any]:
    """The open-items page's delivered tasks, under whichever key the seat serves them."""
    return page.get(OWED_TASKS_NEW, page.get(OWED_TASKS)) or []


def _our_id(value: Any, said: dict[str, Any]) -> bool:
    alert = said.get("work_kind", said.get(FIELDS["work_kind"])) is not None and said.get("code") is not None
    return bool(_OUR_ID.match(str(value))) or (value is not None and alert)


def _says(name: str, said: dict[str, Any]) -> bool:
    """Whether a field is said by ``name`` itself: an empty one, or an id that is not ours, says nothing."""
    value = said.get(name)
    return value is not None and (name != _SHARED or _our_id(value, said))


def _named(said: Any, names: dict[str, str]) -> Any:
    if isinstance(said, list):
        return [_named(v, names) for v in said]
    if not isinstance(said, dict):
        return said
    out: dict[str, Any] = {}
    for key, value in said.items():
        name = names.get(key)
        ours = name is not None and (_SHARED not in (key, name) or _our_id(value, said))
        if name is None or not ours:
            if key not in out or _says(key, said):  # what stands there was said by the other name, and is ours
                out[key] = _named(value, names)
        elif name not in said or (value is not None and not _says(name, said)):
            out[name] = _named(value, names)
    return out


def known_fields(said: Any) -> Any:
    """What a seat said with every field under the name the readers hold, at any depth. A field already there under
    that name stands, and a name this file does not know is left as it is."""
    return _named(said, _FIELD)


def said_before(said: Any) -> Any:
    """What the workspace holds with every field under the name before."""
    return _named(said, FIELDS)


def said_to(verb: str, said: Any) -> Any:
    """What the workspace sends a seat for ``verb`` of its hand-over program, in names the release before hears."""
    return said_before(said) if verb in HEARD_BEFORE else said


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


def folder_names(name: str) -> tuple[str, ...]:
    """The names a folder may have on a seat, today's first; a folder this file does not know, its own."""
    return (name, *((FOLDERS[name],) if name in FOLDERS else ()))


def task_file_paths(path: str) -> tuple[str, ...]:
    """Where a task's file (``<run dir>/<folder>/<task>/<file>``, by the folder's name of today) may be, in the order
    to look: a task is moved whole, so the first that is there is the one to read."""
    run, folder, task, name = path.rsplit("/", 3)
    return tuple("/".join((run, f, task, name)) for f in folder_names(folder))
