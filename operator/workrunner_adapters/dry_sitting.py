"""A DRY SITTING: the real seat driver's own sitting against the real seat, with no seat write of any kind.

    python -m workrunner_adapters.seat_job <job_id> --dry --seat-app hermes-<slug> --repo <checkout>
        --out <dir> [--worker stub|subscription|walled] [--answers-from <job home>] [--cap-usd N]
    python -m workrunner_adapters.seat_job --dry --matter <matter id> --matter-number <number>
        --client "<First Last>" --birth-date <YYYY-MM-DD> --ask-file <path> [--revise --chronology-file-id <id>]
        --seat-app hermes-<slug> --repo <checkout> --out <dir> [--worker stub|subscription|walled]
    python -m workrunner_adapters.seat_job --dry --negotiation --held [<job_id>]
        --seat-app hermes-<slug> --repo <checkout> --out <dir> [--worker stub|subscription|walled]
    python -m workrunner_adapters.seat_job --dry --negotiation --files <id,id,...>
        --seat-app hermes-<slug> --repo <checkout> --out <dir> [--worker stub|subscription|walled]

The same code a real sitting runs (seat_job ``run_job``, seat_chron_job ``run_chron``): the envelope read
from the seat (a job's queue file, or the envelope its job dir still keeps), or built from the matter and
the request words given; the client record and its other names, the limits and the allowance, the matter
pulled into the workspace and its records laid out, the real kind through the real runner with the worker
chosen. Practice and the real path meet here: the only difference is ``DrySeat``.

``DrySeat`` is the one switch every seat call goes through. A read (READ_OPS) goes to the real seat. Every
other op is a write, and never reaches the seat: it is logged as the exact command line it would have sent
(``<out>/seat-writes.log``) and answered in its success shape. A filing is copied into ``<out>/filed/``
with the id, size and sha256 a read-back would give; the delivery record is written to
``<out>/record.json`` and checked by the recorder's own code here (deliver_by_smd ``parse_record``,
``record_digest``): a record it would refuse ends the sitting ``deliver_refused_locally`` with the reason in
``<out>/record-refused.txt``. ``<out>/score.json`` is rehearse_job's score (case_folder.py ``score``).

``--approved-pages N`` gives the job's approved overage pages in place of the seat's read of them (a seat
released before ``workspace_job approved`` cannot answer it): passed to the kind as the seat's would be, and
recorded as ``approved_pages_supplied`` in ``dry-sitting.json`` and ``dry-manifest.json``. Without it, a
seat that cannot answer is read through the approval file itself. Each such fallback is a line of
``<out>/dry-fallbacks.log``. The finish (finish_from.py) always reads the seat's own approval again.

``--negotiation --held`` runs the negotiation watch's hold-and-check over the seat's held documents
(negotiation_check.py): the held set read as ids alone, then the real slot's code a slot of whole matters at
a time, each slot planning only its own documents, the seat writer deciding in its own dry run
(``enter_by_workspace --dry-run`` writes nothing, so it is passed through as a read), nothing entered or
emailed. ``--negotiation --files <id,...>`` is the capped rehearsal: exactly those documents (at most one
slot's worth), with no held set and no job home, through the same slot.

A DEMAND the seat still keeps (``<job_id>``, its queued envelope or its job dir's copy) is driven the same way
(demand_sitting.py): the seat's inputs and the lane's own pull read, the lay-out and the kind run, every
filing copied into ``<out>/filed/``, and the recorder's ``--filed`` list kept as ``<out>/record.json``.

A RECORDS REQUEST the seat still keeps is driven the same way (records_sitting.py): the seat's plan and the
matter's files read, the kind run, and the staged record kept as ``<out>/record.json``. The seat writer's dry
run (``send_by_workspace --dry-run`` writes nothing) is passed through as a read; its confirm is never sent.

A LITIGATION job the seat still keeps (the status list and its reports) is driven by its own sitting
(litigation_sitting.py), whose job runs in a CHILD process with its own seat and model client: the child is given
the dry seat backend (``JOBS_SEAT=dry``: reads to the real seat, every write logged here and each workbook kept in
``<out>/filed/`` and read back from there) and, on the stub worker, the stub model client
(``JOBS_MODEL_CLIENT=stub``: nothing called), and it runs in this sitting's scratch only: the lane's data copied
from ``--litigation-data-from`` (default ``~/workrunner/litigation-data``, read, never written) and the saved reads
of ``--answers-from`` laid in its job dir (litigation_dry.py). The seat's reads of a job never taken are ``--dry``
reads (jobs/litigation/workspace_job.py). Its verdict is kept as ``<out>/litigation-verdict.json``; the take, the
progress notes and the delivery are logged, never sent.

``--worker stub`` (the default) makes no paid call of any kind (stub_worker.py): every agent session, direct
model call and batch round is answered from the job's own saved answers (``--answers-from <job home>``, default
``~/workrunner/<job>`` when it exists), else with a reply that says nothing, which the step's own checks accept or
reject on their own; every path to a real model raises for the length of the sitting. What it served and stubbed
is ``stub`` in ``dry-sitting.json``. ``subscription`` runs the agent as a rehearsal does (worker_cli
``CliWorker``); ``walled`` is the real sitting's walled agent. Both are refused wherever a model run would
bill a client's key (paid_guard.py: the tool secrets file, the workspace marker or the walled wrapper says so),
as on every client workspace, where every agent run is on the firm's key (#4548).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shlex
import shutil
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from workrunner.core import spend, store
from workrunner_adapters import chron_records
from workrunner_adapters.names import fit_name
from workrunner_adapters.seat_calls import SeatCall
from workrunner_adapters.seat_chron import chron_argv
from workrunner_adapters.seat_demand import DEMAND_READS, deliver_argv, demand_argv
from workrunner_adapters.seat_kept import KEPT_READS, RECORD_READS
from workrunner_adapters.seat_matter_record import MATTER_RECORD_READS
from workrunner_adapters.seat_litigation import LITIGATION_DRY_READS, LITIGATION_OPS, LITIGATION_READS, litigation_argv
from workrunner_adapters.seat_negotiation import NEGOTIATION_READS, enter_argv, negotiation_argv
from workrunner_adapters.seat_order import ORDER_READS
from workrunner_adapters.seat_records import RECORDS_READS, records_argv, send_argv

#: The ops that only read the seat: passed through. Every other op is a write and never sent.
READ_OPS = frozenset(
    {"envelope", "chron_envelope", "chron_facts", "chron_approved", "chron_approval_file", "client_names",
     "matter_listing", "pull_matter", "pull_files", "library", "rules", "read_sha", "matter_attorney", "voice",
     "lead_attorney", "kept_envelope"}
) | NEGOTIATION_READS | DEMAND_READS | RECORDS_READS | ORDER_READS | LITIGATION_READS | KEPT_READS | RECORD_READS | MATTER_RECORD_READS  # fmt: skip
#: The envelope reads of every queue: a job-dir copy is read in their place only in a dry sitting.
ENVELOPE_OPS = frozenset({"envelope", "chron_envelope", "demand_envelope", "records_envelope", "negotiation_envelope",
                          "litigation_envelope"})  # fmt: skip
#: The reads of a job this sitting never takes, made as the dry sitting's (``--dry`` on the seat: any job the
#: lane's ledger holds, whatever its state, read only): a past request replayed is never a waiting one.
DRY_READS = LITIGATION_DRY_READS | frozenset({"demand_inputs", "negotiation_plan", "records_plan"})
#: Why a record was not checked by the recorder's code in this process (written to record-check.txt).
NOT_CHECKED: list[str] = []
#: A synthetic job (built from --matter): no row on the seat to read an approval of.
SYNTHETIC = "dry-sitting"
#: A litigation job's verdict as its dry sitting would have handed it to the lane's report on the seat.
LITIGATION_VERDICT = "litigation-verdict.json"


class DrySeat:
    """The real seat for reads; every write logged as the command it would send and answered as done."""

    def __init__(
        self, inner: SeatCall, out: Path, layout: dict[str, str] | None = None, approved_supplied: int | None = None
    ) -> None:
        self.inner, self.out = inner, out
        #: ``--approved-pages``: the approved pages given here, in place of the seat's read of them.
        self.approved_supplied = approved_supplied
        self.layout = layout or getattr(inner, "layout", None) or {"JOBS_PYTHON": "<JOBS_PYTHON>"}
        self.writes: list[str] = []
        #: A negotiation hold-and-check's current slot: the documents it plans, in place of a slot's cursor,
        #: and the outcomes the seat writer's dry run decided for it.
        self.negotiation_files: list[str] | None = None
        self.negotiation_outcomes: list[dict[str, Any]] | None = None
        self.filed = 0
        #: What a finish (finish_from.py) files and checks: each filing in order, the matter's listing as it
        #: was just before the pull, and the bytes each delivered file was read at.
        self.filings: list[dict[str, Any]] = []
        self.last_listing: list[dict[str, Any]] = []
        self.listing_at_pull: list[dict[str, Any]] | None = None
        self.read_shas: dict[str, str] = {}
        #: A document job's envelope as the seat answered it (a chronology keeps its own in the job home).
        self.envelope_seen: dict[str, Any] | None = None
        #: The pages a standing approval would have covered (``chron_approve_standing``, answered as done).
        self.standing = 0
        #: Called with the record when the delivery would be confirmed (the score is taken then).
        self.on_record: Callable[[dict[str, Any]], None] | None = None
        #: A litigation job's child (litigation_dry.py): its model door (``stub`` on the stub worker, else the
        #: root wrapper's), the past run whose saved reads it is served, the lane's data it copies, and what its
        #: scratch was laid with.
        self.child_model = "stub"
        self.answers_from: Path | None = None
        self.litigation_data_from: Path | None = None
        self.litigation_scratch: dict[str, Any] | None = None
        #: Whether an envelope came from a job dir's copy (a job not waiting when this ran: never finishable).
        self.read_kept = False
        #: Each seat read that did not answer ok: its op and its fixed code.
        self.refusals: list[dict[str, str]] = []
        out.mkdir(parents=True, exist_ok=True)

    @property
    def probe(self) -> str:
        """The seat probe of the real seat underneath (a child job reads the seat through it)."""
        return str(getattr(self.inner, "probe", "") or "")

    def child_doors(self) -> dict[str, str]:
        """A child job's seat and model doors: the dry seat backend, and no model on the stub worker."""
        from workrunner_adapters import litigation_dry

        return litigation_dry.child_doors(self.out, self.child_model)

    def prepare_litigation(self, home: Path) -> None:
        """A litigation job's scratch, under this sitting's out folder only (litigation_dry.py)."""
        from workrunner_adapters import litigation_dry

        self.litigation_scratch = litigation_dry.lay_scratch(
            home, self.out, self.litigation_data_from, self.answers_from
        )

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op == "negotiation_enter" and args.get("confirm") is None:
            return self._negotiation_dry_run(args)
        if op == "records_send" and args.get("confirm") is None:
            return self._records_dry_run(args)
        if op in READ_OPS:
            if op == "negotiation_plan" and self.negotiation_files is not None:
                args = {**args, "files": self.negotiation_files}
            if op == "chron_approved" and str(args.get("job")).startswith(SYNTHETIC):
                return {"ok": True, "approved_pages": self.standing}
            if op == "chron_approved":
                return self._approved(args)
            # A job this sitting never takes: read as the dry sitting's (--dry). A hold-and-check's plan reads no job.
            if op in DRY_READS and args.get("files") is None and not args.get("held"):
                args = {**args, "dry": True}
            got = self.inner(op, args)
            if op in ENVELOPE_OPS and got.get("error") == "not_queued":
                # A dry read only: the copy a job's dir keeps once the seat claimed it (a past request replayed).
                # A real sitting's and a finish's envelope stay the queue's alone (review of #4608), and the
                # manifest says the job was not waiting when this ran (``waiting_at_dry``): never finished.
                kept = self.inner("kept_envelope", {"job": args.get("job"), "envelope_op": op})
                if kept.get("ok") and isinstance(kept.get("job"), dict):
                    got, self.read_kept = kept, True
            if not got.get("ok") and got.get("error"):
                # A seat read that refused, by its op and its fixed code (seat_take ``refusal_code``).
                self.refusals.append({"op": op, "error": str(got["error"])})
            if op == "matter_listing" and got.get("ok"):
                self.last_listing = list(got.get("files") or [])
            if op == "pull_matter":
                self.listing_at_pull = list(self.last_listing)
            if op == "pull_files" and got.get("ok"):
                self.read_shas.update(got.get("sha256") or {})
            if op == "envelope" and got.get("ok"):
                self.envelope_seen = dict(got["job"])
            return got
        line = self.would_send(op, args)
        self.writes.append(line)
        with (self.out / "seat-writes.log").open("a", encoding="utf-8") as log:
            log.write(line + "\n")
        handler = getattr(self, f"dry_{op}", None)
        return handler(**args) if handler else {"ok": True, "dry": True, "digest": "dry"}

    def dry_chron_approve_standing(self, job: str, need: int, pages: int, left: int) -> dict[str, Any]:
        """The setting's approval, logged as the command it would send; the pages it covers read back after."""
        self.standing = max(self.standing, int(need))
        return {"ok": True, "dry": True}

    def _approved(self, args: dict[str, Any]) -> dict[str, Any]:
        got = self._approved_read(args)
        if got.get("ok") and self.standing:
            return {**got, "approved_pages": max(int(got["approved_pages"]), self.standing)}
        return got

    def _approved_read(self, args: dict[str, Any]) -> dict[str, Any]:
        """The job's approved pages: as supplied (``--approved-pages``, no seat call); else the seat's
        ``workspace_job approved``; else, on a seat released before that command, the approval file itself."""
        if self.approved_supplied is not None:
            self.fallback(
                f"approved pages {self.approved_supplied}: supplied (--approved-pages), not read from the seat"
            )
            return {"ok": True, "approved_pages": self.approved_supplied}
        got = self.inner("chron_approved", args)
        if got.get("ok"):
            return got
        self.fallback(f"approved pages: workspace_job approved failed ({got.get('error')}); read the approval file")
        return self.inner("chron_approval_file", {"job": args["job"]})

    def fallback(self, line: str) -> None:
        with (self.out / "dry-fallbacks.log").open("a", encoding="utf-8") as log:
            log.write(line + "\n")

    # -- what it would have sent ----------------------------------------------------------------------

    def would_send(self, op: str, args: dict[str, Any]) -> str:
        job = str(args.get("job") or "")
        verbs = {f"chron_{op}": words for op, words in take_verbs(args).items()}
        verbs["chron_hold_allowance"] = ["hold-allowance", *(str(args.get(k)) for k in ("pages", "left", "over"))]
        verbs["chron_approve_standing"] = ["approve-standing", *(str(args.get(k)) for k in ("need", "pages", "left"))]
        if op in verbs:
            verb, *rest = verbs[op]
            return shlex.join(chron_argv(self.layout, verb, job, *rest))
        for prefix, argv_of in (
            ("negotiation_", negotiation_argv),
            ("demand_", demand_argv),
            ("records_", records_argv),
            (LITIGATION_OPS, litigation_argv),
        ):
            if op.startswith(prefix) and op.removeprefix(prefix) in take_verbs(args):
                verb, *rest = take_verbs(args)[op.removeprefix(prefix)]
                return shlex.join(argv_of(self.layout, verb, job, *rest))
        if op == "demand_deliver":
            return shlex.join(deliver_argv(self.layout, job, list(args["filed"]), args.get("confirm")))
        if op == "litigation_allowance":
            return shlex.join(litigation_argv(self.layout, "allowance", job))
        if op == "litigation_deliver":
            return shlex.join(litigation_argv(self.layout, "deliver", job, str(self.out / LITIGATION_VERDICT)))
        if op == "records_send":
            record = str(self.out / "record.json")
            return shlex.join(send_argv(self.layout, job, record, args.get("confirm"), args.get("plan")))
        if op == "negotiation_enter":
            record = str(self.out / "negotiation" / f"{job}.json")
            return shlex.join(enter_argv(self.layout, job, record, args.get("confirm"), args.get("plan")))
        if op == "chron_deliver":
            argv = [
                self.layout["JOBS_PYTHON"],
                "-m",
                "jobs.medchron.deliver_by_smd",
                job,
                str(self.out / "record.json"),
            ]
            argv += ["--by", "workrunner", "--notify", *(["--update"] if args.get("update") else [])]
            return shlex.join(argv + (["--confirm", str(args["confirm"])] if args.get("confirm") else ["--dry-run"]))
        if op == "measures":  # a job's limits and measurements on its seat row (seat_calls ``op_measures``)
            argv = [self.layout["JOBS_PYTHON"], "-m", "jobs.job_measures", str(args["lane"]), job]
            argv += ["--limits", json.dumps(args["limits"], sort_keys=True)]
            if args.get("measures"):
                argv += ["--measures", json.dumps(args["measures"], sort_keys=True)]
            return shlex.join(argv)
        if op == "file":
            return (
                f"file {shlex.quote(str(args['name']))} on matter {args['matter_id']} into folder "
                f"{args.get('folder_id') or shlex.quote(str(args.get('folder_name') or ''))} (connector add_file)"
            )
        if op == "file_version":
            return f"file a new version of {args['file_id']} on matter {args['matter_id']} (connector add_file_version)"
        return f"{op} {shlex.quote(json.dumps(args, sort_keys=True, default=str))}"

    # -- writes answered as done ----------------------------------------------------------------------

    def _keep(self, path: str, name: str, filing: dict[str, Any]) -> tuple[int, str]:
        folder = self.out / "filed"
        folder.mkdir(parents=True, exist_ok=True)
        data = Path(path).read_bytes()
        kept = fit_name(folder, Path(name).name)
        shutil.copyfile(path, kept)
        self.filed += 1
        sha = hashlib.sha256(data).hexdigest()
        self.filings.append({**filing, "name": Path(name).name, "kept": kept.name, "bytes": len(data), "sha256": sha})
        return len(data), sha

    def dry_file(self, matter_id: str, folder_id: str, folder_name: str, name: str, path: str) -> dict[str, Any]:
        file_id = f"dry-file-{self.filed + 1}"
        size, sha = self._keep(path, name, {"kind": "new", "folder_name": folder_name, "dry_file_id": file_id})
        return {"ok": True, "folder_id": folder_id or "dry-folder", "file_id": file_id,
                "name": name, "bytes": size, "sha256": sha}  # fmt: skip

    def dry_file_version(self, matter_id: str, file_id: str, base_sha256: str, path: str) -> dict[str, Any]:
        filing = {"kind": "version", "file_id": file_id, "base_sha256": base_sha256, "dry_file_id": file_id}
        size, sha = self._keep(path, Path(path).name, filing)
        return {"ok": True, "folder_id": "dry-delivered-folder", "file_id": file_id, "name": Path(path).name,
                "bytes": size, "sha256": sha}  # fmt: skip

    def dry_deliver(self, job: str, record: dict[str, Any], confirm: str | None, notify: bool = True) -> dict[str, Any]:
        """A document job's delivery (jobs.drafting.deliver_by_smd): its record kept, answered as recorded. Whether
        it would arm the delivery email (``notify``) is in the logged write (``would_send``)."""
        (self.out / "record.json").write_text(json.dumps(record, indent=1, sort_keys=True), encoding="utf-8")
        return {"ok": True, "digest": "dry"} if confirm is None else {"ok": True}

    def dry_ask(self, job: str, request_ref: str, text: str, approved_by: str, confirm: str | None) -> dict[str, Any]:
        """A note in the request's thread (seat_calls ``op_ask``): logged as it would go, answered as sent."""
        return {"ok": True, "digest": "dry"} if confirm is None else {"ok": True, "asked": "sent", "dry": True}

    def dry_demand_deliver(self, job: str, filed: list[list[str]], confirm: str | None) -> dict[str, Any]:
        """A demand's delivery (jobs.demand.deliver_by_smd --by workrunner): each filing by id and role kept as
        its record, answered as recorded; the score is taken at the confirm."""
        record = {"job": job, "filed": [list(f) for f in filed]}
        (self.out / "record.json").write_text(json.dumps(record, indent=1, sort_keys=True), encoding="utf-8")
        if confirm is not None and self.on_record is not None:
            self.on_record(record)
        return {"ok": True, "digest": "dry"} if confirm is None else {"ok": True}

    def dry_chron_deliver(self, job: str, record: dict[str, Any], update: bool, confirm: str | None) -> dict[str, Any]:
        (self.out / "record.json").write_text(json.dumps(record, indent=1, sort_keys=True), encoding="utf-8")
        refused, digest = recorder_check(job, record, update)
        if refused:
            (self.out / "record-refused.txt").write_text(refused + "\n", encoding="utf-8")
            return {"ok": False, "error": "refused_locally"}  # the sitting ends deliver_refused_locally
        if confirm is None:
            return {"ok": True, "digest": digest}
        if self.on_record is not None:
            self.on_record(record)
        return {"ok": True}

    def dry_litigation_allowance(self, job: str) -> dict[str, Any]:
        """The cycle's list allowance stops the list (the seat's inputs said so): recorded as held, never sent."""
        return {"ok": True, "job_id": job, "held": "held", "dry": True}

    def dry_litigation_deliver(self, job: str, verdict: dict[str, Any]) -> dict[str, Any]:
        """The child's verdict handed to the lane's own report on the seat: kept as ``<out>/litigation-verdict.json``
        and answered as the report records it (jobs/litigation/workspace_job.py ``deliver``), never sent."""
        (self.out / LITIGATION_VERDICT).write_text(json.dumps(verdict, indent=1, sort_keys=True), encoding="utf-8")
        return {"ok": True, "job_id": job, "state": str(verdict.get("verdict") or ""), "dry": True}

    def _records_dry_run(self, args: dict[str, Any]) -> dict[str, Any]:
        """The records writer's dry run, passed through (it writes nothing on the seat), its record kept."""
        (self.out / "record.json").write_text(json.dumps(args["record"], indent=1, sort_keys=True), encoding="utf-8")
        return self.inner("records_send", args)

    def dry_records_send(
        self, job: str, record: dict[str, Any], confirm: str | None, plan: str | None = None
    ) -> dict[str, Any]:
        """The records writer's confirm, never sent: answered as sent; the score is taken here."""
        if self.on_record is not None:
            self.on_record(record)
        return {"ok": True}

    def _negotiation_dry_run(self, args: dict[str, Any]) -> dict[str, Any]:
        """The seat writer's dry run, passed through (it writes nothing on the seat): the staged record kept
        (``negotiation/<job>.json``) and the outcomes it decided kept for the hold-and-check."""
        folder = self.out / "negotiation"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{args['job']}.json").write_text(
            json.dumps(args["record"], indent=1, sort_keys=True), encoding="utf-8"
        )
        got = self.inner("negotiation_enter", args)
        outcomes = got.get("outcomes")
        self.negotiation_outcomes = list(outcomes) if isinstance(outcomes, list) else None
        return got


