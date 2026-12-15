"""A revision's delivered documents: which they are (the broker's revise block) and where they are laid out.

A seat revise job's envelope carries ``revise`` from the broker's routing
(workspace_broker/drafting_route.py ``route``): ``prior_job_id``,
``folder_id``, and the delivered documents by file id, as ``units`` for a
discovery response or a propounded set (one per filed set, deduplicated by file
id across the thread's deliveries, drafting_revise_units.py) and as ``files``
(role ``draft`` or ``attorney_notes``) for any other class, plus ``notes`` (the
newest attorney notes) when a set delivery filed them. Each is fetched by id as
the firm has it now, whoever filed it, so a revision of the old lane's draft is
the same as one of ours.

A DOCUMENT IS ITS FILE ID. Each is kept by its file id from the envelope to
the new version (``delivered-by-id.json``: id -> the name it is laid out under
and the sha256 it was read at), and each is revised in place by that id, as
the drafting lane revises each unit (jobs/drafting/revise/set_run.py, by unit,
never by name). The drafter sees only names, in the ``delivered`` folder, and
names the one a document revises, so each laid-out name stands for one file
id. Two filed documents may carry one name (one thread holding two deliveries
of one set, 2026-12-06: both "Responses SI 1.docx", in different folders):
each such copy is laid out as "<name> (filed copy N of M)<ext>", N in the
envelope's order, so both are revised. Only names that still collide after
that end the run ``revise_ambiguous_delivery``, and a delivered file that is
gone from the matter ends it ``revise_delivered_file_missing``: both before
any paid work and before anything is written.

THE FIRM'S COPY IS THE DOCUMENT WHEN IT REPLACED OURS (2026-12-14). A firm that
deletes our file and saves its edited copy anywhere on the matter (beside it,
or in a folder of its own) has moved the document to another file id. The seat
finds that copy (revise_lineage.py: a name holding ours narrows where to look,
and only a copy holding most of our document's paragraphs, and naming no other
party in them, is ours; never one we wrote), reads it, and the entry is kept under
THE COPY'S file id, so the new version is filed onto it (``based_on`` names our
delivered file). A delivered file still there is revised as it is, whatever
sits beside it. None, or several, such copies of a gone file hold the run.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from workrunner_adapters.seat_calls import SeatCall

AMBIGUOUS = "revise_ambiguous_delivery"

#: Named for its keying: a file from before the id keying (keyed by name) is never read as this one.
KEPT = "delivered-by-id.json"


def delivered_of(revise: dict[str, Any]) -> dict[str, str]:
    """A revise block's delivered documents: file id -> the name it was filed under."""
    rows = [*(revise.get("units") or []), *(revise.get("files") or [])]
    if isinstance(revise.get("notes"), dict):
        rows.append(revise["notes"])
    return {str(r["file_id"]): Path(str(r["name"])).name for r in rows if r.get("file_id") and r.get("name")}


def laid_names(named: dict[str, str]) -> dict[str, str] | None:
    """File id -> the name it is laid out under: its filed name, or, when other delivered files share that
    name (compared as a case-blind file system would), "<stem> (filed copy N of M)<ext>". None when two
    would still share a laid-out name."""
    groups: dict[str, list[str]] = {}
    for fid, name in named.items():
        groups.setdefault(name.casefold(), []).append(fid)
    out = {}
    for ids in groups.values():
        for n, fid in enumerate(ids, start=1):
            name = Path(named[fid])
            out[fid] = name.name if len(ids) == 1 else f"{name.stem} (filed copy {n} of {len(ids)}){name.suffix}"
    return out if len({v.casefold() for v in out.values()}) == len(out) else None


def lay_out_delivered(seat: SeatCall, job: dict[str, Any], inputs: Path) -> dict[str, Any]:
    """A revision's delivered documents fetched by id as the firm has them now.

    Returns {"folder_id", "files": {file id: {"name", "base_sha256"}}}, or {"error": code} when they
    could not all be laid out. The sha256 is what a new version must still find on the matter before it
    is sent (seat_calls ``file_version``). The delivered exhibits are laid out with the documents, by their
    names; the size and role kept here say which is which and what each weighs, and the kind reads a file's
    size and pages through the Doorway (doc_pages.py ``pdf_facts``) before it cuts anything.
    """
    revise, kept = job["revise"], inputs / KEPT
    if kept.exists():
        return json.loads(kept.read_text())
    named = delivered_of(revise)
    if not named:
        return {"error": "revise_nothing_delivered"}
    laid = laid_names(named)
    if laid is None:
        return {"error": AMBIGUOUS}
    folder = inputs / "delivered"
    folder.mkdir(parents=True, exist_ok=True)
    args = {"matter_id": job["matter_id"], "files": laid, "dest": str(folder), "lineage": lineage_of(revise, named)}
    got = seat("pull_files", args)
    if not got.get("ok"):
        return {"error": f"revise_{got.get('error') or 'not_pulled'}"}
    shas, roles, came = got["sha256"], roles_of(revise), deliveries_of(revise)
    current: dict[str, dict[str, str]] = dict(got.get("current") or {})
    gone = {str(f) for f in got.get("gone") or []}
    files = {}
    for fid, name in laid.items():
        if fid not in shas:
            continue  # a note, exhibit or index the firm deleted and no copy of ours kept: the revision goes on
        entry = {"name": name, "base_sha256": shas[fid], "bytes": (folder / name).stat().st_size,
                 "role": roles.get(fid), **came.get(fid, {})}  # fmt: skip
        if fid in gone:
            entry["gone"] = True  # read as we filed it; the firm deleted it, so nothing is filed onto it
        copy = current.get(fid)
        if copy:
            # The firm's copy is the document now (revise_lineage.py): it is what was read, and its id is the
            # file the new version goes onto, never our delivered file's.
            entry["based_on"] = {"delivered": fid, "name": str(copy["name"]), "why": str(copy["why"])}
        files[str(copy["file_id"]) if copy else fid] = entry
    out: dict[str, Any] = {"folder_id": str(revise.get("folder_id") or ""), "files": files}
    forms = forms_of(revise)
    if forms:
        out["forms"] = forms  # named, never laid out: a revision never changes a filed court form
    kept.write_text(json.dumps(out, indent=1))
    return out


