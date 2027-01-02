"""Carry one task that waits on a client's seat through its kind's driver, and back.

    python -m document_deliverables.coordinator.seat_task <task_id> --seat-app hermes-<slug> --repo <checkout>
        --home <dir> [--cap-usd N]

Run on the client's ops workspace by bin/ops-coordinator-run, under ops-job. A task of a kind of work with its own queue
(a medical chronology, a negotiation slot, the litigation list) is sitting_work_kinds.py's: its driver reads the
envelope, does the work and records the delivery. On any ending but a delivery nothing more is filed or sent,
the seat task is left waiting, and the ending is returned as a code for the claim (bin/ops-coordinator-take end),
which the tick mails to team@ and the hourly check shows.

A DOCUMENT task (a drafting class, a demand) has no kind here: the firm's workspace roles make and answer those
requests (document_deliverables/README.md). One offered all the same, from whichever of the seat's queues holds it, ends
``kind_not_built:<class>`` (a kind's own queue has no class: the pack's name for it, ``demand_letter``), held and
mailed.

``--finish-from`` files a hand-finished document from a dry-run folder that already exists (finish_from.py
``finish_document``: no new one can be made), and document_delivery.py records it. ``--dry`` is dry_sitting.py.

A task already delivered is left alone. Prints one line of codes only.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections.abc import Callable
from pathlib import Path

import document_deliverables
from document_deliverables.coordinator import limit
from document_deliverables.runs.core.registry import Registry
from document_deliverables.runs.ports.worker import Worker
from document_deliverables.support.row_home import KIND_OF
from document_deliverables.seat.calls.seat_calls import SeatCall
from document_deliverables.seat.calls.seat_errors import set_call_deadline, unreached_delivery
from document_deliverables.seat.calls.seat_home import second_rounds
from document_deliverables.support.sitting_end import read_ending
from document_deliverables.seat.calls.seat_take import paused_s

#: The paid route (the real task a firm's request starts):
#: it runs a model on the key it is given and does not call paid_guard.refuse_on_client_key
#: (paid_guard.py, tests/test_paid_guard.py).
PAID_ROUTE = True

PACK_KINDS = Path(document_deliverables.__file__).resolve().parent.parent / "packs" / "law_ca" / "kinds"
#: Not a drafting class: the chronology kind's own task (seat_chron_task.py), checked against the pack like the rest.
CHRONOLOGY = "medical_chronology"
#: The pack's kind for a demand, as its rows and its library slots are named (row_home.py). No kind of it runs here.
DEMAND = "demand_letter"
#: Nor the negotiation watch's weekday slot (negotiation_sitting.py), its kind the pack's of the same name.
NEGOTIATION = "negotiation_offers"
#: Nor the litigation kind's (litigation_sitting.py), which runs the task runner's own litigation task unchanged
#: and so has no kind in the pack: built when its driver is.
LITIGATION = "litigation_status"
#: The claim's wall clock (bin/ops-coordinator-take ``WR_WALL``, the same setting), at which
#: bin/ops-coordinator-run stops this process; the runner stops taking steps this long before it, so the
#: filings it has made are delivered inside the wall.
WALL_S = int(os.environ.get("OPS_WORKRUNNER_WALL_SECONDS") or 25200)
DELIVER_MARGIN_S = 1800
#: When this process started: the runner's deadline counts from here, not from the end of the pulls.
STARTED = time.monotonic()


def unbuilt(enabled: list[str]) -> list[str]:
    """The switched-on task kinds (``<class>`` or ``revise_<class>``) with no kind in the pack to run them: read by the
    test over workspaces.json, so switching on a class the pack cannot do fails before it merges."""
    registry = Registry([PACK_KINDS])
    out = []
    for name in enabled:
        if name == LITIGATION:
            from document_deliverables.support import litigation_sitting

            if litigation_sitting.WORK_KIND.driver is not None:
                continue
        bare = name.removeprefix("revise_")
        # A negotiation slot has no revision kind: only the bare name is built.
        kind = CHRONOLOGY if bare == CHRONOLOGY else name if name in (DEMAND, NEGOTIATION) else KIND_OF.get(bare)
        if kind is None or registry.get(kind) is None:
            out.append(name)
    return out


def run_task(
    task_id: str, *, home_root: Path, seat: SeatCall, make_worker: Callable[[], Worker], cap_usd: float
) -> str:
    """One seat task, start to finish or to the ending a person must see. Returns the ending code."""
    home = home_root / task_id
    home.mkdir(parents=True, exist_ok=True)
    marker = home / "delivered.json"
    if marker.exists():
        return "already_delivered"
    if (home / "finish-filed.json").exists():
        return "finish_in_progress"  # a finish from a dry run is filing this task: a sitting never files beside it
    from document_deliverables.support.sitting_work_kinds import run_work_kind  # here: its drivers import this module

    work_kind_end, got = run_work_kind(task_id, home=home, seat=seat, make_worker=make_worker, cap_usd=cap_usd)
    if work_kind_end is not None:
        return work_kind_end
    if not got.get("ok"):
        return read_ending("envelope", got.get("error"))
    task = got["task"]
    if task.get("task_id") != task_id:
        return "envelope_mismatch"
    # A document task's requests go to the firm's workspace roles, which make and answer them (document_deliverables/coordinator/take.py):
    # no kind here makes a document, so one offered to this driver all the same ends named, held and mailed.
    return f"kind_not_built:{got.get('not_built') or task.get('document_class')}"


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="python -m document_deliverables.coordinator.seat_task")
    ap.add_argument("task_id")
    ap.add_argument("--seat-app", required=True)
    ap.add_argument("--repo", required=True, help="this workspace's checkout")
    ap.add_argument("--home", required=True, help="where each task's inputs and runner state are kept")
    ap.add_argument("--cap-usd", type=float, default=limit.CLAIMED_TASK_LIMIT_USD)
    return ap


def main(argv: list[str] | None = None) -> int:
    from document_deliverables.seat.calls.seat_calls import RealSeat
    from document_deliverables.worker.worker_cli import walled

    argv = argv if argv is not None else sys.argv[1:]
    if "--dry" in argv or "--finish-from" in argv:  # writing nothing to the seat, or filing that (dry_sitting.py)
        from document_deliverables.support import dry_sitting

        return dry_sitting.main(argv)
    args = build_parser().parse_args(argv)
    # One task past its share of the machine's memory ends held memory_ceiling, named, never a
    # kernel kill that takes the other tasks on the box with it (memory_ceiling.py, 2026-12-09).
    from document_deliverables.support import memory_ceiling

    memory_ceiling.guard(args.task_id)
    scratch = Path(args.home) / args.task_id / "readback"
    seat = RealSeat(args.seat_app, Path(args.repo), log=lambda line: print(line, file=sys.stderr), scratch=scratch)
    # No agent run outlives the wall: each is held to the time left before the runner's own deadline, and no
    # seat call waits out a release past it (seat_errors.set_call_deadline).
    deadline = STARTED + WALL_S - DELIVER_MARGIN_S
    set_call_deadline(deadline)
    end = run_task(
        args.task_id,
        home_root=Path(args.home),
        seat=seat,
        make_worker=lambda: walled(deadline=deadline + paused_s()),  # asked once the task is taken
        cap_usd=args.cap_usd,
    )
    pulled = Path(args.home) / args.task_id / "pull.json"
    not_read = json.loads(pulled.read_text()).get("not_read", 0) if pulled.exists() else 0
    second = second_rounds(Path(args.home) / args.task_id, args.task_id)
    end = unreached_delivery(end)  # a delivery the seat never answered is run again, never held (seat_errors)
    print(f"WORKRUNNER_END {args.task_id} {end} not_read={not_read} second={second}")
    return 0 if end in ("delivered", "delivered:not_marked", "already_delivered") else 1


if __name__ == "__main__":
    raise SystemExit(main())