def cents(args: dict[str, Any]) -> list[str]:
    return [] if args.get("cents") is None else ["--cents", str(args["cents"])]


def take_verbs(args: dict[str, Any]) -> dict[str, list[str]]:
    """Every lane's take ops (``<lane>_<op>``) as the words of its command line (seat_take ``take_argv``)."""
    return {
        "take": ["take"],
        "progress": ["progress", str(args.get("marker")), *cents(args)],
        "release": ["release"],
        "end": ["end", "could-not", str(args.get("code")), *cents(args)],
    }


def recorder_check(job: str, record: dict[str, Any], update: bool) -> tuple[str, str]:
    """(why the seat's recorder would refuse the record, or "", its digest) by the recorder's own code.

    The workspace runs the driver in the jobs venv, which holds it. Where it cannot be loaded (a test run
    without the jobs runner's dependencies) the record is not checked, a digest of it stands in, and
    ``record-check.txt`` in the out folder says so: never a refusal made up here."""
    try:
        from jobs.hand_delivery import Refused  # pyright: ignore[reportMissingImports] - the jobs runner
        from jobs.medchron import deliver_by_smd as r  # pyright: ignore[reportMissingImports] - the jobs runner
    except ImportError as exc:
        NOT_CHECKED.append(f"the recorder's code could not be loaded here ({type(exc).__name__}): not checked")
        return "", hashlib.sha256(json.dumps(record, sort_keys=True).encode()).hexdigest()[:16]
    try:
        fields = r.parse_record(record, workrunner=True)
    except Refused as exc:
        return str(exc), ""
    digest = r.record_digest(job, fields, update=update, notify=True, by=r.WORKRUNNER, read=r._page_numbers(record))
    return "", str(digest)


