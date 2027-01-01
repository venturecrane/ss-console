"""`inventory`: which matters this task covers, who is responsible for each,
and every file on each. $0, read-only.

* The open matters come from the firm's matter list (``matter_statuses``,
  leads excluded), paged with Offset until a short page, the way the
  statute-watch pull reads them; a listing that does not parse refuses the task
  rather than passing a partial list for a whole one.
* Scope is the envelope's, by ``people.in_scope`` (the rule the deadlines
  report shares): the staff ids responsible, the staff ids assisting
  (Smokeball's Person Assisting: a paralegal's files), both (a matter must
  match each side named), the people named or the requester (any staff role
  they hold or a Staff tag on the matter, resolved against ``/staff``), or
  every matter.
* A matter is a litigation matter when its Smokeball stage is one of the
  firm's ``litigation_stages`` (``stage.py``; 2026-12-03, replacing the guess
  from court-paper file names). A matter whose stage cannot be read is left off
  this list and named (``stage_unreadable``); every stage read failing holds
  the list (``stage.NoStageRead``). ``court_hits`` is still counted for the
  record. A matter the last list carried that this one does not is named with
  why (``left_scope``).
* Every file on every kept matter is listed in full (pages of 500; a matter
  with more is read past the cap) and written to ``data/files/<id>.json``:
  the change detection and every later stage read that list, never a sample.
* The responsible person is the Smokeball staff roster's name for the matter's
  ``personResponsibleStaffId``: code-read, never model-written.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable

from . import people, stage as stage_mod
from .firm import LitigationFirm
from .progress import Progress

from ..arrivals import ArrivalsError as InventoryError  # noqa: F401 - re-exported: run.py catches inventory.InventoryError
from ..arrivals import getter as _getter
from ..arrivals import open_matters, paged


def staff_rows(seat: Any) -> list[dict[str, Any]]:
    """Every ``/staff`` record as Smokeball returns it (email, names, enabled)."""
    return [p for p in paged(_getter(seat), "/staff") if isinstance(p, dict) and p.get("id")]


def roster_of(rows: list[dict[str, Any]]) -> dict[str, str]:
    """``{staff id: "First Last"}`` from the staff records."""
    return {
        str(p["id"]).lower(): " ".join(str(p.get(k) or "").strip() for k in ("firstName", "lastName")).strip()
        for p in rows
    }


def staff_roster(seat: Any) -> dict[str, str]:
    """``{staff id: "First Last"}``. A roster that cannot be read raises: the
    workbook's responsible column is never left to a guess."""
    return roster_of(staff_rows(seat))


def court_hits(files: list[dict[str, Any]], firm: LitigationFirm) -> int:
    rx = firm.court_rx
    return sum(1 for f in files if not f.get("deleted") and any(p.search(str(f.get("name") or "")) for p in rx))


def by_stage(
    get: Callable[..., Any], listed: list[dict[str, Any]], stages: list[str], log: Callable[[str], None]
) -> tuple[list[dict[str, Any]], list[dict[str, str]], dict[str, str]]:
    """(the matters in one of ``stages``, ``[{number, why}]`` for each whose
    stage could not be read, ``{matter id: stage name}`` for each read). Not one
    read succeeding holds the task (``stage.NoStageRead``): never an empty list."""
    keep, bad = [], []
    named: dict[str, str] = {}
    for m in listed:
        try:
            name = stage_mod.read(get, m["id"])
        except stage_mod.StageUnreadable as exc:
            bad.append({"number": str(m.get("number") or m["id"]), "why": str(exc)[:120]})
            continue
        named[str(m["id"])] = name
        if stage_mod.counts(name, stages):
            keep.append({**m, "stage": name})
    if listed and not named:
        raise stage_mod.NoStageRead(len(listed))
    log(f"{len(keep)} of {len(listed)} matters in a litigation stage; {len(bad)} unreadable")
    return keep, bad, named


def left_scope(
    tracked: set[str],
    kept: list[dict[str, Any]],
    every: list[dict[str, Any]],
    named: dict[str, str],
    number_of: Callable[[str], str],
    whole: bool,
) -> list[dict[str, str]]:
    """``[{number, why}]`` for each matter the last list carried that this one
    does not: its stage moved off the firm's list, or (on a whole-firm list) it
    is no longer open. A matter outside this task's people scope, or whose stage
    could not be read (named under ``stage.UNREADABLE``), is not one."""
    on = {str(m["id"]) for m in kept}
    open_ids = {str(m["id"]): m for m in every}
    out = []
    for mid in sorted(tracked - on):
        if mid in named:
            why = f"its Smokeball stage is now {named[mid]}"
            out.append({"number": str(open_ids[mid].get("number") or mid), "why": why})
        elif whole and mid not in open_ids:
            out.append({"number": number_of(mid), "why": "it is no longer an open matter"})
    return out


def build(
    seat: Any,
    firm: LitigationFirm,
    task: Any,
    data: Path,
    log: Callable[[str], None],
    tracked: set[str] | frozenset[str] = frozenset(),
    number_of: Callable[[str], str] = str,
) -> dict[str, Any]:
    """``tracked``: the matters the last list carried (``manifest.tracked``);
    ``number_of``: a matter id's number as that list stored it."""
    rows = staff_rows(seat)
    roster = roster_of(rows)
    scope = getattr(task, "people", None)
    who = people.resolve(scope, rows, people.firm_roster(firm)) if scope is not None else ()
    ids = people.ids_of(who)
    every = open_matters(seat, list(firm.get("matter_statuses")))
    people.check_roles_listed(task, (bool(m.get("originating_listed")) for m in every), len(every))
    tags = people.staff_tags(task, _getter(seat), [m["id"] for m in every], data / people.TAGS_FILE)
    roles_only = sum(1 for m in every if people.in_scope(m, task, ids))
    every = [{**m, "roles": people.with_staff_tags(m.get("roles"), tags.get(m["id"], ()))} for m in every]
    listed = [m for m in every if people.in_scope(m, task, ids)]
    log(f"{len(listed)} open matters in scope")
    files_dir = data / "files"
    files_dir.mkdir(parents=True, exist_ok=True)
    kept: list[dict[str, Any]] = []
    in_stage, unreadable, named = by_stage(_getter(seat), listed, list(firm.get("litigation_stages")), log)
    prog = Progress(log, "inventory", len(in_stage), "matters in a litigation stage", every=25)
    for m in in_stage:
        files = seat.list_files(m["id"])
        prog.counts["files"] = prog.counts.get("files", 0) + len(files)
        prog.step()
        (files_dir / f"{m['id']}.json").write_text(json.dumps(files, indent=1), encoding="utf-8")
        hits = court_hits(files, firm)
        kept.append({**m, "court_hits": hits, "files": len(files), "responsible": roster.get(m["staff_id"], "")})
        prog.counts["kept"] = len(kept)
    log(f"{len(kept)} litigation matters kept")
    out = {
        "matters": kept,
        "staff": roster,
        "listed": len(listed),
        "people": [p.as_dict() for p in who],
        "stage_unreadable": unreadable,
        "left_scope": left_scope(set(tracked), kept, every, named, number_of, scope is None and listed == every),
    }
    if scope is not None:
        out["people_scope"] = {
            "roles_only": roles_only,
            "with_staff_tags": len(listed),
            "tags_not_found": len(people.tags_not_found(data / people.TAGS_FILE)),
        }
    return out


def files_of(data: Path, matter_id: str) -> list[dict[str, Any]]:
    return json.loads((data / "files" / f"{matter_id}.json").read_text(encoding="utf-8"))
