"""Carry one task that waits on a client's seat through its kind's driver, and back.

    python -m document_deliverables.support.seat_task <task_id> --seat-app hermes-<slug> --repo <checkout>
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
``finish_document``: no new one can be made), and its delivery is recorded by :func:`deliver`: the seat's queued task
ended (``tasks.stop``) and the filed documents recorded with the Operator's own bound reply in the requester's thread
(``deliver_by_smd --notify``, dry run, then confirm). ``--dry`` is dry_sitting.py.

A task already delivered is left alone. Prints one line of codes only.
"""

from __future__ import annotations

import argparse
import os
import re
import json
import shutil
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from document_deliverables.runs.core import store, work
from document_deliverables.runs.core.registry import Registry
from document_deliverables.runs.core.runner import Runner
from document_deliverables.runs.ports.worker import Worker
from document_deliverables.support import firm_answer, handed
from document_deliverables.support.row_home import KIND_OF
from document_deliverables.support.seat_calls import SeatCall
from document_deliverables.support.seat_errors import set_call_deadline, unreached_delivery
from document_deliverables.support.sitting_end import deferred_ending, marker
from document_deliverables.support.seat_doorway import SeatDoorway as SeatDoorway
from document_deliverables.support.seat_home import second_rounds
from document_deliverables.support.sitting_end import read_ending
from document_deliverables.support.seat_take import paused_s

#: The paid route (the real task a firm's request starts):
#: it runs a model on the key it is given and does not call paid_guard.refuse_on_client_key
#: (paid_guard.py, tests/test_paid_guard.py).
PAID_ROUTE = True

PACK_KINDS = Path(__file__).resolve().parents[2] / "packs" / "law_ca" / "kinds"
#: Not a drafting class: the chronology kind's own task (seat_chron_task.py), checked against the pack like the rest.
CHRONOLOGY = "medical_chronology"
#: The pack's kind for a demand, as its rows and its library slots are named (row_home.py). No kind of it runs here.
DEMAND = "demand_letter"
#: Nor the negotiation watch's weekday slot (negotiation_sitting.py), its kind the pack's of the same name.
NEGOTIATION = "negotiation_offers"
#: Nor the litigation kind's (litigation_sitting.py), which runs the task runner's own litigation task unchanged
#: and so has no kind in the pack: built when its driver is.
LITIGATION = "litigation_status"
#: Beside a task's inputs: the attorney its files and rules were chosen for (library_choice.Whose).
WHOSE = "whose.json"
DEFAULT_CAP_USD = 30.0
SHA256 = re.compile(r"[0-9a-f]{64}")
#: The claim's wall clock (bin/ops-coordinator-take ``WR_WALL``, the same setting), at which
#: bin/ops-coordinator-run stops this process; the runner stops taking steps this long before it, so the
#: filings it has made are delivered inside the wall.
WALL_S = int(os.environ.get("OPS_WORKRUNNER_WALL_SECONDS") or 25200)
DELIVER_MARGIN_S = 1800
#: When this process started: the runner's deadline counts from here, not from the end of the pulls.
STARTED = time.monotonic()
#: The one question a later run can see answered without the firm's reply: the library holds it.
LIBRARY_QUESTION = "example_needed"


def unbuilt(enabled: list[str]) -> list[str]:
    """The switched-on task kinds (``<class>`` or ``revise_<class>``) with no kind in the pack to run them.

    Read at every task, and by a test over workspaces.json, so switching on a class the pack cannot do
    fails before merge and, if it ever reaches a workspace, holds each of its tasks loudly.
    """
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


def folder_name(document_class: str, task_id: str, day: time.struct_time) -> str:
    """The folder a new draft is filed in, named by the drafting kind's own code (tasks/drafting/folder.py),
    so a draft is found where the firm finds the old kind's. The task runner is on the path wherever this
    runs: the workspace's PYTHONPATH (bin/ops-coordinator-run) and the tests' conftest."""
    from tasks.drafting import folder  # pyright: ignore[reportMissingImports] - the task runner, from this checkout

    return folder.folder_name(folder.TITLES[document_class], folder.date_stamp(day), task_id)


