"""A demand whose variant has no example in the firm's library: the firm asked once, never a silent hold.

The demand kind asks ``example_needed`` before any paid run when the variant's library slot
(``demand_letter.pre_suit`` or ``demand_letter.litigation``) holds neither an accepted base nor a finished
example (packs/law_ca/demand/job.py ``_library``, the document job's own rule ``documents.asks_for_library``).
A lane's sitting holds every question for SMD (sitting.py ``after``); for this question the demand takes the
document job's documented path instead (seat_job.py ``ask_firm``, ``picked_up``):

1. asked in the requester's own thread, once, in the kind's own words as the runner composes its
   ``need_something`` message (workrunner/core/responses.py), sent as an SMD note through the seat's dry run
   and digest (seat_calls ``ask``). Asked, the sitting ends ``asked_firm:example_needed``; a failure to ask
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
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from workrunner.core import responses, store
from workrunner.core.registry import Registry
from workrunner.ports.worker import Worker
from workrunner_adapters import seat_job
from workrunner_adapters.demand_sitting import ENVELOPE, KIND, PIECES, SLOT
from workrunner_adapters.lane_sitting import run_lane_job
from workrunner_adapters.seat_calls import SeatCall

QUESTION = "example_needed"
ASKED = "asked.json"


def state_dir(home: Path) -> Path:
    """The demand's one runner job's state (lane_sitting.py: one unit, named for the lane)."""
    return home / "state" / PIECES.lane


def open_wait(home: Path, job_id: str) -> tuple[int, int, str, float] | None:
    """(runner job, wait, question code, deadline) of the demand's open question to its client, or None."""
    db = state_dir(home) / "state.db"
    if not db.exists():
        return None
    st = store.Store(db)
    try:
        row = st.conn.execute(
            "SELECT j.id, w.id, w.code, w.deadline FROM waits w JOIN jobs j ON j.id = w.job_id WHERE j.submit_key = ? "
            "AND w.state = 'open' AND w.wait_kind = 'client_answer' ORDER BY w.id DESC LIMIT 1",
            (f"{job_id}:{PIECES.lane}",),
        ).fetchone()
    finally:
        st.conn.close()
    return None if row is None else (int(row[0]), int(row[1]), str(row[2]), float(row[3]))


def _asked(home: Path) -> dict[str, Any]:
    return json.loads((home / ASKED).read_text()) if (home / ASKED).is_file() else {}


def ask_firm(seat: SeatCall, home: Path, job_id: str) -> str:
    """The open question asked in the requester's thread, once: ``asked_firm:<code>``, else ``needs_firm:<code>``."""
    waiting = open_wait(home, job_id)
    if waiting is None:
        return f"needs_firm:{QUESTION}"
    _, wait_id, code, _ = waiting
    asked = _asked(home)
    if f"{code}:{wait_id}" in asked:
        return f"asked_firm:{code}"
    env = json.loads((home / ENVELOPE).read_text(encoding="utf-8"))
    kind = Registry([seat_job.PACK_KINDS]).get(KIND)
    ref = str(env.get("request_ref") or "")
    if kind is None or code not in kind.decl.questions or not ref:
        return f"needs_firm:{code}"  # not the kind's own question, or no thread to ask it in
    decl = kind.decl
    ask = {
        "job": job_id,
        "request_ref": ref,
        "text": responses.NEED_PREFIX + responses.question_text(decl, code),
        "approved_by": f"work runner, fixed question {code} of {decl.kind} v{decl.version}",
    }
    dry = seat("ask", {**ask, "confirm": None})
    if not dry.get("ok") or not dry.get("digest"):
        return f"needs_firm:{code}"
    live = seat("ask", {**ask, "confirm": dry["digest"]})
    if not live.get("ok"):
        live = seat("ask", {**ask, "confirm": dry["digest"]})  # a lost answer: the note ledger says "already"
    if not live.get("ok"):
        return f"needs_firm:{code}"
    asked[f"{code}:{wait_id}"] = {"at": time.time(), "asked": live.get("asked")}
    (home / ASKED).write_text(json.dumps(asked, indent=1))
    return f"asked_firm:{code}"


def example_arrived(seat: SeatCall, home: Path) -> bool:
    """The variant's slot read again, alone: True, with the inputs refreshed, once it holds a base or an example
    (the document job's rule: only a slot with neither asks)."""
    laid = json.loads((home / "inputs" / "layout" / "laid_out.json").read_text(encoding="utf-8"))
    fresh = home / "recheck"
    shutil.rmtree(fresh, ignore_errors=True)
    (fresh / "base").mkdir(parents=True)
    (fresh / "examples").mkdir()
    args = {"kind": SLOT.format(variant=laid.get("variant")), "base_dir": str(fresh / "base")}
    got = seat("library", {**args, "examples_dir": str(fresh / "examples")})
    if not got.get("ok") or not (int(got.get("base") or 0) or int(got.get("examples") or 0)):
        shutil.rmtree(fresh, ignore_errors=True)
        return False
    for name in ("base", "examples"):
        shutil.rmtree(home / "inputs" / name, ignore_errors=True)
        shutil.move(str(fresh / name), str(home / "inputs" / name))
    shutil.rmtree(fresh, ignore_errors=True)
    return True


def picked_up(seat: SeatCall, home: Path, job_id: str) -> str | None:
    """A demand already asked: ``asked_firm:<code>`` while it still waits on the firm, or None to run it."""
    waiting = open_wait(home, job_id)
    if waiting is None:
        return None
    runner_job, wait_id, code, deadline = waiting
    if f"{code}:{wait_id}" not in _asked(home) or time.time() >= deadline:
        return None  # not asked yet; or past its deadline, which only the runner's own tick ends
    if code != QUESTION or not example_arrived(seat, home):
        return f"asked_firm:{code}"
    seat_job.answer_wait(home, job_id, runner_job, wait_id, state_dir=state_dir(home))
    return None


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

__all__ = ["ASKED", "LANE", "QUESTION", "ask_firm", "drive", "example_arrived", "open_wait", "picked_up", "state_dir"]
