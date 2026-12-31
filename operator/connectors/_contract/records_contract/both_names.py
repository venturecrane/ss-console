"""A stored name said two ways, heard as one, by every program on the seat.

The programs hold a field, and store it, by the Product Definition's name (``task_id``). What a seat stored before
2026-12-30, and what a workspace not yet released says to it, is the name it had before (``job_id``): each reader here
hears both and hands on the new one, so nothing past this file sees two. The broker, the runner and the overlay import
this one file. Programs off the seat have their own (``operator/bin/lib/seat_names.py``).

An entry that says a field both ways is one entry. The release before this one reads what this one stores, and is put
back over it.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

#: The stored names an image writes, and the newest it hears and can move back at its boot: 1 is those before, 2 the
#: new. An image's build records both (``templates/gen-image-capabilities.py``), and the release tool puts no seat back
#: on an image that undoes less than one the seat has run wrote (``bin/lib/fleet/stored_names.py``).
IMAGE = {"writes": 2, "undoes": 2}
#: The key of a field in a Record entry, a queued request, an envelope or a saved row: the name, and the one it had before.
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
#: What a request to the broker calls these, and nothing stored does.
ASKED = {"exclude_task_id": "exclude_job_id", "for_task": "for_job"}
#: The keys of the switch that hands requests to the workspace, in the seat's authored proofs file, the one file SMD writes rather than the seat.
SWITCHES = {"handed_reasons": "handover_reasons", "handed_options": "handover_options"}
#: ``task_id`` is also the runtime's own id on every tool call's entry, and the client's system's id of a calendar
#: task. Ours is a ULID and neither of those is, so only a ULID is heard as ours, or what an alert says beside
#: its ``work_kind`` and ``code``: one about no single task (a month's cost limit) names there what it is about.
SHARED = "task_id"
_ALERT = ("work_kind", "code")
_ULID_CHAR = "[0-9A-HJKMNP-TV-Z]"
_ULID = re.compile(rf"\A{_ULID_CHAR}{{26}}\Z")

_STOPPED = ("drafting", "medchron", "demand", "workspace")
#: The kinds of task a held reply can be recorded as the reply of (the broker's ``reply_binding.TASK_KINDS``): ``task``
#: is ``{"kind": <one>, "task_id": <ULID>}``.
TASK_KINDS = frozenset(
    {"demand_task", "drafting_task", "litigation_task", "medchron_task", "negotiation_task", "note_task"}
)
#: What a field says: an owed item's kind and reason, how it closed, a proof's code, the kind a reply is bound to.
WORDS = {
    "task_stopped": "job_stopped",
    **{f"{k}_task_stopped": f"{k}_job_stopped" for k in _STOPPED},
    **{k: k.replace("_task", "_job") for k in (*TASK_KINDS, "records_task")},
    "handed_task": "handover_job",
    **{f"handed_{how}": f"handover_{how}" for how in ("delivered", "already_answered", "nothing_asked", "covered")},
}
#: What our prose calls our own work, today's words and then those before: the checks that keep the system's words out
#: of what a firm reads look for both. Each is a pattern only we say, never "task" alone: a firm's own document says
#: a worker's tasks, the task's physical demands, a task force and a task order.
_KEPT = r"(?=\s+(?:stage|run|rule|budget|ledger|verdict|folder|cap)\b)"
PHRASES = {
    "id": ("task id", "task_id", "job id", "job_id"),
    "rule": ("task rule", "job rule"),
    "drafting": ("drafting task", "drafting job"),
    "under": (r"under the task(?!\s+(?:order|force)\b)", "under the job"),
    "own": (r"the task['’]s" + _KEPT, r"the job['’]s" + _KEPT),
}
_NOW = {was: name for name, was in WORDS.items()}
_FIELD = {was: name for name, was in FIELDS.items()}
_ASKED = _FIELD | {was: name for name, was in ASKED.items()}
_FILE_FIELD = _FIELD | {was: name for name, was in FILE_FIELDS.items()}
#: How the seat's programs write JSON out: close or spaced, plain or escaped.
_WRITTEN: tuple[dict[str, Any], ...] = tuple(
    {"separators": gaps, "ensure_ascii": plain} for gaps in ((",", ":"), (", ", ": ")) for plain in (True, False)
)
#: Where an entry or a row says one of :data:`WORDS`.
_SAYS = ("kind", "reason", "code", "closed_why", "wake_kind", "reply_binding")
#: What :func:`row` calls the runtime's own id, or the client's system's, so that ``task_id`` is ours or nothing.
THEIRS = "runtime_task_id"


def _is_ulid(value: Any) -> bool:
    return isinstance(value, str) and bool(_ULID.match(value))


def _alert(said: dict[str, Any]) -> bool:
    return all(said.get(k, said.get(FIELDS.get(k, k))) is not None for k in _ALERT)


def _ours(name: str, value: Any, said: dict[str, Any]) -> bool:
    """Whether a field said beside ``said`` is ours: any but an id that is neither a ULID nor an alert's own."""
    if name != SHARED or _is_ulid(value):
        return True
    return value is not None and _alert(said) and not _is_ulid(said.get(FIELDS[SHARED]))


