"""Carry one hand-over row from a client's seat through the general kind ``as_asked``, and back.

    python -m workrunner_adapters.handover_job <owed id> --seat-app hermes-<slug> --repo <checkout>
        --home <dir> [--pack law_ca] [--cap-usd N]

Run on the client's ops workspace by bin/ops-workrunner-run (the claim's kind ``as_asked``), under ops-job
(docs/plans/job-runner/workspace-handoff.md, sections 2 to 5). This driver:

1. reads the open row from the seat (seat_handover ``handover_row``): the request's envelope, the matter,
   why it was handed over, and the documents the thread delivered; a row closed meanwhile ends
   ``already_delivered`` (another route delivered it), one back with SMD ends ``handover_not_ours``;
2. lays out the inputs under ``<home>/<id>/inputs``: the request email and its thread, read by id from the
   Operator's mailbox up to the claim (``request/request.txt``, ``request/thread.txt``; seat_handover
   ``handover_mail``), and the hold (``request/hold.txt``), the matter's
   files, the delivered documents (fetched by id, as the firm has them now), the firm's base and examples
   for the row's document class, and its rules;
3. runs the REAL runner on ``as_asked`` with a Doorway that files only on the row's matter (seat_doorway)
   and the walled agent, with no ``reply_to``: the runner sends nothing;
4. finished: records the delivery on the seat (``handover_deliver``: the filed documents read back by id,
   or the answer's checked sentences), and the seat sends the Operator's one reply in code;
5. ended on one of the closed could-not codes: the seat ends the row could-not and pages SMD
   (``handover_end``). What the agent saw stays here, in ``could_not.seen``; only the code leaves;
6. a run that failed and will not become a result (a stop not on the list, the job failed): the row ends
   ``work_not_finished`` the same way, at once. A deferral (a usage limit, no time left) or a seat that
   could not be read reaches nothing: the claim offers it again, and the seat's own deadline ends the row
   and pages if it never finishes (and a wall or a crash, which end this process, likewise).

Prints one line, ``WORKRUNNER_END <id> <code>``, with the codes the tick already knows, plus
``could_not:<code>``, which the claim ends done (the row is SMD's now, and paged): never handed over again.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from packs.general.handover import flow
from workrunner.core import intake, store
from workrunner.core.registry import Registry
from workrunner.core.runner import Runner
from workrunner.core.runtime import Runtime
from workrunner.ports.worker import Worker
from workrunner.standins.clock import SystemClock
from workrunner.standins.kit import standin_ports
from workrunner.standins.level import FixedLevel
from workrunner_adapters.seat_calls import SeatCall
from workrunner_adapters.seat_errors import set_call_deadline
from workrunner_adapters.seat_doorway import SeatDoorway
from workrunner_adapters.seat_home import write_whole
from workrunner_adapters.seat_job import _drive, ending
from workrunner_adapters.seat_revise import lay_out_delivered

#: The paid route (the real hand-over a firm's request starts):
#: it runs a model on the key it is given and does not call paid_guard.refuse_on_client_key
#: (paid_guard.py, tests/test_paid_guard.py).
PAID_ROUTE = True

GENERAL_KINDS = Path(__file__).resolve().parents[1] / "packs" / "general" / "kinds"
KIND = "as_asked"
#: The seat's could-not codes a sitting may end a row with (workspace_broker/handover.py COULD_NOT, less
#: ``deadline``, which is the seat's own).
COULD_NOT = frozenset(
    {
        "not_clear_what_is_asked",
        "matter_not_settled",
        "needs_firm_input",
        "no_library_example",
        "outside_the_file",
        "legal_judgment_needed",
        "inputs_unreadable",
        "change_not_proven",
        "check_blocked",
        "answer_not_found",
        "cost_limit",
        "work_not_finished",
    }
)
#: The runner's endings that are over for this sitting and will not become a result by waiting: a step's help
#: (a stop not on the list above, such as ``work_failed``), or the job failed or cancelled. The row ends
#: ``work_not_finished`` at once, paged. A deferral (a usage limit, no time left) and a seat that could not be
#: read are not here: the claim offers them again, and the seat's deadline ends the row if they never finish.
FINAL_ENDINGS = ("help_", "failed_", "cancelled_")
#: The kind's own wall (kind.toml ``[limits] wall_s``): the runner stops taking steps this long before it.
WALL_S = 3600
DELIVER_MARGIN_S = 300
DEFAULT_CAP_USD = 20.0
STARTED = time.monotonic()


def _seen(home: Path, code: str, tried: str) -> None:
    """What the sitting saw when it could not: kept here, beside the job, and never sent anywhere."""
    write_whole(home / "could_not.seen", json.dumps({"code": code, "tried": tried, "at": time.time()}))


#: The demand lane's variants (contracts/document-kinds.yaml ``demand_letter.variants``), each its own slot.
DEMAND_VARIANTS = ("pre_suit", "litigation")


def library_name(row: dict[str, Any]) -> str:
    """The one name a row's library slot, rules and format check are read under: the row's document class; for a
    row with none, the lane's own slot (a chronology's ``chron_layout.LIBRARY_KIND``; a demand's
    ``demand_sitting.SLOT`` of a variant the row settles); "" when none can be settled (no examples are laid out,
    and the staging ends the row once, for a person: handover_worker.stage_result)."""
    from workrunner_adapters import chron_layout, demand_sitting

    klass = str(row.get("document_class") or "")
    if klass:
        return klass
    env = row.get("envelope") or {}
    lane = str(env.get("lane") or "")
    if lane == "medchron":
        return chron_layout.LIBRARY_KIND
    variant = str(env.get("variant") or "")
    if lane == "demand" and variant in DEMAND_VARIANTS:
        return demand_sitting.SLOT.format(variant=variant)
    return ""


def lay_out(seat: SeatCall, row: dict[str, Any], inputs: Path) -> dict[str, Any]:
    """The run's inputs, once. ``{"folders", "ok", "delivered", "error"?}``."""
    folders = {
        "request": inputs / "request",
        "matter_files": inputs / "matter",
        "firm_base": inputs / "base",
        "examples": inputs / "examples",
        "rules": inputs / "rules.txt",
    }
    delivered = None
    if row.get("delivered"):
        folders["delivered"] = inputs / "delivered"
        job = {"matter_id": row["matter_id"], "revise": {"files": row["delivered"], "folder_id": ""}}
        delivered = lay_out_delivered(seat, job, inputs)
        if "error" in delivered:
            return {"folders": folders, "ok": False, "delivered": None, "error": "inputs_unreadable"}
    if (inputs / ".ready").exists():
        return {"folders": folders, "ok": True, "delivered": delivered}
    for key in ("request", "matter_files", "firm_base", "examples"):
        folders[key].mkdir(parents=True, exist_ok=True)
    request, thread = read_request(seat, row)
    asked, threaded, held = flow.REQUEST_FILES
    write_whole(folders["request"] / asked, request + "\n")
    write_whole(folders["request"] / threaded, thread + "\n")
    hold = f"reason: {row.get('reason')}\nstop: {row.get('refusal_code')}\nkind: {row.get('kind')}\n"
    write_whole(folders["request"] / held, hold)
    pulled = seat("pull_matter", {"matter_id": row["matter_id"], "dest": str(folders["matter_files"])})
    klass = library_name(row)
    library = {"ok": True}
    if klass:
        library = seat(
            "library", {"kind": klass, "base_dir": str(folders["firm_base"]), "examples_dir": str(folders["examples"])}
        )
    rules = seat("rules", {"kind": klass or "memo", "dest": str(folders["rules"])})
    ok = bool(request) and all(x.get("ok") for x in (pulled, library, rules))
    if ok:
        (inputs / ".ready").write_text("ready\n")
    return {"folders": folders, "ok": ok, "delivered": delivered, **({} if ok else {"error": "inputs_unreadable"})}


