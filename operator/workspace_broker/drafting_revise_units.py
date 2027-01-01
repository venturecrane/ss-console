"""A change request on a discovery response: EVERY document the request filed,
named once by file id (2026-11-21).

A discovery request files one document per served set (form, special,
production), and a later task in the same thread re-files into the same file
ids. So the drafts a reply asks to change are not one task's files: they are
every delivered task of the class on the matter whose request is in this
reply's email thread, deduplicated by file id, the NEWEST proof of each file
kept (the newest task's bytes are what the file held when that task read it
back; the runner revises the file as it is now, ``revise/set_run.py``).

A task in the thread whose delivery cannot be paired with its proof by file id
refuses the whole request (``prior_unidentified``): revising the documents
that can be identified and leaving the rest, silently, is not what was asked.

The newest delivery that filed attorney notes names them once (``notes``): the
runner files a new version of them with the revision's changes on top.

Each unit carries a set type hint from the delivery's own served-set rows, or
the file's name; "" when neither says. The runner reads the file's headings and
refuses a file whose headings disagree with a hint.
"""

from __future__ import annotations

import json
import re
from typing import Any, Callable

from .work_kinds import KIND_REVISE_MAX_UNITS

#: The class whose delivery files a document per served set.
SET_CLASS = "discovery_response"
#: Every class whose delivery files one document per set, revised whole: the
#: responses to served sets, and the propounded sets (``revise/propounded_run.py``,
#: 2026-11-26), each named by file id.
SET_CLASSES = frozenset({SET_CLASS, "discovery_set"})
#: The most filed sets one revision takes: one value with the runner's
#: ``job.MAX_UNITS``, declared in operator/contracts/work-kinds.yaml.
MAX_UNITS = KIND_REVISE_MAX_UNITS["drafting"]
#: The tasks read back per matter: every delivery of the class a thread can hold.
MAX_TASKS = 50
#: A served set's label words -> its type, the runner's ``served.SET_TYPES``. The
#: short names are the firm's own ("the amended RFA responses", 2026-12-08).
_NAMES = (
    (re.compile(r"form\s+interrogator|\bfrogs?\b", re.I), "form_interrogatories"),
    (re.compile(r"special\s+interrogator|\bsrogs?\b", re.I), "special_interrogatories"),
    (re.compile(r"production|\brfpd?s?\b", re.I), "requests_for_production"),
    (re.compile(r"admission|\brfas?\b", re.I), "requests_for_admission"),
)


def set_types_named(text: str) -> set[str]:
    """Every kind of served set a text names (an email may name several)."""
    return {kind for pat, kind in _NAMES if pat.search(text or "")}


def set_type_of(name: str, served_rows: list[Any]) -> str:
    """The set a filed file answers: its served-set row's label, else its own name."""
    stem = name[:-5] if name.lower().endswith(".docx") else name
    labels = [str(r.get("set") or "") for r in served_rows if isinstance(r, dict) and r.get("document") in (name, stem)]
    for text in [*labels, name]:
        hits = {kind for pat, kind in _NAMES if pat.search(text)}
        if len(hits) == 1:
            return hits.pop()
    return ""