def _drive(runner: Runner, st: store.Store, task_id: int, deadline: float) -> None:
    while time.monotonic() < deadline:
        runner.tick()
        if str(store.task(st.conn, task_id)["state"]) not in ("queued", "running"):
            return
        if work.deferral(st.conn, task_id) is not None:
            return  # a work run with no time left, or every account at its limit: this sitting gains nothing
        if runner.sessions:
            runner.wait_io(1.0)
        elif runner.idle():
            time.sleep(1.0)


#: The worker's error code for a run whose output held a credential (worker_cli): the task is held for SMD.
CREDENTIAL_IN_OUTPUT = "credential_in_output"


def ending(conn: Any, task_id: int, first_marker: str | None = None) -> str:
    row = store.task(conn, task_id)
    state = str(row["state"])
    if state == "finished":
        return "finished"
    deferred = deferred_ending(conn, task_id, marker(conn, task_id), first_marker)
    if deferred is not None:
        return deferred
    wait = conn.execute("SELECT code FROM waits WHERE job_id = ? AND state = 'open'", (task_id,)).fetchone()
    helped = conn.execute(
        "SELECT stop_code, tried FROM help_requests WHERE job_id = ? AND state = 'open'", (task_id,)
    ).fetchone()
    if wait is not None:
        return f"needs_firm:{wait[0]}"
    if helped is not None and CREDENTIAL_IN_OUTPUT in str(helped[1] or ""):
        # A run's output held a credential: nothing of it came back. Named, so the held claim's mail says so.
        return f"help_{CREDENTIAL_IN_OUTPUT}"
    if helped is not None:
        return f"help_{helped[0]}"
    return f"{state}_{row['reason_code'] or 'none'}"