def _message(m: dict[str, Any]) -> str:
    head = f"From: {m.get('sender')}\nReceived: {m.get('received_at')}\nSubject: {m.get('subject')}"
    return f"{head}\n\n{str(m.get('text') or '').strip()}"


def read_request(seat: SeatCall, row: dict[str, Any]) -> tuple[str, str]:
    """(the request email, its thread up to the claim), read by id from the Operator's mailbox on the seat
    (seat_handover ``handover_mail``); text kept in this job's home only. When the mailbox cannot give it,
    the words the seat recorded with the row (a refused drafting request's envelope), and no thread."""
    got = seat("handover_mail", {"owed_id": str(row["id"])})
    if got.get("ok") and isinstance(got.get("request"), dict):
        thread = [m for m in got.get("thread") or [] if isinstance(m, dict)]
        return _message(got["request"]), "\n\n---\n\n".join(_message(m) for m in thread)
    env = row.get("envelope") or {}
    return str(env.get("request_text") or "").strip(), ""


def run_runner(home: Path, row: dict[str, Any], doorway: SeatDoorway, worker: Worker, pack: str, cap_usd: float) -> str:
    state = home / "state"
    state.mkdir(parents=True, exist_ok=True)
    ports = standin_ports(state / "standins.db", clock=SystemClock())
    ports.doorway, ports.worker = doorway, worker
    ports.level = FixedLevel("handles")
    st = store.Store(state / "state.db")
    registry = Registry([GENERAL_KINDS])
    inputs = {"row": str(row["id"]), "matter": doorway.matter, "pack": pack}
    if row.get("document_class"):
        inputs["library_class"] = str(row["document_class"])
    job_id = intake.submit(
        st,
        registry,
        kind=KIND,
        inputs=inputs,
        routine_id=f"handover:{row['reason']}",
        reply_to=None,  # the runner sends nothing: the seat sends the one reply in code
        now=SystemClock().now(),
        submit_key=str(row["id"]),
        cost_cap_micros=int(cap_usd * 1_000_000),
    )
    runner = Runner(Runtime(st, registry, ports, state), slots=1)
    runner.start()
    try:
        _drive(runner, st, job_id, STARTED + WALL_S - DELIVER_MARGIN_S)
    finally:
        runner.close()
    (home / "runner-job").write_text(str(job_id))
    return ending(st.conn, job_id)


