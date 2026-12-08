"""A DRY SITTING: the real seat driver's own sitting against the real seat, with no seat write of any kind.

    python -m workrunner_adapters.seat_job <job_id> --dry --seat-app hermes-<slug> --repo <checkout>
        --out <dir> [--worker subscription|walled] [--cap-usd N]
    python -m workrunner_adapters.seat_job --dry --matter <matter id> --matter-number <number>
        --client "<First Last>" --birth-date <YYYY-MM-DD> --ask-file <path> [--revise --chronology-file-id <id>]
        --seat-app hermes-<slug> --repo <checkout> --out <dir> [--worker subscription|walled]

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

``--worker subscription`` (the default here) runs the agent on the workspace's own subscription, as a
rehearsal does (worker_cli ``CliWorker``), so a dry sitting costs nothing metered; ``walled`` is the real
sitting's walled agent on the client's key.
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
from workrunner_adapters.seat_chron import CHRON
from workrunner_adapters.seat_records import RECORDS, SEND_MODULE
from workrunner_adapters.seat_take import take_argv

#: The ops that only read the seat: passed through. Every other op is a write and never sent.
READ_OPS = frozenset(
    {"envelope", "chron_envelope", "chron_facts", "chron_approved", "chron_approval_file", "client_names",
     "matter_listing", "pull_matter", "pull_files", "library", "rules", "read_sha",
     "records_envelope", "records_listing", "records_limits", "records_pull", "records_send_dry"}
)  # fmt: skip
#: Each lane's take, by the prefix of its seat ops (seat_take.py).
LANES = {"chron": CHRON, "records": RECORDS}
#: Why a record was not checked by the recorder's code in this process (written to record-check.txt).
NOT_CHECKED: list[str] = []
#: A synthetic job (built from --matter): no row on the seat to read an approval of.
SYNTHETIC = "dry-sitting"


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
        self.filed = 0
        #: What a finish (finish_from.py) files and checks: each filing in order, the matter's listing as it
        #: was just before the pull, and the bytes each delivered file was read at.
        self.filings: list[dict[str, Any]] = []
        self.last_listing: list[dict[str, Any]] = []
        self.listing_at_pull: list[dict[str, Any]] | None = None
        self.read_shas: dict[str, str] = {}
        #: A document job's envelope as the seat answered it (a chronology keeps its own in the job home).
        self.envelope_seen: dict[str, Any] | None = None
        #: Called with the record when the delivery would be confirmed (the score is taken then).
        self.on_record: Callable[[dict[str, Any]], None] | None = None
        out.mkdir(parents=True, exist_ok=True)

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op in READ_OPS:
            if op == "chron_approved" and str(args.get("job")).startswith(SYNTHETIC):
                return {"ok": True, "approved_pages": 0}
            if op == "chron_approved":
                return self._approved(args)
            got = self.inner(op, args)
            if op == "matter_listing" and got.get("ok"):
                self.last_listing = list(got.get("files") or [])
            if op == "pull_matter":
                self.listing_at_pull = list(self.last_listing)
            if op == "pull_files" and got.get("ok"):
                self.read_shas.update(got.get("sha256") or {})
            if op == "envelope" and got.get("ok"):
                self.envelope_seen = dict(got["job"])
            if op == "records_send_dry":
                self.keep_send(args["record"], got)
            return got
        line = self.would_send(op, args)
        self.writes.append(line)
        with (self.out / "seat-writes.log").open("a", encoding="utf-8") as log:
            log.write(line + "\n")
        handler = getattr(self, f"dry_{op}", None)
        return handler(**args) if handler else {"ok": True, "dry": True, "digest": "dry"}

    def _approved(self, args: dict[str, Any]) -> dict[str, Any]:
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

    def keep_send(self, record: dict[str, Any], got: dict[str, Any]) -> None:
        """A records job's send as the seat's own dry run answered it: the record, what would be sent, and the
        reply's words, in the out folder (the seat ran ``--dry-run`` only)."""
        (self.out / "record.json").write_text(json.dumps(record, indent=1, sort_keys=True), encoding="utf-8")
        (self.out / "send-dry-run.json").write_text(json.dumps(got, indent=1, sort_keys=True), encoding="utf-8")
        (self.out / "reply.txt").write_text(str(got.get("reply_text") or ""), encoding="utf-8")

    def would_send(self, op: str, args: dict[str, Any]) -> str:
        job = str(args.get("job") or "")
        verbs: dict[str, list[str]] = {
            "take": ["take"],
            "progress": ["progress", str(args.get("marker")), *cents(args)],
            "hold_allowance": ["hold-allowance", *(str(args.get(k)) for k in ("pages", "left", "over"))],
            "release": ["release"],
            "end": ["end", "could-not", str(args.get("code")), *cents(args)],
        }
        lane, _, verb_of = op.partition("_")
        if lane in LANES and verb_of in verbs:
            verb, *rest = verbs[verb_of]
            return shlex.join(take_argv(self.layout, LANES[lane], verb, job, *rest))
        if op == "records_send":
            argv = [self.layout["JOBS_PYTHON"], "-m", SEND_MODULE, job, str(self.out / "record.json")]
            sure = ["--confirm", str(args.get("confirm")), "--plan", str(args.get("plan"))]
            return shlex.join([*argv, "--by", "workrunner", *sure])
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

    def dry_deliver(self, job: str, record: dict[str, Any], confirm: str | None) -> dict[str, Any]:
        """A document job's delivery (jobs.drafting.deliver_by_smd): its record kept, answered as recorded."""
        (self.out / "record.json").write_text(json.dumps(record, indent=1, sort_keys=True), encoding="utf-8")
        return {"ok": True, "digest": "dry"} if confirm is None else {"ok": True}

    def dry_records_send(self, job: str, record: dict[str, Any], confirm: str, plan: str) -> dict[str, Any]:
        """A records job's send, confirmed: never sent (the dry run's answer is in the out folder)."""
        if self.on_record is not None:
            self.on_record(record)
        return {"ok": True}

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


