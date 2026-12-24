"""What the seat shows the firm's workspace for one negotiation watch run, and reads again before it writes:
the matters, their tabs and known other side, and each document to read with its text (``doc_text``).
Read only. Two ways to choose the documents:

* A RUN (``job_view``): the slot's new files by each matter's cursor (``scan``): the offer-named ones,
  oldest saved first, at most ``scan.MAX_DOCS``.
* GIVEN DOCUMENTS (``given_view``), for a hold-and-check run only, with no job: exactly the files named
  (``--files``), or every file the lane's state holds for SMD or is still retrying (``--held``:
  ``held.json`` and each ``held:<file>`` counter), each with its matter, oldest first, no cap. Nothing
  about the slot's cursor is read or moved.
* THE HELD INDEX (``held_index``, ``--held --ids-only``): the same held set from the lane's state alone,
  each file's id, its matter and its counters, with nothing fetched from Smokeball. A hold-and-check pages
  the held set from it, ``--files`` a slot at a time: every held document fetched and read in one call ran
  past the seat call's timeout on a held set of unknown size (2026-12-13).

``seen`` is a digest of what the workspace's reads rest on (the documents, their bytes' hashes, the tabs
of their matters): the seat writer works the run out again and writes nothing when it differs.
"""

from __future__ import annotations

import datetime as dt
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .. import arrivals, hand_delivery
from ..workspace_plan import PlanRefused
from ..workspace_write import Transient
from . import decide, doc_text, plan_budget, scan as scan_mod, seat_view, state as state_mod, told as told_mod
from .job import NegotiationJobError, _seed


def _log(msg: str) -> None:
    print(msg, file=sys.stderr)


@dataclass
class View:
    """One run's documents and what they are read against."""

    #: Every matter looked at, by id.
    matters: dict[str, scan_mod.Matter]
    tabs: dict[str, list[dict[str, Any]]]
    #: The documents to read, oldest saved first: (matter id, file id).
    planned: list[tuple[str, str]]
    #: Each planned document as the seat reads it (``doc_text.read``), or ``{"unreadable": code, ...}``.
    docs: dict[str, dict[str, Any]] = field(default_factory=dict)
    other: dict[str, decide.Other] = field(default_factory=dict)
    left: int = 0
    skipped: list[tuple[str, str]] = field(default_factory=list)
    #: Given file ids no matter looked at holds (``given_view``).
    not_found: list[str] = field(default_factory=list)

    @property
    def seen(self) -> str:
        mids = sorted({mid for mid, _ in self.planned})
        return hand_delivery.digest(
            {
                "planned": [fid for _, fid in self.planned],
                "sha": {fid: d.get("sha256") or d.get("unreadable") for fid, d in sorted(self.docs.items())},
                "tabs": {mid: scan_mod.tabs_digest(self.tabs.get(mid) or []) for mid in mids},
            }
        )


def statuses_of(env: dict[str, Any]) -> tuple[str, ...]:
    got = env.get("matter_statuses") or ["Open"]
    return tuple(str(s).strip() for s in got if str(s).strip())


def reader(
    seat: Any,
    env: dict[str, Any],
    ck: plan_budget.Checkpoint | None = None,
    pace: plan_budget.Pace | None = None,
) -> tuple[dict[str, list[dict[str, Any]]], Callable[[str], list[dict[str, Any]]]]:
    """The tabs read so far, and the reader that fills them (each matter's tabs read once; with ``ck``, read
    back from the job's kept reads first, and kept)."""
    layout = seat_view.bind_layout(seat, str(env.get("negotiation_design") or "") or None)
    tabs: dict[str, list[dict[str, Any]]] = {}
    ck = ck or plan_budget.Checkpoint(None)
    pace = pace or plan_budget.Pace(None, emit=lambda _line: None)

    def read_tabs(mid: str) -> list[dict[str, Any]]:
        if mid not in tabs:
            tabs[mid] = ck.memo("tabs", mid, lambda: pace.step("tabs", lambda: seat_view.tabs(layout, seat, mid, _log)))
        return tabs[mid]

    return tabs, read_tabs


def read_doc(seat: Any, m: scan_mod.Matter, fid: str, scratch: Path) -> dict[str, Any]:
    f = next(x for x in m.files if str(x.get("id")) == fid)
    try:
        return doc_text.read(seat, m.id, f, scratch, doc_text.store_root())
    except doc_text.Unreadable as exc:
        return {**scan_mod.doc_of(f), "matter_id": m.id, "unreadable": str(exc) or "unreadable"}


def _other_out(o: decide.Other) -> dict[str, Any]:
    return {"names": list(o.names), "domains": sorted(o.domains)}