def _answer(home: Path) -> tuple[str, list[dict[str, Any]]]:
    """The form and the checked answer sentences, from the runner's saved code_check result."""
    st = store.Store(home / "state" / "state.db")
    try:
        job = int((home / "runner-job").read_text())
        got = st.conn.execute(
            "SELECT result_json FROM step_results WHERE job_id = ? AND step = 'code_check' "
            "ORDER BY committed_at DESC, rowid DESC",
            (job,),
        ).fetchone()
    finally:
        st.conn.close()
    done = json.loads(got[0]) if got else {}
    sentences = [
        {"sentence": s["sentence"], "page": s["page"], "file_name": shown(str(s["file"]))}
        for s in done.get("answer") or []
    ]
    return str(done.get("form") or ""), sentences


def shown(name: str) -> str:
    """A matter file's name as the firm knows it: the seat lays it out as "<id> <name>"."""
    head, _, rest = Path(name).name.partition(" ")
    return rest if rest and len(head) >= 8 and head.replace("-", "").isalnum() else Path(name).name


def deliver(seat: SeatCall, home: Path, owed_id: str) -> str:
    form, answer = _answer(home)
    receipts = json.loads((home / "filed.json").read_text()) if (home / "filed.json").exists() else {}
    files = [
        {
            "file_id": r.get("file_id"),
            "name": r.get("name") or r.get("document"),
            "bytes": r.get("bytes"),
            "sha256": r.get("sha256"),
            **({"revises": r["echo"]["revises"]} if (r.get("echo") or {}).get("revises") else {}),
        }
        for r in receipts.values()
    ]
    got = seat("handover_deliver", {"record": {"owed_id": owed_id, "form": form, "files": files, "answer": answer}})
    if not got.get("ok"):
        return f"deliver_{got.get('error') or 'refused'}"
    write_whole(home / "delivered.json", json.dumps({"owed_id": owed_id, "at": time.time(), "reply": got.get("reply")}))
    return "already_delivered" if got.get("already") else "delivered"