# -- the score --------------------------------------------------------------------------------------


def write_score(home: Path, out: Path, started: float) -> dict[str, Any]:
    """rehearse_job's score (case_folder.py ``score``) of the sitting's first client, from its runner state."""
    from workrunner_adapters import case_folder

    records = home / "inputs" / "records"
    dbs = sorted((home / "state").glob("*/state.db"))
    if not dbs or not (records / chron_records.MANIFEST).is_file():
        return {}
    st = store.Store(dbs[0])
    try:
        row = st.conn.execute("SELECT id FROM jobs ORDER BY id LIMIT 1").fetchone()
        if row is None:
            return {}
        job_id = int(row[0])
        manifest = json.loads((records / chron_records.MANIFEST).read_text(encoding="utf-8"))
        line = case_folder.score(
            records, case_folder._results(st.conn, job_id), chron_records.counts_of(manifest),
            spend.spend_of(st.conn, job_id), time.monotonic() - started,
        )  # fmt: skip
    finally:
        st.conn.close()
    (out / "score.json").write_text(json.dumps(line, indent=1, sort_keys=True), encoding="utf-8")
    return line


# -- the command ------------------------------------------------------------------------------------


def synthetic_envelope(a: argparse.Namespace) -> dict[str, Any]:
    """An envelope from the matter and the client given, in the broker's shape (medchron_ledger
    ``validate_envelope``): for a past request whose envelope the seat no longer keeps."""
    name = " ".join(str(a.client).split())
    surname = name.split()[-1]
    y, m, d = str(a.birth_date).split("-")
    unit = {"unit": surname.lower(), "client_name": name, "surname": surname, "name_token": surname}
    env: dict[str, Any] = {"matter": {"id": a.matter, "number": a.matter_number, "title": ""}}
    env["units"] = [{**unit, "dob": f"{m}/{d}/{y}"}]
    if a.revise:
        env["update"] = {
            "into": "delivered_chronology",
            **({"chronology_file_id": a.chronology_file_id} if a.chronology_file_id else {}),
        }
    return env


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="python -m workrunner_adapters.seat_job --dry")
    ap.add_argument("job_id", nargs="?", default=None, help="a chronology job the seat still keeps an envelope of")
    ap.add_argument("--dry", action="store_true", required=True)
    ap.add_argument("--seat-app", required=True)
    ap.add_argument("--repo", required=True, help="this workspace's checkout")
    ap.add_argument("--out", required=True, help="an empty folder: the sitting's home, what would be filed, the score")
    ap.add_argument("--worker", choices=("stub", "subscription", "walled"), default="stub")
    ap.add_argument("--answers-from", default=None, help="stub: the job home whose saved answers are served")
    ap.add_argument(
        "--litigation-data-from", default=None,
        help="a litigation job: the lane's data copied into the sitting's scratch (default ~/workrunner/litigation-data)",
    )  # fmt: skip
    ap.add_argument(
        "--batch-window-elapsed", default=None, metavar="all|STAGE,...",
        help="stub: the batch rounds of these stages (the firm's names, or all) run out of window, so each step "
        "asks their calls directly (the fallback-to-direct path)",
    )  # fmt: skip
    ap.add_argument("--cap-usd", type=float, default=450.0)
    ap.add_argument(
        "--fallback-answers", action="store_true",
        help="stub only: a call or firm question with no saved answer gets a generic answer of its declared shape, "
        "counted, and the run is never a quality pass (readiness_fallback.py)",
    )  # fmt: skip
    for flag in ("--matter", "--matter-number", "--client", "--birth-date", "--ask-file", "--chronology-file-id"):
        ap.add_argument(flag, default=None)
    ap.add_argument("--revise", action="store_true")
    ap.add_argument("--negotiation", action="store_true", help="the negotiation watch (negotiation_check.py)")
    ap.add_argument("--held", action="store_true", help="with --negotiation: a hold-and-check of the held documents")
    ap.add_argument(
        "--files", default=None, help="with --negotiation: a capped rehearsal of exactly these file ids, comma-joined"
    )
    ap.add_argument(
        "--approved-pages", type=int, default=None,
        help="a job's approved overage pages, given in place of the seat's read (a dry sitting only)",
    )  # fmt: skip
    return ap


