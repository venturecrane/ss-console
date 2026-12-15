"""The hand-over's manifest against the facts, by code (the hand-over re-plan, items 1, 4 and 5).

The facts are ``request/on_matter.json``: one row per document tied to this request, read back by its file id
just before the run (``workrunner_adapters/on_matter.py``): ``{id, name, role, bytes, sha256_now, from}``, ``from``
``before_request`` (the thread's proven deliveries) or ``this_request`` (filed for this very request by the job
the hand-over took over), and ``sha256_before`` where a delivered document was versioned for this request.
Identity is (id, sha), never a name or a role.

The agent's manifest (``result.json`` ``documents``, result.py) is one entry for everything the request needs.
:func:`refusals` is the gate: every need is the email's own words, every id is a row, no id twice, whole new
bytes only over a document filed for this request (an earlier document changes only through proven
``changes``), and every document filed for this request is accounted for. :func:`plan` is what then reaches the
matter: an entry already there at its sha is listed, never filed again.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

from packs.general.handover.result import ALREADY_FILED, NEW, NEW_VERSION, Entry
from packs.general.handover.words import quote_in

#: The facts' file in the run's request folder (written by the driver, read here).
FACTS = "on_matter.json"
BEFORE, THIS = "before_request", "this_request"


def facts(request_dir: Path | None) -> list[dict[str, Any]]:
    """The facts rows, or [] when none were laid out (a request with nothing on the matter for it)."""
    path = request_dir / FACTS if request_dir is not None else None
    if path is None or not path.exists():
        return []
    rows = json.loads(path.read_text(encoding="utf-8"))
    return [r for r in rows if isinstance(r, dict) and r.get("id")] if isinstance(rows, list) else []


def refusals(
    entries: Sequence[Entry], rows: Sequence[dict[str, Any]], request: str, revised: Iterable[str] = ()
) -> list[str]:
    """Why the manifest may not be filed, as codes; [] when it may. ``revised`` names the laid-out documents the
    result's proven ``changes`` make new versions of (each such document counts as accounted for)."""
    by_id = {str(r["id"]): r for r in rows}
    by_name = {str(r.get("name") or ""): str(r["id"]) for r in rows}
    out: list[str] = []
    named = [by_name[n] for n in revised if n in by_name]
    for e in entries:
        if not quote_in(request, e.need):
            out.append("need_not_in_request")
        if not e.id:
            continue
        row = by_id.get(e.id)
        if row is None:
            out.append("id_not_on_matter")
        elif e.is_ == NEW_VERSION and row.get("from") != THIS:
            out.append("whole_new_version_of_an_earlier_document")
        named.append(e.id)
    if len(named) != len(set(named)):
        out.append("id_twice")
    left = [i for i, r in by_id.items() if r.get("from") == THIS and i not in named]
    if left:
        out.append("filed_for_this_request_left_out")
    return sorted(set(out))


def plan(made: Sequence[dict[str, Any]], rows: Sequence[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict]]:
    """(the documents to file, the rows to list as already filed), from each entry as the work step kept it
    (``{is, need, id?, name?, sha256?, size?, revises?}``; a proven change is a ``new_version`` of its file's id).
    Already filed: listed. A new version whose bytes are its row's now: listed, nothing filed. A new document
    whose bytes equal any row's now: listed as that row. Everything else is filed, once."""
    by_id = {str(r["id"]): r for r in rows}
    by_sha = {str(r.get("sha256_now") or ""): r for r in rows}
    to_file: list[dict[str, Any]] = []
    listed: list[dict[str, Any]] = []
    for d in made:
        row = by_id.get(str(d.get("id") or ""))
        if d.get("is") == ALREADY_FILED and row is not None:
            listed.append(row)
        elif row is not None and row.get("sha256_now") == d.get("sha256"):
            listed.append(row)
        elif d.get("is") == NEW and str(d.get("sha256") or "") in by_sha:
            listed.append(by_sha[str(d["sha256"])])
        else:
            to_file.append(d)
    seen: set[str] = set()
    unique = [r for r in listed if not (str(r["id"]) in seen or seen.add(str(r["id"])))]
    return to_file, unique


__all__ = ["BEFORE", "FACTS", "THIS", "facts", "plan", "refusals"]
