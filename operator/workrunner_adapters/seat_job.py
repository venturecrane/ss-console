"""Carry one drafting job that waits unrun on a client's seat through the work runner, and back.

    python -m workrunner_adapters.seat_job <job_id> --seat-app hermes-<slug> --repo <checkout>
        --home <dir> [--cap-usd N]

Run on the client's ops workspace by bin/ops-workrunner-run, under ops-job. A
job of a kind whose lane proof is absent waits QUEUED on the seat, unrun
(runners/jobs/jobs/lane_proof.py); that wait is the hand-off. This driver:

1. reads the job's envelope from the seat (matter, the request, the requester,
   the document class) and lays out its inputs in ``<home>/<job>/inputs``: the
   matter's files, the firm's accepted base and examples for the class, and its
   recorded rules;
2. runs the REAL runner on the pack's kind for the class, with a Doorway whose
   filing puts each document on the job's own matter and reads it back by
   sha256 (any other matter is refused), the walled agent as the worker, a
   level that lets this kind file a draft for review, and no ``reply_to``, so
   the runner itself sends nothing;
3. when the job finished: ends the seat's queued job (``jobs.stop``) and
   records the filed documents as its delivery with the Operator's own bound
   reply in the requester's thread (``deliver_by_smd --notify``, dry run, then
   confirm), so nobody at SMD steps in;
4. on any other ending: files and sends nothing more, leaves the seat job
   waiting, and returns the ending as a code for the claim
   (bin/ops-finisher-claim end), which the tick mails to team@ and the hourly
   check shows;
5. a job waiting on the firm (the kind asked its declared question) asks it
   itself, once: the kind's words exactly as the runner composes its
   ``need_something`` message (workrunner/core/responses.py), sent as an SMD
   note in the requester's own thread through the seat's dry run and digest
   (seat_calls ``ask``). Asked, it ends ``asked_firm:<code>``; any failure to
   ask sends nothing more and ends ``needs_firm:<code>``, for SMD to ask. A
   later run of a job asked ``example_needed`` reads the firm's library first,
   before the matter: still no base and example, it ends ``asked_firm`` again
   and sends nothing; both there, it answers the open question through the
   runner's own signal (workrunner/core/signals.py ``answer``) and the job goes
   on. The other questions are answered in the thread, which nothing carries
   back yet, so they wait for SMD.

A second run of the same job continues the same runner state (the job is
submitted under the seat's job id), so nothing is filed or sent twice, and a
job already delivered is left alone. Prints one line of codes only.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from workrunner.core import intake, responses, signals, store
from workrunner.core.kept import read_kept
from workrunner.core.registry import Registry
from workrunner.core.runner import Runner
from workrunner.core.runtime import Runtime
from workrunner.core.spend import parse_call_idem_key
from workrunner.ports.errors import ReceiverError
from workrunner.ports.worker import Worker
from workrunner.standins.clock import SystemClock
from workrunner.standins.kit import standin_ports
from workrunner.standins.level import FixedLevel
from workrunner_adapters.rehearse_job import library_counts
from workrunner_adapters.seat_calls import SeatCall

PACK_KINDS = Path(__file__).resolve().parents[1] / "packs" / "law_ca" / "kinds"
#: The seat's document class -> the pack's kind that does it. A class not listed is not built.
KIND_OF = {"discovery_response": "discovery_responses"}
FOLDER = "Draft responses {date}"
#: A filing that failed before any byte reached the seat's connector: safe to try again.
NOTHING_SENT = ("spool_failed", "no_such_op")
DEFAULT_CAP_USD = 20.0
RUN_DEADLINE_S = 7 * 3600
#: The one question a later run can see answered without the firm's reply: the library holds it.
LIBRARY_QUESTION = "example_needed"


class SeatDoorway:
    """The client's practice system as the runner sees it: folders laid out for reads, filing on one matter."""

    def __init__(self, *, seat: SeatCall, matter: str, matter_id: str, folders: dict[str, Path], home: Path) -> None:
        self.seat, self.matter, self.matter_id, self.folders, self.home = seat, matter, matter_id, folders, home
        self.receipts = home / "filed.json"

    def read(self, target: str, query: dict[str, Any]) -> Any:
        if target == "library" and query.get("matter") == self.matter:
            return library_counts(self.folders)
        if query.get("matter") != self.matter or target not in self.folders:
            raise KeyError(f"no read {target!r} for this job's matter")
        return {"path": str(self.folders[target])}

    def _held(self) -> dict[str, Any]:
        return json.loads(self.receipts.read_text()) if self.receipts.exists() else {}

    def perform(self, idem_key: str, verb: str, target: str, payload: dict[str, Any]) -> dict[str, Any]:
        if verb != "file_document" or target != self.matter or payload.get("matter") != self.matter:
            raise ReceiverError("refused: a filing for another matter, or not a filing")
        data = read_kept(self.home / "state", parse_call_idem_key(idem_key)[0], payload)
        held = self._held()
        folder = next((r["folder_id"] for r in held.values() if r.get("folder_id")), "")
        with tempfile.TemporaryDirectory(dir=self.home) as scratch:
            path = Path(scratch) / Path(str(payload["name"])).name
            path.write_bytes(data)
            today = time.strftime("%Y-%m-%d")
            got = self.seat(
                "file",
                {"matter_id": self.matter_id, "folder_id": folder, "folder_name": FOLDER.format(date=today),
                 "name": path.name, "path": str(path)},
            )  # fmt: skip
        if not got.get("ok") and got.get("error") in NOTHING_SENT:
            raise ReceiverError(f"filing {got.get('error')}")  # nothing reached the matter: the runner may try again
        if not got.get("ok"):
            # It may be on the matter and was not proven there: never sent again, and the read-back
            # below cannot match, so a person looks (help), never a second copy.
            got = {**got, "name": path.name, "bytes": len(data), "sha256": "unproven"}
        held[idem_key] = {k: got.get(k) for k in ("folder_id", "file_id", "name", "bytes", "sha256")}
        self.receipts.write_text(json.dumps(held, indent=1))
        return held[idem_key]

    def lookup(self, idem_key: str) -> dict[str, Any] | None:
        return self._held().get(idem_key)

    def read_back(self, idem_key: str, receipt: dict[str, Any]) -> dict[str, Any]:
        """The filing as the seat read it back, in the payload's own terms; a changed sha256 is a mismatch."""
        return {"name": receipt["name"], "sha256": receipt["sha256"], "size": receipt["bytes"], "matter": self.matter}