def collect(
    db: Any,
    delivered: list[dict[str, Any]],
    in_thread: Callable[[dict[str, Any]], bool],
    notes_from: Callable[[dict[str, Any]], bool] | None = None,
) -> tuple[dict[str, Any] | None, str]:
    """(the runner's ``revise`` block, "") or (None, the task id that cannot be
    identified by file id). ``delivered`` is newest first. ``notes_from``: the
    tasks whose attorney notes may be named (the thread's own, never a task that
    only holds a draft of the same set); None names none."""
    tasks = [r for r in delivered if in_thread(r)]
    units: dict[str, dict[str, Any]] = {}
    forms: dict[str, dict[str, Any]] = {}
    notes: dict[str, Any] | None = None
    for row in tasks:
        files = db.proven_files(row["id"])
        if not files or not row.get("folder_id"):
            return None, str(row["id"])
        served = (json.loads(row.get("delivery_json") or "{}") or {}).get("served_sets") or []
        for f in files:
            if notes is None and notes_from is not None and notes_from(row) and f.get("role") == "attorney_notes":
                notes = {k: f[k] for k in ("file_id", "name", "size", "sha256")} | {"folder_id": str(row["folder_id"])}
            if f.get("role") == FORM_ROLE and f["file_id"] not in forms:
                # A court form code filled: named to the runner, never a unit it revises (a change to
                # a filed form is SMD's by hand).
                keep = {k: f[k] for k in ("file_id", "name", "size", "sha256")}
                forms[f["file_id"]] = keep | {"role": FORM_ROLE, "prior_task_id": str(row["id"])}
            if f.get("role") != "draft" or f["file_id"] in units:
                continue  # an older task's copy of a file a newer task re-filed
            units[f["file_id"]] = {
                "file_id": f["file_id"],
                "name": f["name"],
                "size": f["size"],
                "sha256": f["sha256"],
                "set_type": set_type_of(f["name"], served),
                "prior_task_id": str(row["id"]),
                "folder_id": str(row["folder_id"]),
            }
    if not units:
        return None, str(tasks[0]["id"]) if tasks else ""
    block: dict[str, Any] = {
        "prior_task_id": str(tasks[0]["id"]),
        "folder_id": str(tasks[0]["folder_id"]),
        "units": list(units.values()),
    }
    if notes is not None and notes["file_id"] not in units:
        block["notes"] = notes  # the newest delivery's attorney notes: the runner files their new version
    if forms:
        block["forms"] = list(forms.values())  # the court forms the deliveries filed: never revised here
    return block, ""


#: A filed file that is not a set's document: an exhibit PDF and the old kind's index of them.
EXHIBIT_ROLES = ("exhibit", "exhibit_index")
#: A court's form code filled on the firm's own copy (form interrogatories): never a unit of a revision.
FORM_ROLE = "form"


def exhibit_files(db: Any, delivered: list[dict[str, Any]], task_ids: set[str]) -> list[dict[str, Any]]:
    """Every exhibit file the named deliveries filed, by file id, the newest proof of each
    kept (``delivered`` is newest first), for a revision the firm's workspace makes: it lays
    them out with the sets and changes them and their index itself (``seat_revise``)."""
    out: dict[str, dict[str, Any]] = {}
    for row in delivered:
        if str(row["id"]) not in task_ids:
            continue
        for f in db.proven_files(row["id"]) or []:
            if f.get("role") in EXHIBIT_ROLES and f["file_id"] not in out:
                keep = {k: f[k] for k in ("file_id", "name", "size", "sha256", "role")}
                out[f["file_id"]] = keep | {"prior_task_id": str(row["id"]), "folder_id": str(row["folder_id"])}
    return list(out.values())


def _filed_kinds(row: dict[str, Any]) -> set[str]:
    try:
        files = (json.loads(row.get("delivery_json") or "{}") or {}).get("files") or []
    except (TypeError, ValueError):
        return set()
    return {k for f in files if isinstance(f, dict) for k in set_types_named(str(f.get("name") or ""))}


def every_filed(
    db: Any, delivered: list[dict[str, Any]], block: dict[str, Any], kinds: frozenset[str] | None
) -> tuple[dict[str, Any] | None, str]:
    """A change asked of KINDS of paper ("correct all RFP, RFA and SROG", 2026-12-08) reaches every
    filed paper of those kinds on the matter, whichever request filed it and in whichever thread,
    SMD's hand deliveries included, each by its file id (the newest copy); ``kinds`` None is every
    paper of the class. They are added to the thread's own units, never in place of them: which
    units the instruction touches is the runner's reading (``set_units.in_scope``). The thread's
    prior task, folder and notes are kept. (None, task id) when one cannot be identified."""

    def holds(row: dict[str, Any]) -> bool:
        return kinds is None or bool(_filed_kinds(row) & kinds)

    wide, bad = collect(db, delivered, holds)
    if wide is None:
        return (None, bad) if bad else (block, "")
    have = {u["file_id"] for u in block["units"]}
    more = [u for u in wide["units"] if u["file_id"] not in have and (kinds is None or u["set_type"] in kinds)]
    return {**block, "units": [*block["units"], *more]}, ""


__all__ = [
    "EXHIBIT_ROLES",
    "MAX_TASKS",
    "MAX_UNITS",
    "SET_CLASS",
    "SET_CLASSES",
    "collect",
    "every_filed",
    "exhibit_files",
    "set_type_of",
    "set_types_named",
]