def lineage_of(revise: dict[str, Any], named: dict[str, str]) -> dict[str, Any]:
    """What the seat finds each delivered file's firm copy by (revise_lineage.py): its filed name, the folder
    and delivery that filed it, the sha256 and size it was filed at (its words are read from those bytes), and
    every file id the block names (never taken for a firm copy)."""
    came = deliveries_of(revise)
    rows = [*(revise.get("units") or []), *(revise.get("files") or []), *(revise.get("forms") or [])]
    if isinstance(revise.get("notes"), dict):
        rows.append(revise["notes"])
    filed = {
        str(r["file_id"]): {k: r[k] for k in ("sha256", "size") if r.get(k) is not None}
        for r in rows
        if r.get("file_id")
    }
    roles = roles_of(revise)
    files = {
        fid: {"name": name, **({"role": roles[fid]} if fid in roles else {}), **came.get(fid, {}), **filed.get(fid, {})}
        for fid, name in named.items()
    }
    return {"files": files, "named": sorted({str(r["file_id"]) for r in rows if r.get("file_id")})}


def forms_of(revise: dict[str, Any]) -> dict[str, dict[str, str]]:
    """The court forms the revised deliveries filed (the broker's ``forms``), by name: the delivery that filed
    each. Never laid out or revised; the kind stops a revision that would change one (forms_step.py)."""
    out: dict[str, dict[str, str]] = {}
    for r in revise.get("forms") or []:
        if isinstance(r, dict) and r.get("name"):
            out[Path(str(r["name"])).name] = {
                "delivery": str(r.get("prior_job_id") or revise.get("prior_job_id") or "")
            }
    return out


def deliveries_of(revise: dict[str, Any]) -> dict[str, dict[str, str]]:
    """Each delivered file id's delivery (the job that filed it) and the folder it was filed in, as the
    broker's revise block names them (drafting_revise_units.py: each unit and exhibit file carries its own)."""
    out: dict[str, dict[str, str]] = {}
    rows = [*(revise.get("units") or []), *(revise.get("files") or [])]
    if isinstance(revise.get("notes"), dict):
        rows.append(revise["notes"])
    for r in rows:
        if r.get("file_id"):
            job = str(r.get("prior_job_id") or revise.get("prior_job_id") or "")
            out[str(r["file_id"])] = {
                "delivery": job,
                "folder_id": str(r.get("folder_id") or revise.get("folder_id") or ""),
            }
    return out


def came_from(delivered: dict[str, Any]) -> dict[str, dict[str, str]]:
    """The ``deliveries`` read (packs/law_ca/documents/revise/exhibits.py ``DELIVERIES``): each delivered
    file's laid-out name -> the delivery that filed it and its role. A new exhibit is labelled on from its
    own document's delivery, and a separate index file is found in it. A file laid out before deliveries were
    kept (an older ``delivered-by-id.json``) says none: one delivery, as before."""
    out = {
        str(e["name"]): {"delivery": str(e.get("delivery") or ""), "role": str(e.get("role") or "")}
        | ({"firm_copy": str(e["based_on"]["name"]), "why": str(e["based_on"]["why"])} if e.get("based_on") else {})
        | ({"gone": True} if e.get("gone") else {})
        for e in delivered.get("files", {}).values()
    }
    # The court forms the deliveries filed, never laid out: named with their role, so a revision about them stops.
    out |= {
        name: {"delivery": str(e.get("delivery") or ""), "role": "form"}
        for name, e in (delivered.get("forms") or {}).items()
    }
    return out


def roles_of(revise: dict[str, Any]) -> dict[str, str]:
    """Each delivered file id's role as the delivery recorded it, every file of the block (notes included):

    - a set's ``units`` are drafts: the broker takes only a delivery's drafts as units
      (workspace_broker/drafting_revise_units.py ``collect``);
    - ``files`` carry the role their delivery recorded (draft, attorney_notes, exhibit, exhibit_index, form);
    - ``notes`` is the attorney notes a set delivery filed.

    A file whose role the block does not say is left out, never given one: what keeps it records it as unknown
    (a formatting revision formats a draft only: format_pass.py; review of #4626, a notes file read as a draft)."""
    out = {str(r["file_id"]): "draft" for r in revise.get("units") or [] if r.get("file_id")}
    out.update(
        {str(r["file_id"]): str(r["role"]) for r in revise.get("files") or [] if r.get("file_id") and r.get("role")}
    )
    notes = revise.get("notes")
    if isinstance(notes, dict) and notes.get("file_id"):
        out[str(notes["file_id"])] = "attorney_notes"
    return out
