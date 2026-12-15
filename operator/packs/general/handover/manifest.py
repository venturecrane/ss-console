"""The hand-over's manifest against the facts, by code (the hand-over re-plan, items 1, 4 and 5).

The facts are ``request/on_matter.json``: one row per document tied to this request, read back by its file id
just before the run (``workrunner_adapters/on_matter.py``): ``{id, name, role, bytes, sha256_now, from}``, ``from``
``before_request`` (the thread's proven deliveries) or ``this_request`` (filed for this very request by the job
the hand-over took over), ``delivered_before`` on every document the thread delivered before this request, and
``sha256_before`` where such a document was versioned for this request. Identity is (id, sha), never a name.

The agent's manifest (``result.json`` ``documents``, result.py) is one entry for everything the request needs;
the work step keeps each as a document (``{is, needs, id?, name?, sha256?, size?, revises?, proven?}``, ``proven``
on a new version code wrote and proved from ``changes``). :func:`merged` makes one document of every entry with
the same bytes (or the same filed id), whatever needs it covers. :func:`refusals` is the gate, run on the kept
documents in the work step and again on the bytes to be filed in ``code_check``: every need is the email's own
words, every id is a row, one id is one thing, whole new bytes never over a document delivered before this
request (it changes only through proven ``changes``), and every document filed for this request is accounted
for. Whether the list covers ALL the request asks is not code's: the second reader judges it (``left_undone``).
:func:`plan` is what then reaches the matter: an entry already there at its sha is listed, never filed again.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from packs.general.handover.result import ALREADY_FILED, NEW, NEW_VERSION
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


def _needs(d: dict[str, Any]) -> list[str]:
    return list(d.get("needs") or ([d["need"]] if d.get("need") else []))


def merged(docs: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """One document per document: entries with the same bytes, or the same id already filed, become one, carrying
    every need they cover. A version (it names the file it replaces) is kept over a new file of the same bytes."""
    out: list[dict[str, Any]] = []
    by_key: dict[tuple[str, str], dict[str, Any]] = {}
    for d in docs:
        key = ("id", str(d.get("id"))) if d.get("is") == ALREADY_FILED else ("sha", str(d.get("sha256")))
        held = by_key.get(key)
        if held is None:
            held = by_key[key] = {k: v for k, v in d.items() if k != "need"} | {"needs": _needs(d)}
            out.append(held)
            continue
        held["needs"] = [*held["needs"], *(n for n in _needs(d) if n not in held["needs"])]
        if d.get("revises") and not held.get("revises"):
            held.update({k: d[k] for k in ("is", "id", "revises", "proven") if k in d})
    return out


def _earlier(row: dict[str, Any]) -> bool:
    """A document the thread delivered before this request (versioned for it or not)."""
    return row.get("from") != THIS or bool(row.get("delivered_before")) or "sha256_before" in row


def refusals(docs: Sequence[dict[str, Any]], rows: Sequence[dict[str, Any]], request: str) -> list[str]:
    """Why the kept documents may not be filed, as codes; [] when they may."""
    by_id = {str(r["id"]): r for r in rows}
    out: list[str] = []
    what: dict[str, set[tuple[str, str]]] = {}
    for d in docs:
        if any(not quote_in(request, n) for n in _needs(d)) or (not d.get("proven") and not _needs(d)):
            out.append("need_not_in_request")
        fid = str(d.get("id") or "")
        if not fid:
            continue
        row = by_id.get(fid)
        if row is None:
            out.append("id_not_on_matter")
            continue
        if d.get("is") == NEW_VERSION and not d.get("proven") and _earlier(row):
            out.append("whole_new_version_of_an_earlier_document")
        kind = "listed" if d.get("is") == ALREADY_FILED else ("changed" if d.get("proven") else "whole")
        what.setdefault(fid, set()).add((kind, "" if kind == "listed" else str(d.get("sha256"))))
    if any(len(v) > 1 for v in what.values()):
        out.append("id_twice")
    if any(r.get("from") == THIS and i not in what for i, r in by_id.items()):
        out.append("filed_for_this_request_left_out")
    return sorted(set(out))


def plan(made: Sequence[dict[str, Any]], rows: Sequence[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict]]:
    """(the documents to file, the rows to list as already filed), from the merged documents. Already filed:
    listed. A new version whose bytes are its row's now: listed, nothing filed. A new document whose bytes equal
    any row's now: listed as that row. Everything else is filed, once."""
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


__all__ = ["BEFORE", "FACTS", "THIS", "facts", "merged", "plan", "refusals"]