def _named(said: Any, names: dict[str, str]) -> Any:
    if isinstance(said, list):
        return [_named(v, names) for v in said]
    if not isinstance(said, dict):
        return said
    out: dict[str, Any] = {}
    for key, value in said.items():
        name = names.get(key)
        if name is None or not _ours(name, value, said):
            if value is None and out.get(key) is not None:
                continue  # said by the name before, and nothing by this one
            out[key] = _named(value, names)
        elif said.get(name) is None:
            out[name] = _named(value, names)
        elif not _ours(name, said[name], said):
            out[key] = _named(value, names)  # another's ``task_id`` stands where it is
    return out


def fields(said: Any) -> Any:
    """What was said with every field under its name of today, at any depth; anything else as it is. Where another's
    ``task_id`` is in the same place, ours keeps the name before (:func:`row` parts the two)."""
    return _named(said, _FIELD)


def file_fields(said: Any) -> Any:
    """:func:`fields` for a task's own saved file, whose keys are more (:data:`FILE_FIELDS`)."""
    return _named(said, _FILE_FIELD)


def _as_the_release_before_reads(said: Any) -> Any:
    """An alert about no single task (a month's cost limit) keeps what it is about under the name before: that
    release hears only a ULID by today's, so put back over this one it would alert SMD again. Goes in slice F2."""
    if isinstance(said, dict) and said.get(SHARED) is not None and _alert(said) and not _is_ulid(said[SHARED]):
        return {FIELDS[SHARED] if key == SHARED else key: value for key, value in said.items()}
    return said


def stored(held: Any) -> Any:
    """What a program holds, as it is stored. The two are the same, unless the program was handed the name before."""
    return _as_the_release_before_reads(fields(held))


def stored_json(held: Any, **how: Any) -> str:
    """:func:`stored`, written out as text; :func:`read_json` reads it back from a file. ``how`` is ``json.dumps``'s."""
    return json.dumps(stored(held), **how)


def stored_file(held: Any) -> Any:
    """:func:`stored` for a task's own saved file; :func:`file_fields` reads it back."""
    return file_fields(held)


def stored_word(word: str) -> str:
    """A word as it is stored: the whole of it, or what stands before its first colon. :func:`heard` reads it."""
    return heard(word)


def _words(said: dict[str, Any]) -> dict[str, Any]:
    return said | {k: heard(said[k]) for k in _SAYS if isinstance(said.get(k), str)}


def stored_row(held: dict[str, Any]) -> dict[str, Any]:
    """A Record entry's metadata or an owed item as it is stored; :func:`row` reads it back."""
    return _words(stored(held))


def stored_text(raw: Any) -> Any:
    """A Record entry's metadata already written out as text, as it is stored. The spacing stays the writer's, since a
    few readers look for ``"name":"value"`` in the text; what is not a JSON object, or says no name from before, is given
    back as it came."""
    try:
        held = json.loads(raw)
    except (TypeError, ValueError):
        return raw
    said = stored_row(held) if isinstance(held, dict) else held
    if said == held:
        return raw
    written = next((how for how in _WRITTEN if json.dumps(held, **how) == raw), _WRITTEN[0])
    return json.dumps(said, **written)


def switch(said: dict[str, Any], key: str) -> Any:
    """What the authored proofs file says of a handed request switch (:data:`SWITCHES`), by its name or the one before,
    and each reason in it as it is said today: a client's file is not rewritten to say it."""
    found = said.get(key, said.get(SWITCHES[key]))
    return [heard(v) if isinstance(v, str) else v for v in found] if isinstance(found, list) else found