def run(a: argparse.Namespace, seat: SeatCall, make_worker: Callable[[], Any], tools: Any = None) -> dict[str, Any]:
    """One dry sitting. Returns {"ending", "writes", "score"}; writes nothing to the seat."""
    from workrunner_adapters import seat_chron_job, seat_job

    refuse_fallback_off_stub(a)
    started = time.monotonic()
    out = Path(a.out)
    supplied = getattr(a, "approved_pages", None)
    dry = DrySeat(seat, out, approved_supplied=supplied)
    litigation_doors(a, dry)
    if getattr(a, "negotiation", False):
        return negotiation_run(a, dry, out, make_worker)
    job_id = str(a.job_id or f"{SYNTHETIC}-{a.matter}")
    home = out / "home" / job_id
    score: dict[str, Any] = {}
    dry.on_record = lambda _record: score.update(write_score(home, out, started))
    if a.ask_file:  # the request's words as given (the seat's index keeps them a limited time)
        given_words(dry, Path(a.ask_file).read_text(encoding="utf-8"))
    if a.job_id is None:
        if not all((a.matter, a.matter_number, a.client, a.birth_date, a.ask_file)):
            raise SystemExit("without a job id: --matter, --matter-number, --client, --birth-date and --ask-file")
        env = synthetic_envelope(a)
        ending = seat_chron_job.run_chron(
            job_id, home=home, seat=dry, make_worker=make_worker, envelope=env, tools=tools
        )
    else:
        ending = seat_job.run_job(job_id, home_root=out / "home", seat=dry, make_worker=make_worker, cap_usd=a.cap_usd)
    if not score:
        score = write_score(home, out, started)
    if NOT_CHECKED:
        (out / "record-check.txt").write_text(NOT_CHECKED[-1] + "\n", encoding="utf-8")
        NOT_CHECKED.clear()
    if a.job_id is not None and str(ending).startswith("delivered"):
        write_manifest(out, job_id, home, dry, replay=bool(getattr(a, "replay", False)))
    line = {"ending": ending, "writes": len(dry.writes), "filed": dry.filed, "score": score}
    if dry.litigation_scratch is not None:
        child = line["child_job"] = litigation_line(out, dry)  # the litigation child's own counts
        line["filed"] += int(child["child_filed"])
    if supplied is not None:
        line["approved_pages_supplied"] = supplied
    if dry.refusals:
        line["seat_refusals"] = dry.refusals
    (out / "dry-sitting.json").write_text(json.dumps(line, indent=1, sort_keys=True), encoding="utf-8")
    return line