def _fill(
    v: View,
    seat: Any,
    scratch: Path,
    firm: decide.Firm,
    ck: plan_budget.Checkpoint | None = None,
    pace: plan_budget.Pace | None = None,
) -> View:
    """Each planned document read and each planned matter's other side, read back from ``ck`` first and kept
    there (a document read as unreadable is kept as such: the same file gives the same answer)."""
    ck = ck or plan_budget.Checkpoint(None)
    pace = pace or plan_budget.Pace(None, emit=lambda _line: None)
    for k, (mid, fid) in enumerate(v.planned, 1):
        v.docs[fid] = ck.memo(
            "docs",
            fid,
            lambda mid=mid, fid=fid: pace.step("docs", lambda: read_doc(seat, v.matters[mid], fid, scratch)),
        )
        pace.line("docs", k=k, of=len(v.planned))
    for mid in sorted({mid for mid, _ in v.planned}):
        got = ck.memo(
            "other",
            mid,
            lambda mid=mid: _other_out(pace.step("other", lambda: seat_view.other_side(seat, mid, firm, _log))),
        )
        v.other[mid] = decide.Other(names=tuple(got.get("names") or ()), domains=frozenset(got.get("domains") or ()))
    return v


def job_view(
    lane: Any,
    env: dict[str, Any],
    seat: Any,
    scratch: Path,
    firm: decide.Firm,
    ck: plan_budget.Checkpoint | None = None,
    pace: plan_budget.Pace | None = None,
) -> View:
    """A run: the slot's new files by each matter's cursor. ``ck``: the job's kept reads (``plan_budget``).
    Written (the plan read), every read is kept and read back. Read only (the seat writer, ``write`` False),
    the open matters, the listings and the tabs of matters it does not plan are read back, and what its
    "same run" check rests on is read FRESH: each planned document and its matter's tabs and other side."""
    try:
        cutoff = _seed(env.get("seed_saved_before"))
    except NegotiationJobError as exc:  # the slot's seed date cannot be read: a fixed code, never a guess
        raise PlanRefused("seed_unusable", str(exc)) from None
    tabs, read_tabs = reader(seat, env, ck, pace)
    state = state_mod.state_dir(getattr(lane, "state_dir", None))
    try:
        got = scan_mod.scan(seat, state, statuses_of(env), cutoff, read_tabs, _log, ck, pace)
    except Exception as exc:
        if plan_budget.spent(exc):
            raise
        raise Transient(f"the firm's open matters could not be listed now ({type(exc).__name__})") from exc
    v = View({m.id: m for m in got.matters}, tabs, got.planned, left=got.left, skipped=got.skipped)
    if ck is not None and ck.root is not None and not ck.write:
        refresh_tabs(v, seat, env, {mid for mid, _ in v.planned})
        return unchanged(_fill(v, seat, scratch, firm), state)
    return unchanged(_fill(v, seat, scratch, firm, ck, pace), state)


def unchanged(v: View, state: Path) -> View:
    """A planned document whose bytes the matter's record says were already decided to the end
    (``told`` ``read``) is not planned: no model reads it again, and the cursor moves past it
    (``scan.Matter.unchanged``). A re-saved file whose bytes did not change, or a second copy of the same
    bytes, costs nothing and can email nothing (2026-12-23)."""
    keep = []
    for mid, fid in v.planned:
        try:
            done = told_mod.announced(state, mid)["read"]
        except told_mod.Unreadable:
            v.docs.pop(fid, None)  # the matter waits for SMD (``enter_outcomes._waits``): no model reads it now
            continue
        sha = v.docs.get(fid, {}).get("sha256")
        if sha and sha in done:
            v.matters[mid].unchanged.add(fid)
            v.docs.pop(fid, None)
            continue
        keep.append((mid, fid))
    v.planned = keep
    return v


def refresh_tabs(v: View, seat: Any, env: dict[str, Any], mids: set[str]) -> None:
    """The tabs of ``mids`` read fresh into ``v`` (the seat writer, over a view read back from a checkpoint)."""
    _, fresh = reader(seat, env)
    for mid in sorted(mids):
        v.tabs[mid] = fresh(mid)


def held_ids(state: Path) -> tuple[list[str], dict[str, dict[str, Any]]]:
    """The files the lane's state keeps for SMD (``held.json``) or is still retrying (``held:<file>``),
    and the matters ``held.json`` names for them."""
    held = state_mod.load(state / "held.json", [])
    attempts = state_mod.load(state / state_mod.ATTEMPTS, {})
    rows = (
        {str(h.get("file_id")): h for h in held if isinstance(h, dict) and h.get("file_id")}
        if isinstance(held, list)
        else {}
    )
    ids = list(rows)
    for k in attempts if isinstance(attempts, dict) else {}:
        if str(k).startswith(state_mod.HELD_KEY) and k[len(state_mod.HELD_KEY) :] not in ids:
            ids.append(k[len(state_mod.HELD_KEY) :])
    return ids, rows


def held_index(state: Path) -> list[dict[str, Any]]:
    """The held set (``held_ids``) from the lane's state alone, nothing fetched: each file's id, its matter
    (``held.json``'s, else the matter ``retrying.json`` keeps it under, else "" when the state names none)
    and its counters, in the state's order."""
    ids, rows = held_ids(state)
    attempts = state_mod.load(state / state_mod.ATTEMPTS, {})
    attempts = attempts if isinstance(attempts, dict) else {}
    kept_on = {
        str(fid): str(mid)
        for mid, kept in scan_mod.retrying(state).items()
        if isinstance(kept, dict)
        for fid in (kept.get("files") or {})
    }
    out = []
    for fid in ids:
        h = rows.get(fid) or {}
        out.append(
            {
                "file_id": fid,
                "matter_id": str(h.get("matter_id") or kept_on.get(fid) or ""),
                "held": fid in rows,
                "attempts": int(attempts.get(fid) or 0),
                "held_attempts": int(attempts.get(f"{state_mod.HELD_KEY}{fid}") or 0),
            }
        )
    return out


