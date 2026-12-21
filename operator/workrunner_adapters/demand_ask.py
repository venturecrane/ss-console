"""A demand whose variant has no example in the firm's library: the firm asked once, never a silent hold.

The demand kind asks ``example_needed`` before any paid run when the variant's library slot
(``demand_letter.pre_suit`` or ``demand_letter.litigation``) holds neither an accepted base nor a finished
example (packs/law_ca/demand/job.py ``_library``, the document job's own rule ``documents.asks_for_library``).
A lane's sitting holds every question for SMD (sitting.py ``after``); for this question the demand takes the
document job's documented path instead (seat_job.py ``ask_firm``, ``picked_up``):

1. asked in the requester's own thread, once, through the document job's own ``seat_job.ask_firm`` (one
   copy: this module passes it the demand's runner state and job key), in the kind's own words as the
   runner composes its ``need_something`` message (workrunner/core/responses.py), sent as an SMD note
   through the seat's dry run and digest (seat_calls ``ask``). Asked, the sitting ends ``asked_firm:example_needed``; a failure to ask
   sends nothing more and ends ``needs_firm:example_needed``, held and mailed for SMD to ask;
2. a later sitting of the same demand reads the variant's slot again, before anything else and before any
   paid run: still empty, it ends ``asked_firm:example_needed`` again and sends nothing; filled, it lays the
   base and examples in and answers the open question through the runner's own signal
   (workrunner/core/signals.py ``answer``), and the job goes on from the library step.

Any other question the kind asks stays held for SMD, as on every lane.
"""

from __future__ import annotations

import dataclasses
import json
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

from workrunner.ports.worker import Worker
from workrunner_adapters import handed, seat_job
from workrunner_adapters.demand_sitting import ENVELOPE, KIND, PIECES, SLOT
from workrunner_adapters.lane_sitting import run_lane_job
from workrunner_adapters.seat_calls import SeatCall

QUESTION = "example_needed"


def state_dir(home: Path) -> Path:
    """The demand's one runner job's state (lane_sitting.py: one unit, named for the lane)."""
    return home / "state" / PIECES.lane


def _key(job_id: str) -> str:
    """The demand's one runner job's submit key (lane_sitting.py)."""
    return f"{job_id}:{PIECES.lane}"


def open_wait(home: Path, job_id: str) -> tuple[int, int, str, float] | None:
    """(runner job, wait, question code, deadline) of the demand's open question to its client, or None."""
    return seat_job.open_wait(home, job_id, state_dir=state_dir(home), submit_key=_key(job_id))


def ask_firm(seat: SeatCall, home: Path, job_id: str) -> str:
    """The open question asked in the requester's thread, once, through the document job's own path
    (seat_job.py ``ask_firm``): ``asked_firm:<code>``, else ``needs_firm:<code>``."""
    env = json.loads((home / ENVELOPE).read_text(encoding="utf-8"))
    job = {"job_id": job_id, "message_ref": str(env.get("request_ref") or "")}
    end = seat_job.ask_firm(seat, home, job, KIND, state_dir=state_dir(home), submit_key=_key(job_id))
    return f"needs_firm:{QUESTION}" if end == "needs_firm:none" else end


def example_arrived(seat: SeatCall, home: Path) -> bool:
    """The variant's slot read again, alone: True, with the inputs refreshed, once it holds a base or an example
    (the document job's rule: only a slot with neither asks). The voice is laid again beside the new examples, for
    the matter's attorney (handed.py): the old examples folder, voice and all, is replaced."""
    laid = json.loads((home / "inputs" / "layout" / "laid_out.json").read_text(encoding="utf-8"))
    env = json.loads((home / ENVELOPE).read_text(encoding="utf-8")) if (home / ENVELOPE).exists() else {}
    fresh = home / "recheck"
    shutil.rmtree(fresh, ignore_errors=True)
    (fresh / "base").mkdir(parents=True)
    (fresh / "examples").mkdir()
    matter = str((env.get("matter") or {}).get("id") or "")
    laid_out = handed.lay(
        seat, SLOT.format(variant=laid.get("variant")), fresh / "base", fresh / "examples",
        lambda: handed.of_matter(seat, matter, str(env.get("request_text") or "")),  # read once one has come
        arrived=lambda got: bool(int(got.get("base") or 0) or int(got.get("examples") or 0)),
    )  # fmt: skip
    if not laid_out["ok"]:
        shutil.rmtree(fresh, ignore_errors=True)
        return False
    for name in ("base", "examples"):
        shutil.rmtree(home / "inputs" / name, ignore_errors=True)
        shutil.move(str(fresh / name), str(home / "inputs" / name))
    shutil.rmtree(fresh, ignore_errors=True)
    return True


def picked_up(seat: SeatCall, home: Path, job_id: str) -> str | None:
    """A demand already asked: ``asked_firm:<code>`` while it still waits on the firm, or None to run it
    (seat_job.py ``picked_up``, with the variant's slot as the library read again)."""
    env = json.loads((home / ENVELOPE).read_text(encoding="utf-8")) if (home / ENVELOPE).exists() else {}
    job = {"job_id": job_id, "message_ref": str(env.get("request_ref") or "")}
    return seat_job.picked_up(
        seat,
        home,
        job,
        state_dir=state_dir(home),
        submit_key=_key(job_id),
        arrived=lambda: example_arrived(seat, home),
        kind=KIND,
    )


def drive(
    job_id: str,
    *,
    home: Path,
    seat: SeatCall,
    make_worker: Callable[[], Worker],
    cap_usd: float,
    envelope: dict[str, Any] | None = None,
) -> str:
    """One sitting of one demand: the shared driver, with the no-example question asked of the firm."""
    waiting = picked_up(seat, home, job_id)
    if waiting is not None:
        return waiting  # still waiting on the firm: its library was read again, and nothing else
    end = run_lane_job(
        PIECES, job_id, home=home, seat=seat, make_worker=make_worker, cap_usd=cap_usd, envelope=envelope
    )
    if end == f"needs_smd:{QUESTION}":
        return ask_firm(seat, home, job_id)
    return end


#: The demand's row of sitting_lanes.LANE_JOBS: its pieces, driven through the question path above.
LANE = dataclasses.replace(PIECES, driver=drive)

__all__ = ["LANE", "QUESTION", "ask_firm", "drive", "example_arrived", "open_wait", "picked_up", "state_dir"]