def read_json(path: Path) -> Any:
    """A saved request or marker, its fields under their names of today. Raises as ``json.loads`` and the read do.
    A file with none of the names before in it already says today's, so it is not walked: that walk costs more than the
    read, and a kind of work reads every task's state file several times a pass. One with an escaped letter in it is
    walked too: a name may be written that way."""
    raw = path.read_text(encoding="utf-8")
    said = json.loads(raw)
    return fields(said) if "\\u00" in raw or any(f'"{was}"' in raw for was in _FIELD) else said


def read_text(raw: Any) -> dict[str, Any]:
    """The object a stored text holds (a row's envelope), its fields under their names of today; {} for anything else."""
    try:
        said = fields(json.loads(raw or "{}"))
    except ValueError:
        return {}
    return said if isinstance(said, dict) else {}


def heard(word: str) -> str:
    """A word as it is said today: the whole of it, or what stands before its first colon
    (``drafting_job:<id>:1:delivered``). Any other comes back as it is."""
    head, colon, rest = word.partition(":")
    return _NOW.get(head, head) + colon + rest


def phrases(*which: str) -> str:
    """The pattern that finds any of the :data:`PHRASES` asked for, said either way."""
    return "|".join(one for name in which for one in PHRASES[name])


def spellings(word: str) -> tuple[str, str]:
    """A word both ways, today's first whichever is asked by, for ``IN (?, ?)``; one with a single spelling is given
    twice."""
    word = heard(word)
    head, colon, rest = word.partition(":")
    return word, WORDS.get(head, head) + colon + rest


def row(said: dict[str, Any]) -> dict[str, Any]:
    """A Record entry's metadata or an owed item, its fields and the words they say as they are said today. A
    ``task_id`` that is not ours goes under :data:`THEIRS`, so whoever asks for ``task_id`` is given ours."""
    if said.get(SHARED) is not None and not _ours(SHARED, said[SHARED], said):
        said = {THEIRS if key == SHARED else key: value for key, value in said.items()}
    return _words(fields(said))


def asked(said: Any) -> Any:
    """One request to the broker as a program of today's release says it. A workspace released before this seat says
    the names before (``operator/bin/lib/seat_names.said_before``). ``lane`` is also what a send names its authored
    route by, so a request that says it keeps it beside the kind of work it may mean."""
    if not isinstance(said, dict):
        return said  # for the broker to refuse
    return _words(_named(said, _ASKED)) | ({"lane": said["lane"]} if "lane" in said else {})


def binding(said: Any) -> Any:
    """What ties a send to its task, ``{"kind": "drafting_task", "task_id": <ULID>}``. Only those two keys are heard:
    any other, or both names of the id, is left as it was said for its reader to refuse."""
    if not (isinstance(said, dict) and isinstance(said.get("kind"), str)):
        return said
    known = said | {"kind": heard(said["kind"])}
    was = FIELDS[SHARED]
    if set(said) == {"kind", was} and _is_ulid(said[was]):
        known = {"kind": known["kind"], SHARED: said[was]}
    return known


def sql(name: str, column: str = "metadata") -> str:
    """The SQL that reads a field of a JSON column by either name; it agrees with :func:`row`. ``name`` and
    ``column`` are the caller's own words, never a value."""
    said, was = (f"json_extract({column},'$.{n}')" for n in (name, FIELDS[name]))
    if name != SHARED:
        return f"ifnull({said}, {was})"
    ulid = f"GLOB '{_ULID_CHAR * 26}'"
    beside = f"{sql('work_kind', column)} IS NOT NULL AND json_extract({column},'$.code') IS NOT NULL AND ifnull({was} {ulid}, 0) = 0"
    return f"ifnull(CASE WHEN {said} {ulid} OR ({beside}) THEN {said} END, {was})"


__all__ = [
    "ASKED",
    "FIELDS",
    "FILE_FIELDS",
    "IMAGE",
    "PHRASES",
    "SHARED",
    "SWITCHES",
    "TASK_KINDS",
    "THEIRS",
    "WORDS",
    "asked",
    "binding",
    "fields",
    "file_fields",
    "heard",
    "phrases",
    "read_json",
    "row",
    "spellings",
    "sql",
    "stored",
    "stored_file",
    "stored_json",
    "stored_row",
    "stored_text",
    "stored_word",
    "switch",
]