def lay_out(seat: SeatCall, job: dict[str, Any], inputs: Path) -> dict[str, Any]:
    """The run's inputs, once: the matter's files, the accepted base and examples, the recorded rules."""
    folders = {"matter_files": inputs / "matter", "firm_base": inputs / "base", "examples": inputs / "examples"}
    folders["rules"] = inputs / "rules.txt"
    if (inputs / ".ready").exists():
        return {"folders": folders, "ok": True}
    for key in ("matter_files", "firm_base", "examples"):
        folders[key].mkdir(parents=True, exist_ok=True)
    pulled = seat("pull_matter", {"matter_id": job["matter_id"], "dest": str(folders["matter_files"])})
    library = seat(
        "library",
        {
            "kind": job["document_class"],
            "base_dir": str(folders["firm_base"]),
            "examples_dir": str(folders["examples"]),
        },
    )
    rules = seat("rules", {"kind": job["document_class"], "dest": str(folders["rules"])})
    ok = all(x.get("ok") for x in (pulled, library, rules))
    if ok:
        (inputs / ".ready").write_text("ready\n")
    return {"folders": folders, "ok": ok}


def _drive(runner: Runner, st: store.Store, job_id: int, deadline: float) -> None:
    while time.monotonic() < deadline:
        runner.tick()
        if str(store.job(st.conn, job_id)["state"]) not in ("queued", "running"):
            return
        if runner.sessions:
            runner.wait_io(1.0)
        elif runner.idle():
            time.sleep(1.0)


def run_runner(home: Path, kind: str, job: dict[str, Any], doorway: SeatDoorway, worker: Worker, cap_usd: float) -> str:
    """The runner on this one job to its ending; returns the ending as a code."""
    state = home / "state"
    state.mkdir(parents=True, exist_ok=True)
    ports = standin_ports(state / "standins.db", clock=SystemClock())
    ports.doorway, ports.worker = doorway, worker
    # Filing a draft on the matter for the firm to review is what this kind does.
    ports.level = FixedLevel("handles")
    st = store.Store(state / "state.db")
    registry = Registry([PACK_KINDS])
    job_id = intake.submit(
        st,
        registry,
        kind=kind,
        inputs={"matter": doorway.matter, "ask": str(job["request_text"])},
        routine_id=f"seat:{kind}",
        reply_to=None,  # the runner sends nothing: the seat's own reply goes out on delivery
        now=SystemClock().now(),
        submit_key=str(job["job_id"]),
        cost_cap_micros=int(cap_usd * 1_000_000),
    )
    runner = Runner(Runtime(st, registry, ports, state), slots=1)
    runner.start()
    try:
        _drive(runner, st, job_id, time.monotonic() + RUN_DEADLINE_S)
    finally:
        runner.close()
    return ending(st.conn, job_id)