def example_arrived(seat: SeatCall, task: dict[str, Any], inputs: Path) -> bool:
    """The firm's library read again, alone: True, with the run's inputs refreshed, once it holds an
    accepted base and a finished example (the kind reads them again when the answered step runs)."""
    fresh = inputs.parent / "recheck"
    shutil.rmtree(fresh, ignore_errors=True)
    (fresh / "base").mkdir(parents=True)
    (fresh / "examples").mkdir()
    try:  # the attorney the task was laid out for, so the refreshed files are the same attorney's
        whose = json.loads((inputs / WHOSE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        whose = None
    # The voice laid again beside the new examples, read only once they have come: the old examples folder,
    # voice and all, is replaced below.
    laid = handed.lay(seat, task["document_class"], fresh / "base", fresh / "examples", handed.chosen(whose),
                      arrived=lambda got: bool(got.get("base") and got.get("examples")))  # fmt: skip
    if not laid["ok"]:
        shutil.rmtree(fresh, ignore_errors=True)
        return False
    for name in ("base", "examples"):
        shutil.rmtree(inputs / name, ignore_errors=True)
        if (inputs / ".ready").exists():
            shutil.move(str(fresh / name), str(inputs / name))
    shutil.rmtree(fresh, ignore_errors=True)
    return True


def answer_wait(
    home: Path,
    task_id: str,
    runner_task: int,
    wait_id: int,
    state_dir: Path | None = None,
    code: str = LIBRARY_QUESTION,
) -> None:
    """The open library question answered through the runner's own signal; applied at its next tick."""
    opened = (runner_task, wait_id, code, 0.0)
    firm_answer.signal(home, task_id, opened, "added to the library", source="library", state_dir=state_dir)


#: The roles a first delivery's document may be filed under: a Word draft, or a court form code filled.
DOCUMENT_ROLES = ("draft", "form")


def record_problem(files: list[dict[str, Any]], *, revision: bool = False) -> str | None:
    """Why the delivery record could not be recorded, before the seat task is stopped for it: every file
    read back (a file id, its sha256), and a draft among them (deliver_by_smd ``parse_record``). A
    revision that changed only exhibits files no draft: there every filing is a new version of a delivered
    file (``revises``), and the recorder accepts that for a revision alone."""
    if any(not f.get("file_id") or not SHA256.fullmatch(str(f.get("sha256") or "")) for f in files):
        return "deliver_unproven_filing"
    # A filed court form (role ``form``) is the task's document where nothing else is: a
    # request for form interrogatories alone files the form and its note, and no Word draft.
    if any(f["role"] in DOCUMENT_ROLES for f in files) or (revision and all(f.get("revises") for f in files)):
        return None
    return "deliver_no_draft"


def _with_revises(receipt: dict[str, Any]) -> dict[str, Any]:
    """A receipt with the delivered document it is a new version of, as its payload named it (``echo``)."""
    named = receipt.get("revises") or (receipt.get("echo") or {}).get("revises")
    return {**receipt, "revises": named} if named else receipt


def deliver(
    seat: SeatCall, task_id: str, receipts: dict[str, Any], folder_id: str = "", coverage: list[str] | None = None
) -> str:
    """End the seat's task and record the filed documents as its delivery, with the Operator's one reply.

    ``folder_id``: a revision's delivered folder, recorded as before so its next revision routes the same;
    a fresh draft's is the folder its filings made. ``coverage``: a planned task's fixed reply lines (who the
    sets cover and who not, and why), which the seat checks and says in the reply.
    """
    files = [
        {
            "file_id": r.get("file_id"),  # absent on a filing a kill cut short: refused below, nothing stopped
            "name": r.get("name") or r.get("document"),
            "bytes": r.get("bytes"),
            "sha256": r.get("sha256"),
            "role": r.get("role") or "draft",
            **({"revises": r["revises"]} if r.get("revises") else {}),
        }
        for r in (_with_revises(r) for r in receipts.values())
    ]
    if not files:
        return "nothing_filed"
    unproven = record_problem(files, revision=bool(folder_id))
    if unproven:
        return unproven  # the seat task is left waiting, nothing stopped: a filing may be on the matter
    stopped = seat("stop", {"task": task_id})
    if not stopped.get("ok"):
        return f"stop_{stopped.get('error')}"
    record: dict[str, Any] = {"folder_id": folder_id or next(iter(receipts.values()))["folder_id"], "files": files}
    if coverage:
        record["coverage"] = coverage
    dry = seat("deliver", {"task": task_id, "record": record, "confirm": None})
    if dry.get("error") == "already_delivered":
        return "delivered"
    if not dry.get("ok") or not dry.get("digest"):
        return f"deliver_{dry.get('error') or 'no_digest'}"
    live = seat("deliver", {"task": task_id, "record": record, "confirm": dry["digest"]})
    return "delivered" if live.get("ok") else f"deliver_{live.get('error')}"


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
    from document_deliverables.support.sitting_work_kinds import (
        run_work_kind,
    )  # a chronology's and a records request's drivers

    work_kind_end, got = run_work_kind(task_id, home=home, seat=seat, make_worker=make_worker, cap_usd=cap_usd)
    if work_kind_end is not None:
        return work_kind_end
    if not got.get("ok"):
        return read_ending("envelope", got.get("error"))
    task = got["task"]
    if task.get("task_id") != task_id:
        return "envelope_mismatch"
    # A document task's requests go to the firm's workspace roles, which make and answer them (document_deliverables/plumbing/take.py):
    # no kind here makes a document, so one offered to this driver all the same ends named, held and mailed.
    return f"kind_not_built:{got.get('not_built') or task.get('document_class')}"


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="python -m document_deliverables.support.seat_task")
    ap.add_argument("task_id")
    ap.add_argument("--seat-app", required=True)
    ap.add_argument("--repo", required=True, help="this workspace's checkout")
    ap.add_argument("--home", required=True, help="where each task's inputs and runner state are kept")
    ap.add_argument("--cap-usd", type=float, default=DEFAULT_CAP_USD)
    return ap


def main(argv: list[str] | None = None) -> int:
    from document_deliverables.support.seat_calls import RealSeat
    from document_deliverables.support.worker_cli import walled

    argv = argv if argv is not None else sys.argv[1:]
    if "--dry" in argv or "--finish-from" in argv:  # writing nothing to the seat, or filing that (dry_sitting.py)
        from document_deliverables.support import dry_sitting

        return dry_sitting.main(argv)
    args = build_parser().parse_args(argv)
    # One task past its share of the machine's memory ends held workrunner_memory_ceiling, named, never a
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