def cents(args: dict[str, Any]) -> list[str]:
    return [] if args.get("cents") is None else ["--cents", str(args["cents"])]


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
    ap.add_argument("--worker", choices=("subscription", "walled"), default="subscription")
    ap.add_argument("--cap-usd", type=float, default=450.0)
    for flag in ("--matter", "--matter-number", "--client", "--birth-date", "--ask-file", "--chronology-file-id"):
        ap.add_argument(flag, default=None)
    ap.add_argument("--revise", action="store_true")
    ap.add_argument(
        "--approved-pages", type=int, default=None,
        help="a job's approved overage pages, given in place of the seat's read (a dry sitting only)",
    )  # fmt: skip
    return ap


def run(a: argparse.Namespace, seat: SeatCall, make_worker: Callable[[], Any], tools: Any = None) -> dict[str, Any]:
    """One dry sitting. Returns {"ending", "writes", "score"}; writes nothing to the seat."""
    from workrunner_adapters import seat_chron_job, seat_job, seat_records_job

    started = time.monotonic()
    out = Path(a.out)
    supplied = getattr(a, "approved_pages", None)
    dry = DrySeat(seat, out, approved_supplied=supplied)
    job_id = str(a.job_id or f"{SYNTHETIC}-{a.matter}")
    home = out / "home" / job_id
    score: dict[str, Any] = {}
    dry.on_record = lambda _record: score.update(write_score(home, out, started))
    if a.ask_file:  # the request's words as given (the seat's index keeps them a limited time)
        ask, inner = Path(a.ask_file).read_text(encoding="utf-8"), dry.inner

        def with_words(op: str, args: dict[str, Any]) -> dict[str, Any]:
            got = inner(op, args)
            return {**got, "request_text": ask} if op == "chron_facts" and got.get("ok") else got

        dry.inner = with_words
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
        if (home / "envelope.json").is_file():
            write_finish_manifest(out, job_id, home, dry)
        elif seat_records_job.is_records(home):
            write_records_manifest(out, job_id, home)
        elif dry.envelope_seen is not None:
            write_document_manifest(out, job_id, dry)
    line = {"ending": ending, "writes": len(dry.writes), "filed": dry.filed, "score": score}
    if supplied is not None:
        line["approved_pages_supplied"] = supplied
    (out / "dry-sitting.json").write_text(json.dumps(line, indent=1, sort_keys=True), encoding="utf-8")
    return line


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


def write_records_manifest(out: Path, job_id: str, home: Path) -> None:
    """The finish's manifest for a records job (``lane: records``): the job, its matter as the seat resolved
    it, the request's thread, the record's sha256, and the digest the seat's own dry run printed for it (the
    finish sends that exact record, and only if the seat's dry run prints the same digest again)."""
    from workrunner_adapters.seat_records_job import ENVELOPE

    env = json.loads((home / ENVELOPE).read_text())
    dry_run = json.loads((out / "send-dry-run.json").read_text())
    manifest = {
        "lane": "records",
        "job_id": job_id,
        "matter_id": json.loads((out / "record.json").read_text())["matter_id"],
        "message_ref": str(env.get("message_ref") or ""),
        "record_sha256": hashlib.sha256((out / "record.json").read_bytes()).hexdigest(),
        "digest": str(dry_run.get("digest") or ""),
        "plan": str(dry_run.get("plan") or ""),
        "filings": [],
    }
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
    # The lane is known only once the seat's queues are read: a python that cannot run it ends the sitting
    # ``stale_install:<lane>`` before anything is taken (sitting_lanes ``run_lane``, lane_python.py).
    from workrunner_adapters.lane_python import check_lanes

    check_lanes()
    from workrunner_adapters import seat_job
    from workrunner_adapters.seat_calls import RealSeat
    from workrunner_adapters.worker_cli import CliWorker, walled

    a = build_parser().parse_args(argv)
    out = Path(a.out)
    seat = RealSeat(a.seat_app, Path(a.repo), log=lambda line: print(line, file=sys.stderr), scratch=out / "readback")
    deadline = seat_job.STARTED + seat_job.WALL_S - seat_job.DELIVER_MARGIN_S

    def make() -> Any:
        return walled(deadline=deadline) if a.worker == "walled" else CliWorker(None, deadline=deadline)

    line = run(a, seat, make)
    print(json.dumps(line, sort_keys=True))
    return 0 if str(line["ending"]).startswith("delivered") else 1