def negotiation_run(a: argparse.Namespace, dry: DrySeat, out: Path, make_worker: Callable[[], Any]) -> dict[str, Any]:
    """The negotiation watch's hold-and-check (negotiation_check.py): the held set, or exactly ``--files``."""
    from workrunner_adapters import negotiation_check

    given = getattr(a, "files", None)
    if bool(a.held) == (given is not None):
        raise SystemExit("--negotiation needs one of --held (the seat's held documents) or --files <id,...>")
    files = None if given is None else [x for x in str(given).split(",") if x.strip()]
    check = negotiation_check.hold_and_check(dry, out, make_worker, a.cap_usd, a.job_id, files)
    ok = all(s["ending"] == "delivered" for s in check["slots"])
    line = {"ending": "delivered" if ok else "not_all_delivered", "writes": len(dry.writes), "check": check}
    (out / "dry-sitting.json").write_text(json.dumps(line, indent=1, sort_keys=True), encoding="utf-8")
    return line


def given_words(dry: DrySeat, ask: str) -> None:
    """The request's words as given, in place of the seat's index (which keeps them a limited time)."""
    inner = dry.inner

    def with_words(op: str, args: dict[str, Any]) -> dict[str, Any]:
        got = inner(op, args)
        return {**got, "request_text": ask} if op == "chron_facts" and got.get("ok") else got

    dry.inner = with_words


