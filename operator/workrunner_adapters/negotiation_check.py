"""A HOLD-AND-CHECK of the negotiation watch over the seat's held documents, at no cost, writing nothing.

    python -m workrunner_adapters.seat_job --dry --negotiation --held [<job_id>] --seat-app hermes-<slug>
        --repo <checkout> --out <dir> [--worker stub|subscription|walled]
    python -m workrunner_adapters.seat_job --dry --negotiation --files <id,id,...> --seat-app hermes-<slug>
        --repo <checkout> --out <dir> [--worker stub|subscription|walled]

The bar before the kind is switched on (docs/plans/job-runner/remaining-kinds.md, "Negotiation"): the held
documents, three times, against the two-reader answer key kept in the firm's workspace. Each run here is the
real slot's own code (the lane's row in sitting_lanes.py, the real kind, the real runner) behind dry_sitting
``DrySeat``, and the seat's own writer deciding in its dry run (``enter_by_workspace --dry-run``, which
writes nothing): every other write is logged as the command it would have sent, never sent.

PAGED, NEVER READ WHOLE. The held set is first read as ids alone (``plan_by_workspace --held --ids-only``:
each held file's id, its matter and its counters from the lane's state, nothing fetched from Smokeball), and
each slot then plans only its own documents (``--files``). The held set fetched and read in one call (every
held document's bytes and text) ran past the workspace's 900 s seat-call timeout three times on the firm's
seat (2026-12-13), with no way to count the held set from outside: a call's size must be bounded by the
slot, never by how much the seat happens to hold.

A CAPPED REHEARSAL (``--files``) needs no held set and no job home: exactly the documents named, at most
one slot's worth (``SLOT``), planned and run through the real slot as one slot.

SLOTS BY WHOLE MATTERS. The held set is read in slots of at most twenty documents (the seat's own
``max_docs``), as production slots are, each under the kind's own cap. A slot holds whole matters, every held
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


def slots_of(documents: list[dict[str, Any]], most: int = SLOT) -> list[list[str]]:
    """The held documents' ids in slots of whole matters (the module's docstring says why), each matter's
    oldest first, matters in the order of their oldest document; a slot is filled up to ``most`` documents and
    a matter with more is a slot of its own. A held id the lane's state names no matter for (``matter_id``
    "") is put with the others the state names none for."""
    matters: dict[str, list[dict[str, Any]]] = {}
    for doc in sorted(documents, key=lambda d: str(d.get("saved") or "")):  # stable: a tie keeps the given order
        matters.setdefault(str(doc.get("matter_id") or ""), []).append(doc)
    slots: list[list[str]] = []
    for docs in matters.values():
        ids = [str(d["file_id"]) for d in docs]
        if slots and len(slots[-1]) + len(ids) <= most:
            slots[-1].extend(ids)
        else:
            slots.append(ids)
    return slots


def held_slots(dry: Any, job_id: str | None = None) -> list[list[str]]:
    """The held set's slots from its ids alone (``--held --ids-only``: nothing fetched), by whole matters as
    ``slots_of`` makes them, each at most the seat's own ``max_docs`` (a larger matter excepted). The order
    within a slot is the seat's, oldest first, when the slot plans its files."""
    held = dry.inner("negotiation_plan", {"job": job_id or SYNTHETIC, "held": True})
    if not held.get("ok") or not isinstance(held.get("held"), list):
        raise SystemExit(
            f"the seat's held set could not be read as ids ({held.get('error') or 'no held list'}): "
            "the seat's release must carry plan_by_workspace --held --ids-only"
        )
    most = held.get("max_docs")
    rows = [r for r in held["held"] if isinstance(r, dict) and r.get("file_id")]
    return slots_of(rows, int(most) if isinstance(most, int) and most > 0 else SLOT)


def given_slots(files: list[str]) -> list[list[str]]:
    """A capped rehearsal's one slot: exactly the documents named, each once, at most ``SLOT``."""
    ids = list(dict.fromkeys(str(f).strip() for f in files if str(f).strip()))
    if not ids:
        raise SystemExit("--files names no document")
    if len(ids) > SLOT:
        raise SystemExit(f"--files names {len(ids)} documents: a rehearsal slot reads at most {SLOT}")
    return [ids]


def hold_and_check(
    dry: Any,
    out: Path,
    make_worker: Callable[[], Worker],
    cap_usd: float,
    job_id: str | None = None,
    files: list[str] | None = None,
) -> dict[str, Any]:
    """The held set (or, with ``files``, exactly those documents) through the real slot behind ``dry`` (a
    DrySeat), a slot at a time, each slot planning only its own documents; ``outcomes.json`` and
    ``slots.json`` written, and the slots returned."""
    paged = given_slots(files) if files is not None else held_slots(dry, job_id)
    lane = next(row for row in sitting_lanes.LANE_JOBS if row.lane == "negotiation")
    slots, outcomes = [], []
    for n, ids in enumerate(paged, start=1):
        job = job_id or f"{SYNTHETIC}-{n}"
        dry.negotiation_files, dry.negotiation_outcomes = ids, None
        env = {"kind": "negotiation", "job_id": job}
        home = out / "home" / f"slot-{n}"
        ending = lane.run(job, home=home, seat=dry, make_worker=make_worker, cap_usd=cap_usd, envelope=env)
        outcomes.extend(dry.negotiation_outcomes or [])
        slots.append({"slot": n, "job": job, "files": ids, "ending": ending})
    (out / "outcomes.json").write_text(json.dumps(outcomes, indent=1), encoding="utf-8")
    (out / "slots.json").write_text(json.dumps(slots, indent=1), encoding="utf-8")
    return {"slots": slots, "outcomes": len(outcomes), "documents": sum(len(s["files"]) for s in slots)}


__all__ = ["SLOT", "SYNTHETIC", "given_slots", "held_slots", "hold_and_check", "slots_of"]
