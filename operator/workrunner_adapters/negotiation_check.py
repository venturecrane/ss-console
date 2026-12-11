"""A HOLD-AND-CHECK of the negotiation watch over the seat's held documents, at no cost, writing nothing.

    python -m workrunner_adapters.seat_job --dry --negotiation --held [<job_id>] --seat-app hermes-<slug>
        --repo <checkout> --out <dir> [--worker subscription|walled]

The bar before the kind is switched on (docs/plans/job-runner/remaining-kinds.md, "Negotiation"): the held
documents, three times, against the two-reader answer key kept in the firm's workspace. Each run here is the
real slot's own code (the lane's row in sitting_lanes.py, the real kind, the real runner) behind dry_sitting
``DrySeat``, and the seat's own writer deciding in its dry run (``enter_by_workspace --dry-run``, which
writes nothing): every other write is logged as the command it would have sent, never sent.

SLOTS BY WHOLE MATTERS. The held set (``plan_by_workspace --held``) is read in slots of at most twenty
documents, as production slots are, each under the kind's own cap. A slot holds whole matters, every held
document of a matter in the same slot, oldest first, slots filled up to twenty; a matter with more than
twenty held documents is a slot of its own (if the cap stops it, its ending says so; it is never split).
WHY: a dry run enters nothing, so a later slot reads the tab without the rows an earlier slot would have
entered, and two files of one event split across two slots would each enter a row: a fault the proof would
score that production does not have. Within one slot the seat's code makes the two files one row.

What is written to ``<out>``:

- ``outcomes.json``: every slot's dry-run outcome list as the seat printed it, concatenated in slot order;
- ``slots.json``: each slot's file ids and the ending it reached, so a stopped slot is visible;
- ``negotiation/<job>.json``: the staged record each slot sent to the writer's dry run.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from workrunner.ports.worker import Worker
from workrunner_adapters import sitting_lanes

#: Documents per slot: as many as the seat plans for one (plan_by_workspace).
SLOT = 20
SYNTHETIC = "dry-sitting-negotiation"


def slots_of(documents: list[dict[str, Any]]) -> list[list[str]]:
    """The held documents' ids in slots of whole matters (the module's docstring says why), each matter's
    oldest first, matters in the order of their oldest document; a slot is filled up to SLOT documents and a
    matter with more is a slot of its own."""
    matters: dict[str, list[dict[str, Any]]] = {}
    for doc in sorted(documents, key=lambda d: (str(d.get("saved") or ""), str(d["file_id"]))):
        matters.setdefault(str(doc.get("matter_id") or ""), []).append(doc)
    slots: list[list[str]] = []
    for docs in matters.values():
        ids = [str(d["file_id"]) for d in docs]
        if slots and len(slots[-1]) + len(ids) <= SLOT:
            slots[-1].extend(ids)
        else:
            slots.append(ids)
    return slots


def hold_and_check(
    dry: Any, out: Path, make_worker: Callable[[], Worker], cap_usd: float, job_id: str | None = None
) -> dict[str, Any]:
    """The held set through the real slot behind ``dry`` (a DrySeat), a slot at a time; ``outcomes.json`` and
    ``slots.json`` written, and the slots returned."""
    held = dry.inner("negotiation_plan", {"job": job_id or SYNTHETIC, "held": True})
    if not held.get("ok"):
        raise SystemExit(f"the seat's held set could not be read: {held.get('error')}")
    lane = next(row for row in sitting_lanes.LANE_JOBS if row.lane == "negotiation")
    slots, outcomes = [], []
    for n, files in enumerate(slots_of(list(held.get("documents") or [])), start=1):
        job = job_id or f"{SYNTHETIC}-{n}"
        dry.negotiation_files, dry.negotiation_outcomes = files, None
        env = {"kind": "negotiation", "job_id": job}
        home = out / "home" / f"slot-{n}"
        ending = lane.run(job, home=home, seat=dry, make_worker=make_worker, cap_usd=cap_usd, envelope=env)
        outcomes.extend(dry.negotiation_outcomes or [])
        slots.append({"slot": n, "job": job, "files": files, "ending": ending})
    (out / "outcomes.json").write_text(json.dumps(outcomes, indent=1), encoding="utf-8")
    (out / "slots.json").write_text(json.dumps(slots, indent=1), encoding="utf-8")
    return {"slots": slots, "outcomes": len(outcomes), "documents": sum(len(s["files"]) for s in slots)}


__all__ = ["SLOT", "SYNTHETIC", "hold_and_check", "slots_of"]