def ending(conn: Any, job_id: int) -> str:
    row = store.job(conn, job_id)
    state = str(row["state"])
    if state == "finished":
        return "finished"
    wait = conn.execute("SELECT code FROM waits WHERE job_id = ? AND state = 'open'", (job_id,)).fetchone()
    helped = conn.execute(
        "SELECT stop_code FROM help_requests WHERE job_id = ? AND state = 'open'", (job_id,)
    ).fetchone()
    if wait is not None:
        return f"needs_firm:{wait[0]}"
    if helped is not None:
        return f"help_{helped[0]}"
    return f"{state}_{row['reason_code'] or 'none'}"


def open_wait(home: Path, job_id: str) -> tuple[int, int, str, float] | None:
    """(runner job, wait, question code, deadline) of the seat job's open question to its client, or None."""
    db = home / "state" / "state.db"
    if not db.exists():
        return None
    st = store.Store(db)
    try:
        row = st.conn.execute(
            "SELECT j.id, w.id, w.code, w.deadline FROM waits w JOIN jobs j ON j.id = w.job_id WHERE j.submit_key = ? "
            "AND w.state = 'open' AND w.wait_kind = 'client_answer' ORDER BY w.id DESC LIMIT 1",
            (job_id,),
        ).fetchone()
    finally:
        st.conn.close()
    return None if row is None else (int(row[0]), int(row[1]), str(row[2]), float(row[3]))


def ask_firm(seat: SeatCall, home: Path, job: dict[str, Any], kind: str) -> str:
    """Ask the open question in the requester's thread, once. ``asked_firm:<code>``, else ``needs_firm:<code>``."""
    waiting = open_wait(home, str(job["job_id"]))
    if waiting is None:
        return "needs_firm:none"
    _, wait_id, code, _ = waiting
    marks = home / "asked.json"
    asked = json.loads(marks.read_text()) if marks.exists() else {}
    if f"{code}:{wait_id}" in asked:
        return f"asked_firm:{code}"
    kind_def = Registry([PACK_KINDS]).get(kind)
    ref = str(job.get("message_ref") or "")
    if kind_def is None or code not in kind_def.decl.questions or not ref:
        return f"needs_firm:{code}"  # not the kind's own question, or no thread to ask it in
    decl = kind_def.decl
    ask = {
        "job": str(job["job_id"]),
        "request_ref": ref,
        "text": responses.NEED_PREFIX + responses.question_text(decl, code),
        "approved_by": f"work runner, fixed question {code} of {decl.kind} v{decl.version}",
    }
    dry = seat("ask", {**ask, "confirm": None})
    if not dry.get("ok") or not dry.get("digest"):
        return f"needs_firm:{code}"
    live = seat("ask", {**ask, "confirm": dry["digest"]})
    if not live.get("ok"):
        return f"needs_firm:{code}"
    asked[f"{code}:{wait_id}"] = {"at": time.time(), "asked": live.get("asked")}
    marks.write_text(json.dumps(asked, indent=1))
    return f"asked_firm:{code}"


def example_arrived(seat: SeatCall, job: dict[str, Any], inputs: Path) -> bool:
    """The firm's library read again, alone: True, with the run's inputs refreshed, once it holds an
    accepted base and a finished example (the kind's own rule, packs/law_ca/kinds/discovery_responses/
    plugin.py ``_library``, which reads them again when the answered step runs)."""
    fresh = inputs.parent / "recheck"
    shutil.rmtree(fresh, ignore_errors=True)
    (fresh / "base").mkdir(parents=True)
    (fresh / "examples").mkdir()
    got = seat(
        "library",
        {"kind": job["document_class"], "base_dir": str(fresh / "base"), "examples_dir": str(fresh / "examples")},
    )
    if not got.get("ok") or not got.get("base") or not got.get("examples"):
        shutil.rmtree(fresh, ignore_errors=True)
        return False
    for name in ("base", "examples"):
        shutil.rmtree(inputs / name, ignore_errors=True)
        if (inputs / ".ready").exists():
            shutil.move(str(fresh / name), str(inputs / name))
    shutil.rmtree(fresh, ignore_errors=True)
    return True


def answer_wait(home: Path, job_id: str, runner_job: int, wait_id: int) -> None:
    """The open example question answered through the runner's own signal; applied at its next tick."""
    st = store.Store(home / "state" / "state.db")
    try:
        signals.receive(
            st,
            job_id=runner_job,
            idem_key=f"seat:{job_id}:library:{wait_id}",  # a repeat is recorded a duplicate by the runner
            payload={"type": "answer", "code": LIBRARY_QUESTION, "value": "added to the library", "wait": wait_id},
            now=SystemClock().now(),
        )
    finally:
        st.conn.close()