def write_manifest(out: Path, job_id: str, home: Path, dry: DrySeat, *, replay: bool) -> None:
    """The finish's manifest of a delivered dry run, marked: every dry manifest says it is one and whether its job
    was waiting when it ran (its envelope the queue's), a readiness replay's says so too. finish_from files only
    a waiting job's checked dry run (review of #4608)."""
    if (home / "envelope.json").is_file():
        write_finish_manifest(out, job_id, home, dry)
    elif dry.envelope_seen is not None:
        write_document_manifest(out, job_id, dry)
    if not (out / FINISH).is_file():
        return
    marked = {
        **json.loads((out / FINISH).read_text(encoding="utf-8")),
        "dry": True,
        "waiting_at_dry": not dry.read_kept,
    }
    if replay:
        marked["replay"] = True
    (out / FINISH).write_text(json.dumps(marked, indent=1, sort_keys=True), encoding="utf-8")


def litigation_doors(a: argparse.Namespace, dry: DrySeat) -> None:
    """What a litigation job's child is given in this sitting (litigation_dry.py): no model on the stub worker,
    the saved reads of the past run its answers come from, and the lane's data to copy into its scratch."""
    from workrunner_adapters import litigation_dry

    dry.child_model = "stub" if getattr(a, "worker", "stub") == "stub" else "wrapper"
    dry.answers_from = answers_home(a)
    given = getattr(a, "litigation_data_from", None)
    dry.litigation_data_from = Path(given) if given else litigation_dry.WORKSPACE_DATA


