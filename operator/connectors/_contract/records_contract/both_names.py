"""A stored name said two ways, heard as one, by every program on the seat.

A later release writes the Product Definition's names into the Record, the rows and the files (``task_id`` for
``job_id``); this one writes the names it always has. Put back to this release, a seat holds what the later one wrote,
so each reader here hears both and nothing past this file sees two. The broker, the runner and the overlay import this
one file. Programs off the seat have their own (``operator/bin/lib/seat_names.py``).

A name already there under its known spelling stands, so an entry that says it both ways is one entry. Nothing is
written back: what a row or a file says stays as it was said.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

#: The stored names an image writes, and the newest it hears and can move back at its boot: 1 is the known ones, 2 the
#: new. An image's build records both (``templates/gen-image-capabilities.py``), and the release tool puts no seat back
#: on an image that undoes less than one the seat has run wrote (``bin/lib/fleet/stored_names.py``).
IMAGE = {"writes": 1, "undoes": 2}
#: The key of a field in a Record entry, a queued request, an envelope or a saved row: the new name, and the known one.
FIELDS = {
    "task_id": "job_id",
    "work_kind": "lane",
    "wake_task_id": "wake_job_id",
    "prior_task_id": "prior_job_id",
    "prior_task": "prior_job",
    "work_kind_key": "lane_key",
}
#: The same, in a task's own saved files only: ``task`` is too common a word to be heard so anywhere else.
FILE_FIELDS = {"task": "job", "by_work_kind": "by_lane", "task_cap_usd": "job_cap_usd"}
#: The hand-over switch's keys in the seat's authored proofs file, the one file SMD writes rather than the seat.
SWITCHES = {"handed_reasons": "handover_reasons", "handed_options": "handover_options"}
#: ``task_id`` is also the runtime's own id on every tool call's entry, and the client's system's id of a calendar
#: task. Ours is a ULID and neither of those is, so only a ULID is heard as ours.
SHARED = "task_id"
_ULID_CHAR = "[0-9A-HJKMNP-TV-Z]"
_ULID = re.compile(rf"\A{_ULID_CHAR}{{26}}\Z")

_STOPPED = ("drafting", "medchron", "demand", "workspace")
#: The job kinds a held reply can be recorded as the reply of (the broker's
#: ``reply_binding.JOB_KINDS``): ``job`` is ``{"kind": <one>, "job_id": <ULID>}``.
TASK_KINDS = frozenset({"demand_job", "drafting_job", "litigation_job", "medchron_job", "negotiation_job", "note_job"})
#: What a field says: an owed item's kind and reason, how it closed, a proof's code, the kind a reply is bound to.
WORDS = {
    "task_stopped": "job_stopped",
    **{f"{k}_task_stopped": f"{k}_job_stopped" for k in _STOPPED},
    **{k.replace("_job", "_task"): k for k in (*TASK_KINDS, "records_job")},
    "handed_task": "handover_job",
    **{f"handed_{how}": f"handover_{how}" for how in ("delivered", "already_answered", "nothing_asked", "covered")},
}
_NEW = {old: new for new, old in WORDS.items()}
#: Where an entry or a row says one of :data:`WORDS`.
_SAYS = ("kind", "reason", "code", "closed_why", "wake_kind", "reply_binding")


def _ours(key: str, value: Any, names: dict[str, str]) -> bool:
    return key in names and (key != SHARED or (isinstance(value, str) and bool(_ULID.match(value))))


def _known(said: Any, names: dict[str, str]) -> Any:
    if isinstance(said, list):
        return [_known(v, names) for v in said]
    if not isinstance(said, dict):
        return said
    out: dict[str, Any] = {}
    for key, value in said.items():
        name = names[key] if _ours(key, value, names) else key
        if name != key and said.get(name) is not None:
            continue  # said both ways: the known name stands
        if name == key and value is None and key in out:
            continue  # the known name is there and says nothing: the new one is what was said
        out[name] = _known(value, names)
    return out


def fields(said: Any) -> Any:
    """What was said with every field under its known name, at any depth; anything else as it is."""
    return _known(said, FIELDS)


def file_fields(said: Any) -> Any:
    """:func:`fields` for a task's own saved file, whose keys are more (:data:`FILE_FIELDS`)."""
    return _known(said, FIELDS | FILE_FIELDS)


def switch(said: dict[str, Any], key: str) -> Any:
    """What the authored proofs file says of a hand-over switch (:data:`SWITCHES`), by its known name or the new one."""
    return said.get(key, said.get(next(new for new, known in SWITCHES.items() if known == key)))


def read_json(path: Path) -> Any:
    """A saved request or marker, its fields under their known names. Raises as ``json.loads`` and the read do."""
    return fields(json.loads(path.read_text(encoding="utf-8")))


def read_text(raw: Any) -> dict[str, Any]:
    """The object a stored text holds (a row's envelope), its fields under their known names; {} for anything else."""
    try:
        said = fields(json.loads(raw or "{}"))
    except ValueError:
        return {}
    return said if isinstance(said, dict) else {}


def heard(word: str) -> str:
    """A word as it is known: the whole of it, or what stands before its first colon
    (``drafting_task:<id>:1:delivered``). Any other comes back as it is."""
    head, colon, rest = word.partition(":")
    return WORDS.get(head, head) + colon + rest


def spellings(word: str) -> tuple[str, str]:
    """A known word both ways, for ``IN (?, ?)``; one with a single spelling is given twice."""
    head, colon, rest = word.partition(":")
    return word, _NEW.get(head, head) + colon + rest


def row(said: dict[str, Any]) -> dict[str, Any]:
    """A Record entry's metadata or an owed item, its fields and the words they say as they are known."""
    out: dict[str, Any] = fields(said)
    return out | {k: heard(out[k]) for k in _SAYS if isinstance(out.get(k), str)}


def sql(name: str, column: str = "metadata") -> str:
    """The SQL that reads a field of a JSON column by either name; it agrees with :func:`fields`. ``name`` and
    ``column`` are the caller's own words, never a value."""
    new = next(n for n, known in FIELDS.items() if known == name)
    said = f"json_extract({column},'$.{new}')"
    if new == SHARED:
        said = f"CASE WHEN {said} GLOB '{_ULID_CHAR * 26}' THEN {said} END"
    return f"ifnull(json_extract({column},'$.{name}'), {said})"


__all__ = [
    "FIELDS",
    "FILE_FIELDS",
    "IMAGE",
    "SHARED",
    "SWITCHES",
    "TASK_KINDS",
    "WORDS",
    "fields",
    "file_fields",
    "heard",
    "read_json",
    "row",
    "spellings",
    "sql",
    "switch",
]