def run_job(
    owed_id: str,
    *,
    home_root: Path,
    seat: SeatCall,
    make_worker: Callable[[], Worker],
    pack: str,
    cap_usd: float,
    file_mode: str = "staged",
) -> str:
    home = home_root / owed_id
    home.mkdir(parents=True, exist_ok=True)
    if (home / "delivered.json").exists():
        return "already_delivered"
    # STAGED (handover_staged.py, workspaces.json handover.file): every step runs, every filing is held and the
    # delivery that sends the reply is never called; the hand process checks the result and files it.
    from workrunner_adapters import handover_staged

    staging = (
        handover_staged.pinned_mode(home, file_mode) != handover_staged.LIVE
    )  # the row's mode, never the switch's now
    if staging and (home / handover_staged.OUT / handover_staged.STAGED_JSON).exists():
        return handover_staged.ENDING
    if staging:
        seat = handover_staged.hold(seat, home)
    got = seat("handover_row", {"owed_id": owed_id})
    if not got.get("ok"):
        error = str(got.get("error") or "unread")
        return {"already_delivered": "already_delivered", "not_the_workspaces": "handover_not_ours"}.get(
            error, f"handover_row_{error}"
        )
    row = got["row"]
    # The matter's number, for the hand-work task bin/ops-workrunner-run leaves when this ends could-not.
    write_whole(home / "matter", str(row.get("matter_number") or row.get("matter_id") or ""))
    from workrunner_adapters import handover_worker

    if row.get("reason") == handover_worker.REASON:
        # A job request passed on at intake: straight to the monitor agent's worker, never the walled run.
        return handover_worker.prepare(seat, home, row)
    if not row.get("matter_id"):
        return could_not(seat, home, owed_id, "matter_not_settled", "the row names no matter")
    laid = lay_out(seat, row, home / "inputs")
    if not laid["ok"]:
        return could_not(seat, home, owed_id, "inputs_unreadable", str(laid.get("error") or ""))
    doorway = SeatDoorway(
        seat=seat,
        matter=str(row.get("matter_number") or row["matter_id"]),
        matter_id=str(row["matter_id"]),
        folders=laid["folders"],
        home=home,
        folder=f"Requested {time.strftime('%Y-%m-%d', time.localtime())} {owed_id[-6:]}",
        delivered=laid["delivered"],
    )
    end = run_runner(home, row, doorway, make_worker(), pack, cap_usd)
    if end == "finished":
        if isinstance(seat, handover_staged.StagedSeat):
            # The run's own code_check step ran the shared check on these held bytes (flow.py), so not twice.
            return handover_staged.stage(seat, home, owed_id, str(row["matter_id"]), deliver, could_not,
                                         library_class=library_name(row), pack=pack,
                                         checked_in_run=True)  # fmt: skip
        return deliver(seat, home, owed_id)
    # The runner's own cost question (core/spend.py on_limit) is never asked of the firm here: the cap ends it.
    code = "cost_limit" if end == "needs_firm:cost_limit" else end.removeprefix("help_")
    if code in COULD_NOT:
        return could_not(seat, home, owed_id, code, end)
    if end.startswith(FINAL_ENDINGS):
        return could_not(seat, home, owed_id, "work_not_finished", end)
    return end


def could_not(seat: SeatCall, home: Path, owed_id: str, code: str, tried: str) -> str:
    """The row ended could-not on the seat; what was seen stays here."""
    _seen(home, code, tried)
    got = seat("handover_end", {"owed_id": owed_id, "code": code})
    return f"could_not:{code}" if got.get("ok") else f"handover_end_{got.get('error') or 'refused'}"


def main(argv: list[str] | None = None) -> int:
    from workrunner_adapters.seat_calls import RealSeat
    from workrunner_adapters.worker_cli import walled
    from workrunner_adapters import handover_staged

    ap = argparse.ArgumentParser(prog="python -m workrunner_adapters.handover_job")
    ap.add_argument("owed_id")
    ap.add_argument("--seat-app", required=True)
    ap.add_argument("--repo", required=True)
    ap.add_argument("--home", required=True)
    ap.add_argument("--pack", default="law_ca")
    ap.add_argument("--cap-usd", type=float, default=DEFAULT_CAP_USD)
    args = ap.parse_args(argv)
    scratch = Path(args.home) / args.owed_id / "readback"
    seat = RealSeat(args.seat_app, Path(args.repo), log=lambda line: print(line, file=sys.stderr), scratch=scratch)
    deadline = STARTED + WALL_S - DELIVER_MARGIN_S
    set_call_deadline(deadline)  # no seat call waits out a release past it
    mode = handover_staged.file_mode(Path(args.repo), args.seat_app)  # a missing or unread switch: staged
    end = run_job(
        args.owed_id,
        home_root=Path(args.home),
        seat=seat,
        make_worker=lambda: walled(deadline=deadline),
        pack=args.pack,
        cap_usd=args.cap_usd,
        file_mode=mode,
    )
    print(f"WORKRUNNER_END {args.owed_id} {end}")
    return (
        0
        if end in ("delivered", "already_delivered", handover_staged.ENDING, "to_monitor")
        or end.startswith("could_not:")
        else 1
    )


if __name__ == "__main__":
    raise SystemExit(main())