def litigation_line(out: Path, dry: DrySeat) -> dict[str, Any]:
    """A litigation job's sitting in counts: its scratch, the child's writes and filings, its verdict."""
    from jobs.dry_seat import FILINGS  # pyright: ignore[reportMissingImports] - the jobs runner

    filings = json.loads((out / FILINGS).read_text(encoding="utf-8")) if (out / FILINGS).is_file() else []
    verdict = out / LITIGATION_VERDICT
    got = json.loads(verdict.read_text(encoding="utf-8")) if verdict.is_file() else {}
    log = out / "seat-writes.log"
    lines = len(log.read_text(encoding="utf-8").splitlines()) if log.is_file() else 0
    return {**(dry.litigation_scratch or {}), "child_filed": len(filings), "child_writes": lines - len(dry.writes),
            "verdict": got.get("verdict"), "stage": got.get("stage")}  # fmt: skip


FINISH = "dry-manifest.json"


def write_finish_manifest(out: Path, job_id: str, home: Path, dry: DrySeat) -> None:
    """What ``--finish-from`` needs to file this dry run for real (finish_from.py), written only for a dry run of
    a real waiting job that reached its delivery: the job, its matter and request, every filing in order with
    its size and sha256, the record's sha256, and the matter's listing just before the pull."""
    env = json.loads((home / "envelope.json").read_text())
    keep = ("id", "name", "ext", "size", "folderId", "updated")
    manifest = {
        "job_id": job_id,
        "matter_id": str(env["matter"]["id"]),
        "request_ref": str(env.get("request_ref") or ""),
        "update": bool(env.get("update")),
        "clients": [str(u["client_name"]) for u in env["units"]],
        "filings": dry.filings,
        "record_sha256": hashlib.sha256((out / "record.json").read_bytes()).hexdigest(),
        "listing_at_pull": [{k: f.get(k) for k in keep} for f in dry.listing_at_pull or []],
        "read_shas": dry.read_shas,
    }
    if dry.approved_supplied is not None:
        # Supplied to this dry run, not read from the seat: the finish reads the seat's own approval again.
        manifest["approved_pages_supplied"] = dry.approved_supplied
    (out / FINISH).write_text(json.dumps(manifest, indent=1, sort_keys=True), encoding="utf-8")