def given_view(
    lane: Any, env: dict[str, Any], seat: Any, scratch: Path, firm: decide.Firm, ids: list[str] | None
) -> View:
    """Exactly the files named (``ids``), or with None every file the lane's state holds or retries; each
    found on its matter, oldest saved first, no cap."""
    state = state_mod.state_dir(getattr(lane, "state_dir", None))
    held_rows: dict[str, dict[str, Any]] = {}
    if ids is None:
        ids, held_rows = held_ids(state)
    try:
        rows = {str(m["id"]): m for m in arrivals.open_matters(seat, statuses_of(env))}
    except Exception as exc:
        raise Transient(f"the firm's open matters could not be listed now ({type(exc).__name__})") from exc
    for h in held_rows.values():
        mid = str(h.get("matter_id") or "")
        rows.setdefault(mid, {"id": mid, "number": str(h.get("matter_number") or ""), "title": ""})
    for mid, kept in scan_mod.retrying(state).items():
        rows.setdefault(
            mid, {"id": mid, "number": str(kept.get("number") or ""), "title": str(kept.get("title") or "")}
        )
    tabs, read_tabs = reader(seat, env)
    want, found, matters, skipped = set(ids), [], {}, []
    for mid, row in rows.items():
        if not want - {str(f["id"]) for _, f in found}:
            break
        try:
            files = arrivals.list_files(seat, mid)
            hits = [f for f in files if str(f.get("id")) in want and not f.get("deleted")]
            if hits:
                read_tabs(mid)
        except Exception as exc:  # noqa: BLE001 - a matter that cannot be read waits; its files are reported not found
            skipped.append((mid, type(exc).__name__))
            continue
        if hits:
            matters[mid] = scan_mod.Matter(row, files, arrivals.cursor(scan_mod.LANE, mid, data=state))
            found += [(mid, f) for f in hits]
    found.sort(key=lambda x: scan_mod.saved_key(x[1]))
    planned = [(mid, str(f["id"])) for mid, f in found]
    missing = sorted(want - {fid for _, fid in planned})
    v = View(matters, tabs, planned, skipped=skipped, not_found=missing)
    return _fill(v, seat, scratch, firm)


def env_of_seat(lane: Any) -> dict[str, Any]:
    """What a run's envelope would carry, from the broker's root view (``negotiation_job_status``
    ``settings``), for a hold-and-check run that has no job."""
    return {**lane.broker.settings(), "seed_saved_before": ""}


def doc_out(d: dict[str, Any], m: scan_mod.Matter | None, attempts: dict[str, Any]) -> dict[str, Any]:
    fid = d["file_id"]
    return {
        **d,
        "quiet": bool(m is not None and fid in m.quiet),
        "attempts": int(attempts.get(fid) or 0),
        "held_attempts": int(attempts.get(f"{state_mod.HELD_KEY}{fid}") or 0),
    }


def to_json(v: View, lane: Any, firm: decide.Firm) -> dict[str, Any]:
    """The plan the workspace works from."""
    attempts = state_mod.load(state_mod.state_dir(getattr(lane, "state_dir", None)) / state_mod.ATTEMPTS, {})
    attempts = attempts if isinstance(attempts, dict) else {}
    mids = [mid for mid, m in v.matters.items() if any(p == mid for p, _ in v.planned) or m.unnamed]
    return {
        "seen": v.seen,
        "planned": [fid for _, fid in v.planned],
        "max_docs": scan_mod.MAX_DOCS,
        "left": v.left,
        "documents": [doc_out(v.docs[fid], v.matters.get(mid), attempts) for mid, fid in v.planned],
        "matters": [
            {
                "matter_id": mid,
                "number": str(v.matters[mid].row.get("number") or ""),
                "title": str(v.matters[mid].row.get("title") or ""),
                "seed": v.matters[mid].seed,
                "tabs": v.tabs.get(mid) or [],
                "may_add": [scan_mod.doc_of(f) for f in v.matters[mid].unnamed],
                "other_side": {"names": list(v.other[mid].names), "domains": sorted(v.other[mid].domains)}
                if mid in v.other
                else None,
            }
            for mid in mids
        ],
        "firm": {"domains": sorted(firm.domains), "names": list(firm.names)},
        "not_found": v.not_found,
        "skipped": len(v.skipped),
    }


def today() -> str:
    return dt.date.today().isoformat()


__all__ = [
    "View",
    "doc_out",
    "env_of_seat",
    "given_view",
    "held_ids",
    "held_index",
    "job_view",
    "read_doc",
    "refresh_tabs",
    "statuses_of",
    "to_json",
    "today",
    "unchanged",
]