def picked_up(seat: SeatCall, home: Path, job: dict[str, Any]) -> str | None:
    """A job this driver already asked: ``asked_firm:<code>`` while it still waits on the firm, or None
    to run it (not asked, or its example arrived and the question was answered)."""
    waiting = open_wait(home, str(job["job_id"]))
    marks = home / "asked.json"
    if waiting is None or not marks.exists():
        return None
    runner_job, wait_id, code, deadline = waiting
    if f"{code}:{wait_id}" not in json.loads(marks.read_text()) or time.time() >= deadline:
        return None  # not asked yet; or past its deadline, which only the runner's own tick ends
    if code != LIBRARY_QUESTION or not example_arrived(seat, job, home / "inputs"):
        return f"asked_firm:{code}"
    answer_wait(home, str(job["job_id"]), runner_job, wait_id)
    return None


def deliver(seat: SeatCall, job_id: str, receipts: dict[str, Any]) -> str:
    """End the seat's job and record the filed documents as its delivery, with the Operator's one reply."""
    files = [
        {"file_id": r["file_id"], "name": r["name"], "bytes": r["bytes"], "sha256": r["sha256"], "role": "draft"}
        for r in receipts.values()
    ]
    if not files:
        return "nothing_filed"
    stopped = seat("stop", {"job": job_id})
    if not stopped.get("ok"):
        return f"stop_{stopped.get('error')}"
    record = {"folder_id": next(iter(receipts.values()))["folder_id"], "files": files}
    dry = seat("deliver", {"job": job_id, "record": record, "confirm": None})
    if dry.get("error") == "already_delivered":
        return "delivered"
    if not dry.get("ok") or not dry.get("digest"):
        return f"deliver_{dry.get('error') or 'no_digest'}"
    live = seat("deliver", {"job": job_id, "record": record, "confirm": dry["digest"]})
    return "delivered" if live.get("ok") else f"deliver_{live.get('error')}"


def run_job(job_id: str, *, home_root: Path, seat: SeatCall, make_worker: Callable[[], Worker], cap_usd: float) -> str:
    """One seat job, start to finish or to the ending a person must see. Returns the ending code."""
    home = home_root / job_id
    home.mkdir(parents=True, exist_ok=True)
    marker = home / "delivered.json"
    if marker.exists():
        return "already_delivered"
    got = seat("envelope", {"job": job_id})
    if not got.get("ok"):
        return f"envelope_{got.get('error')}"
    job = got["job"]
    if job.get("job_id") != job_id:
        return "envelope_mismatch"
    kind = KIND_OF.get(str(job.get("document_class")))
    if kind is None:
        return "kind_not_built"
    waiting = picked_up(seat, home, job)
    if waiting is not None:
        return waiting  # still waiting on the firm: the library was read, and nothing else
    laid = lay_out(seat, job, home / "inputs")
    if not laid["ok"]:
        return "inputs_not_pulled"
    matter = str(job.get("matter_number") or job["matter_id"])
    doorway = SeatDoorway(seat=seat, matter=matter, matter_id=str(job["matter_id"]), folders=laid["folders"], home=home)
    end = run_runner(home, kind, job, doorway, make_worker(), cap_usd)
    if end.startswith("needs_firm:"):
        return ask_firm(seat, home, job, kind)
    if end != "finished":
        return end
    result = deliver(seat, job_id, doorway._held())
    if result == "delivered":
        marker.write_text(json.dumps({"job": job_id, "at": time.time()}))
    return result


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="python -m workrunner_adapters.seat_job")
    ap.add_argument("job_id")
    ap.add_argument("--seat-app", required=True)
    ap.add_argument("--repo", required=True, help="this workspace's checkout")
    ap.add_argument("--home", required=True, help="where each job's inputs and runner state are kept")
    ap.add_argument("--cap-usd", type=float, default=DEFAULT_CAP_USD)
    return ap


def main(argv: list[str] | None = None) -> int:
    from workrunner_adapters.seat_calls import RealSeat
    from workrunner_adapters.worker_cli import walled

    args = build_parser().parse_args(argv if argv is not None else sys.argv[1:])
    seat = RealSeat(args.seat_app, Path(args.repo), log=lambda line: print(line, file=sys.stderr))
    end = run_job(args.job_id, home_root=Path(args.home), seat=seat, make_worker=walled, cap_usd=args.cap_usd)
    print(f"WORKRUNNER_END {args.job_id} {end}")
    return 0 if end in ("delivered", "already_delivered") else 1


if __name__ == "__main__":
    raise SystemExit(main())