def write_document_manifest(out: Path, job_id: str, dry: DrySeat) -> None:
    """The finish's manifest for a document job (a first draft or a revision, ``lane: drafting``): the job,
    its matter, request and class, its revision's delivered folder, every filing in order (a revision's new
    version with the bytes it was read at), and the record's sha256."""
    env = dry.envelope_seen or {}
    revise = env.get("revise") if isinstance(env.get("revise"), dict) else None
    manifest = {
        "lane": "drafting",
        "job_id": job_id,
        "matter_id": str(env.get("matter_id") or ""),
        "message_ref": str(env.get("message_ref") or ""),
        "document_class": str(env.get("document_class") or ""),
        "revise_folder_id": str((revise or {}).get("folder_id") or ""),
        "filings": dry.filings,
        "record_sha256": hashlib.sha256((out / "record.json").read_bytes()).hexdigest(),
    }
    (out / FINISH).write_text(json.dumps(manifest, indent=1, sort_keys=True), encoding="utf-8")


def main(argv: list[str]) -> int:
    if "--finish-from" in argv:  # file a checked dry run for real (finish_from.py)
        from workrunner_adapters import finish_from

        return finish_from.main(argv)
    from workrunner_adapters.seat_calls import RealSeat

    a = build_parser().parse_args(argv)
    out = Path(a.out)
    refuse_fallback_off_stub(a)
    if a.worker != "stub":
        from workrunner_adapters.paid_guard import refuse_on_client_key

        refuse_on_client_key(f"the dry sitting's --worker {a.worker}")
    seat = RealSeat(a.seat_app, Path(a.repo), log=lambda line: print(line, file=sys.stderr), scratch=out / "readback")
    line = run_with_worker(a, seat)
    print(json.dumps(line, sort_keys=True))
    return 0 if str(line["ending"]).startswith("delivered") else 1


def refuse_fallback_off_stub(a: argparse.Namespace) -> None:
    """Fallback answers exist only on the stub worker: with any other, refused before anything runs."""
    if getattr(a, "fallback_answers", False) and getattr(a, "worker", "stub") != "stub":
        raise SystemExit(f"--fallback-answers refused with --worker {a.worker}: fallbacks are the stub's alone")


def answers_home(a: argparse.Namespace) -> Path | None:
    """The job home whose saved answers a stub sitting serves: given, else the work runner's own for this job."""
    if getattr(a, "answers_from", None):
        return Path(a.answers_from)
    home = Path.home() / "workrunner" / str(a.job_id) if a.job_id else None
    return home if home is not None and home.is_dir() else None


def run_with_worker(a: argparse.Namespace, seat: SeatCall) -> dict[str, Any]:
    """One dry sitting on the worker named: the stub (no paid path open), or a real agent."""
    from workrunner_adapters import seat_job
    from workrunner_adapters.worker_cli import CliWorker, walled

    if a.worker == "stub":
        from workrunner_adapters.stub_worker import Answers, StubWorker, stub_paths

        answers = Answers(answers_home(a), batch_window_elapsed=getattr(a, "batch_window_elapsed", None),
                          fallback=bool(getattr(a, "fallback_answers", False)))  # fmt: skip
        with stub_paths(answers):
            line = run(a, seat, lambda: StubWorker(answers))
        line["stub"] = answers.report()
        (Path(a.out) / "dry-sitting.json").write_text(json.dumps(line, indent=1, sort_keys=True), encoding="utf-8")
        return line
    deadline = seat_job.STARTED + seat_job.WALL_S - seat_job.DELIVER_MARGIN_S

    def make() -> Any:
        return walled(deadline=deadline) if a.worker == "walled" else CliWorker(None, deadline=deadline)

    return run(a, seat, make)
