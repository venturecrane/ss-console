"""Every call the work runner's seat driver makes to a client's seat, through one function.

    call = RealSeat(seat_app, repo)
    call("envelope", {"job": ...})    and the six other ops below.

Each op is a command SMD's hand work already runs, or the jobs runner's own
code, so no seat release is needed:

- ``envelope``: the queued job file, root on the seat (``cat`` of
  ``<run>/drafting-queue/<job>.json``; written by the broker,
  workspace_broker/drafting_ledger.py ``job_file``).
- ``library``: the firm's accepted library (``accepted.json`` and its kept
  ``files/<sha256>.docx`` under /var/lib/smd-config/specs/library, connector
  SDK library/ledger.py): the accepted base of the job's document class and its
  accepted examples, root on the seat.
- ``rules``: the firm's recorded wording and layout rules
  (``classes/work_product/wording.json`` and ``layout.json``), root, written
  as one plain numbered rules.txt of the rules that reach this kind
  (firm_rules.py).
- ``pull_matter``: the matter's files, listed and minted on the seat and
  fetched here over https: the jobs runner's own ssh seat (jobs/seat.py
  ``SshSeat``, through operator/bin/seat-probe.sh) and downloader
  (jobs/matter/pull.py ``fetch_all``).
- ``file``: the document onto the matter, the way SMD files by hand: the bytes
  are put on the seat for the hermes user, the Smokeball connector's own
  client (``create_folder``, ``add_file``) runs through seat-probe.sh, which
  names the writer (``SMD_DIRECT_WRITE_ACTOR``), and the file is read back by
  the jobs runner's own proof (jobs/filing.py ``prove_one``: in its folder at
  its size, downloaded, sha256 compared). Whether it is already there is that same read-back, first. A file
  over the connector's read limit goes from the workspace's own disk (seat_upload.py).
- ``pull_files``: the delivered documents a revision changes, by file id, as
  the firm has them now: each read by its own id, never through a listing
  (seat_pull.py), with ``pull_matter``'s downloader, under the name given.
- ``file_version``: a revision's document as a NEW VERSION of the delivered
  file, in place, by id, the way the old lane revises
  (jobs/drafting/revise/versions.py): the file's version and its current bytes
  are read first, and nothing is sent unless the bytes are still the ones the
  revision read (``base_sha256``); the connector's own compare-and-stop
  (``add_file_version`` handed the version read) refuses a change made between;
  then the file is downloaded by id and its sha256 compared. A file already
  holding our bytes is the same filing, done: a resume never versions twice.
- ``stop``: ``python -m jobs.stop drafting <job>``, root (jobs/stop.py): a
  queued job's envelope moves into its job dir and it ends stopped by SMD.
- ``deliver``: ``python -m jobs.drafting.deliver_by_smd <job> <record> --by
  workrunner --notify``, dry run, then ``--confirm <digest>``, root
  (docs/runbooks/operator/drafting-deliver-by-smd.md): the Operator's own
  mailbox sends the one bound reply.
- ``ask``: the kind's declared question, in the requester's own thread, as an
  SMD note: the broker's ``note_preview`` for the digest, then ``note_send``
  with it, which records the note and sends its words itself, once (seat_notes.py,
  workspace_broker/note_send.py, docs/runbooks/operator/smd-note.md). The
  request's Graph id is read from the seat's request index by the job's
  ``message_ref`` (its internetMessageId), read only.

Every op answers ``{"ok": bool, ...}`` with an ``error`` code when not ok, and
is logged as its op and that code only. A medical chronology's own are in seat_chron.py; an SMD
note's (``note_preview``, ``note_send`` and the reads a hand note takes) in seat_notes.py; a
hand-over's in seat_handover.py; the firm's answer to a
job's fixed question in seat_answers.py; the request planner's reads (``order_listing``, ``matter_parties``,
``page_readings``) in seat_order.py.
"""

from __future__ import annotations

import base64
import json
import os
import shlex
import shutil
import subprocess
import tempfile
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any

from records_contract import file_marks

from workrunner_adapters import (
    attorney_marks,
    firm_rules,
    firm_standard,
    form_sets,
    library_choice,
    library_lead,
    library_who,
)
from workrunner_adapters import rehearse_seat, working_notes
from workrunner_adapters.drafting_levers import DraftingLeverOps
from workrunner_adapters.names import fit_name
from workrunner_adapters.seat_answers import ANSWER_READS, AnswerOps
from workrunner_adapters.seat_chron import CHRON_READS, ChronOps
from workrunner_adapters.seat_kept import KeptOps
from workrunner_adapters.seat_demand import DEMAND_READS, DemandOps
from workrunner_adapters.seat_errors import SENTINEL as SENTINEL, SeatUnreachable as SeatUnreachable
from workrunner_adapters.seat_errors import PUT_UNANSWERED, error_code as error_code, unanswered_call
from workrunner_adapters.seat_errors import CAUGHT, NO_PAYLOAD
from workrunner_adapters.seat_errors import (
    case_turns,
    probe_env,
    reached_nothing,
    run_call,
    seat_command,
    workspace_mark,
)
from workrunner_adapters.seat_errors import logged_run, shown_name, transient as transient, why_not_read
from workrunner_adapters.seat_handover import HANDOVER_READS, HandoverOps
from workrunner_adapters.seat_negotiation import NEGOTIATION_READS, NegotiationOps
from workrunner_adapters.seat_notes import NOTE_READS, NoteOps
from workrunner_adapters.seat_order import ORDER_READS, OrderOps
from workrunner_adapters.seat_matter_record import MATTER_RECORD_READS, MatterRecordOps
from workrunner_adapters.seat_litigation import LITIGATION_READS, LitigationOps
from workrunner_adapters.seat_pull import PullOps
from workrunner_adapters.seat_records import RECORDS_READS, RecordsOps
from workrunner_adapters.voice_inputs import VoiceOps
from workrunner_adapters.seat_take import TAKE_VERBS, unanswered
from workrunner_adapters.matter_folders import FolderOps
from workrunner_adapters.seat_upload import UploadOps
from workrunner_adapters.seat_scripts import (
    ATTORNEY_SCRIPT,
    LIBRARY_SCRIPT,
    META_SCRIPT,
    GRAPH_ID_SCRIPT,
)

SeatCall = Callable[[str, dict[str, Any]], dict[str, Any]]
#: The ops that only read the seat, asked again READ_TRIES times READ_PAUSE_S apart when the connection fails (a
#: first read failed once on the twin, 2026-12-06). A write (file, stop, deliver, ask) is asked once: it may have landed.
READS = (
    frozenset(
        "envelope pull_files pull_matter library rules read_sha matter_attorney lead_attorney voice drafting_levers".split()
    )
    | CHRON_READS
    | NEGOTIATION_READS
    | DEMAND_READS
    | NOTE_READS
    | RECORDS_READS
    | LITIGATION_READS
    | HANDOVER_READS
    | ANSWER_READS
    | ORDER_READS
    | MATTER_RECORD_READS
)
READ_TRIES = 3
READ_PAUSE_S = 10.0
#: THE SEAT-RESTART PATIENCE. A call that never reached the seat (``seat_errors.reached_nothing``: no answer at
#: all, a refused or dropped connection), never one the seat answered, opens a wait asked again on this schedule,
#: in READ_PAUSE_S units, no try begun past RESTART_WAIT_S after it opened, which a read's later timeout joins
#: (``again``): a release restarts the
#: seat, unreachable for a minute or two (2026-12-14: a scheduled slot claimed in that minute read its plan
#: three times over 80 s and was held for a person). 1+2+3+6+6+6+6 = 30 units: 300 s at 10 s.
RESTART_PAUSES = (1, 2, 3, 6, 6, 6, 6)
RESTART_WAIT_S = 330.0
#: A call the release guard refused (a release about to restart the seat) is waited out where it is made, in
#: ``_root`` and ``_connector`` (seat_errors ``run_call``), never by asking the whole op again: an op's later
#: call refused after its write went through re-runs alone, so nothing is ever filed twice.


TIMEOUT_S = 900
SPECS = "/var/lib/smd-config/specs"
CONNECTOR_PYTHON = "/opt/connectors/smokeball/.venv/bin/python3"
BY = "workrunner"
#: jobs.stop's exit when its stop is requested and not yet recorded by the lane.
NOT_YET_RECORDED = 3


@dataclass
class Restart:
    """One call's wait through a seat restart: when it opened (the start of the first try that reached
    nothing) and how many of its pauses were taken."""

    since: float | None = None
    taken: int = 0


def again(op: str, exc: BaseException, n: int, restart: Restart, tried_at: float, now: float) -> float | None:
    """The pause before the ``n``-th failed try of ``op`` (begun at ``tried_at``) is asked again, or None.

    Any write but the take's is asked once: it may have landed. A read or a take write that never reached the
    seat opens the call's restart wait (``restart``: RESTART_PAUSES, no try begun past RESTART_WAIT_S after it
    opened). A READ that timed out joins a wait already open: a read in flight when the seat restarted times
    out, and the next try meets the seat restarting (2026-12-14: two timeouts, then an unreachable try, then
    given up). A take write that timed out never does: it may have run there. Any other read whose connection
    failed is asked READ_TRIES times, READ_PAUSE_S apart, as before."""
    if op not in READS and op not in TAKE_WRITES:
        return None
    floor = READ_PAUSE_S if op in READS and n < READ_TRIES and transient(exc) else None  # never fewer than before
    if not (reached_nothing(exc) or (op in READS and restart.since is not None and transient(exc))):
        return floor
    if restart.since is None:
        restart.since = tried_at
    pause = RESTART_PAUSES[restart.taken] * READ_PAUSE_S if restart.taken < len(RESTART_PAUSES) else None
    if pause is None or now + pause - restart.since >= RESTART_WAIT_S:
        return floor  # the wait is spent: no try begun after it but the READ_TRIES a read always had
    restart.taken += 1
    return pause


def layout(repo: Path) -> dict[str, str]:
    """The seat's folder layout from this checkout's generated file (operator/contracts/seat-layout.yaml)."""
    out = {}
    for line in (repo / "operator" / "templates" / "_seat-layout.generated.sh").read_text().splitlines():
        key, sep, value = line.partition("=")
        if sep and key.startswith("SMD_LAYOUT_"):
            out[key[len("SMD_LAYOUT_") :]] = value.strip("'")
    return out


def library_name(key: str, n: int, entry: dict[str, Any]) -> str:
    """A library file's name in a job's inputs: whose it is and, for an example, the kind of set.

    The firm keeps a base and examples for the firm and for each attorney whose papers differ (two formats
    were found on the first firm, 2026-12-06), and an example for each kind of set; the name is how the
    drafter tells them apart. Only letters, digits, spaces and dashes of the ledger's own words are kept.
    """

    whose = firm_standard.LABEL if entry.get("standard_of") else whose_word(entry.get("attorney"))
    if key == "base":
        return f"base - {whose} - {n}.docx"
    return f"example - {_word(entry.get('set_type'), 'any set')} - {whose} - {n}.docx"


def _word(value: object, default: str) -> str:
    kept = "".join(c if c.isalnum() or c in " -" else " " for c in str(value or "")).split()
    return " ".join(kept) or default


def whose_word(attorney: object) -> str:
    """Whose a library file is, as :func:`library_name` writes it: the ledger's attorney key's words, ``firm`` for none."""
    return _word(attorney, "firm")


def library_whose(name: str) -> str | None:
    """Whose a file :func:`library_name` named is, as :func:`whose_word` wrote it; None for a name it did not make."""
    stem, _dot, ext = name.rpartition(".")
    parts = stem.split(" - ")
    if ext.lower() != "docx" or len(parts) < 3 or parts[0] not in ("base", "example") or not parts[-1].isdigit():
        return None
    return parts[-2]


def _lay(src: str, target: Path, *, keep: bool) -> None:
    """A pulled file laid out: moved out of its download folder, or, from a cache that keeps it, linked or copied."""
    if not keep:
        return os.replace(src, target)
    from workrunner_adapters.pull_cache import lay

    lay(Path(src), target)


class RealSeat(
    ChronOps,
    NegotiationOps,
    DemandOps,
    RecordsOps,
    LitigationOps,
    NoteOps,
    VoiceOps,
    HandoverOps,
    DraftingLeverOps,
    AnswerOps,
    OrderOps,
    KeptOps,
    MatterRecordOps,
    PullOps,
    UploadOps,
    FolderOps,
):
    """The seat, from a client workspace, as the ops user (its seat token in FLY_API_TOKEN)."""

    #: Read before each of this call's own retries (here and in seat_pull's details passes): a caller that is
    #: stopping (library_find.pull side by side) is answered with the last error rather than after another of
    #: those pauses. A download's own retries (jobs/matter/pull.py ``fetch_all``) do not read it. A class default,
    #: so a seat built without ``__init__`` has it too.
    stopping: Callable[[], bool] = staticmethod(lambda: False)

    # THE REHEARSAL SWITCH, the one seam (rehearse_seat.door): unset, this seat as always, refused for a case home
    # or case id; set, never a live seat: the case's replay seat or a refusal.
    def __new__(cls, *args: Any, **kwargs: Any) -> "RealSeat":
        return rehearse_seat.door(cls, *args, **kwargs)

    def __init__(
        self, seat_app: str, repo: Path, log: Callable[[str], None] = print, scratch: Path | None = None
    ) -> None:
        if not seat_app.startswith("hermes-"):
            raise ValueError("the seat app is hermes-<slug>")
        self.app, self.slug, self.repo, self.log = seat_app, seat_app[len("hermes-") :], repo, log
        #: Where read-backs download, emptied after each: the job's own (seat_job ``main``), so two jobs
        #: filing at once never remove each other's download.
        self.scratch = scratch or Path(tempfile.mkdtemp(prefix="workrunner-readback-"))
        self.layout = layout(repo)
        self.probe = repo / "operator" / "bin" / "seat-probe.sh"
        #: Every call this seat makes carries the workspace's mark: the release waits for it and holds new ones
        #: back while it restarts the seat (jobs.seat_bound, "A CLIENT WORKSPACE'S CALLS ARE MARKED AND DRAINED").
        self.mark = workspace_mark()

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        handler = getattr(self, f"op_{op}", None)
        if handler is None:
            return {"ok": False, "error": "no_such_op"}
        restart, n = Restart(), 0
        while True:
            n += 1
            tried_at, before = time.monotonic(), case_turns().waited()
            try:
                out = handler(**args)
            except CAUGHT as exc:
                out = {"ok": False, "error": error_code(exc)}
                queued = case_turns().waited() - before  # a listing's turn is no part of a restart's wait
                restart.since = None if restart.since is None else restart.since + queued
                pause = again(op, exc, n, restart, tried_at + queued, time.monotonic())
                if pause is not None and not self.stopping():
                    self.log(f"seat {op}: {out['error']}, try {n}, again in {pause:.0f} s")
                    time.sleep(pause)
                    continue
            break
        self.log(f"seat {op}: {'ok' if out.get('ok') else out.get('error')}")
        return out

    # -- transport ------------------------------------------------------------------------------------

    def _root(
        self, argv: list[str], stdin: bytes = b"", timeout_s: int = TIMEOUT_S
    ) -> subprocess.CompletedProcess[bytes]:
        """One command as root on the seat, from an empty environment, as the hand-work runbooks run it,
        under the seat's own bound (seat_errors ``seat_command``): a command that runs past it is stopped on
        the seat, never left running there after the workspace gives up. ``timeout_s``: a shorter bound for a
        call nothing waits on (seat_handover ``op_handover_prefer``)."""

        return run_call(
            ["fly", "ssh", "console", "-a", self.app, "--pty=false", "-C", seat_command(argv, timeout_s, self.mark)],
            timeout_s,
            run=logged_run(self.log),
            sleep=time.sleep,
            clock=time.monotonic,
            input=stdin,
            capture_output=True,
        )

    @staticmethod
    def _payload(stdout: bytes) -> dict[str, Any]:
        text = stdout.decode("utf-8", "replace")
        if SENTINEL not in text:
            return {"ok": False, "error": NO_PAYLOAD}
        value = json.loads(text.split(SENTINEL, 1)[1].strip().splitlines()[0])
        return value if isinstance(value, dict) else {"ok": False, "error": NO_PAYLOAD}

    # -- the ops --------------------------------------------------------------------------------------

    def _read_file(self, path: str, timeout_s: int = TIMEOUT_S) -> bytes | None:
        """A root-only file's bytes, or None when the seat says it is not there. An answer with neither
        mark raises SeatUnreachable: a dropped connection is never read as an absent file."""
        q = shlex.quote(path)
        script = f"if [ -e {q} ]; then echo {SENTINEL}HAVE; cat {q}; else echo {SENTINEL}NONE; fi"
        argv = ["sh", "-c", script]
        out = (self._root(argv, timeout_s=timeout_s) if timeout_s != TIMEOUT_S else self._root(argv)).stdout
        # The mark is looked for anywhere: whatever the ssh session printed first is not the file.
        have, none = f"{SENTINEL}HAVE\n".encode(), f"{SENTINEL}NONE".encode()
        if have in out:
            return out.split(have, 1)[1]
        if none in out:
            return None
        raise SeatUnreachable("no answer from the seat")

    def op_envelope(self, job: str) -> dict[str, Any]:
        data = self._read_file(f"{self.layout['DRAFTING_QUEUE']}/{job}.json")
        if data is None:
            return {"ok": False, "error": "not_queued"}  # proven absent: the queue file is not there
        return {"ok": True, "job": json.loads(data)}

    def op_kept_envelope(self, job: str, envelope_op: str = "envelope") -> dict[str, Any]:
        """The copy a job's dir keeps once the seat claimed it, for the queue ``envelope_op`` reads (the
        document queue's, or a lane's). A dry sitting's read (``DrySeat``, a past request replayed), or one a
        real caller follows with the seat's own claim check (the lane's take: the workspace holds it). Never a
        plain real read: a job the seat already ran is never run or filed again (review of #4608)."""
        from workrunner_adapters.seat_chron import CHRON
        from workrunner_adapters.seat_demand import DEMAND
        from workrunner_adapters.seat_litigation import LITIGATION
        from workrunner_adapters.seat_negotiation import NEGOTIATION
        from workrunner_adapters.seat_records import RECORDS

        lanes = {"chron_envelope": CHRON, "demand_envelope": DEMAND, "records_envelope": RECORDS,
                 "negotiation_envelope": NEGOTIATION, "litigation_envelope": LITIGATION}  # fmt: skip
        if envelope_op in lanes:
            return self.lane_kept_envelope(lanes[envelope_op], job)
        data = self._read_file(f"{self.layout['JOBS_RUN']}/drafting-jobs/{job}/envelope.json")
        if data is None:
            return {"ok": False, "error": "not_queued"}
        return {"ok": True, "job": json.loads(data)}

    def op_matter_attorney(self, matter_id: str, request: str) -> dict[str, Any]:
        """Whose examples, base and rules the job takes (library_choice.decide): the matter's responsible
        attorney, read on the seat the drafting lane's way, checked against the seat's roster, unless the
        request names one of the firm's attorneys."""
        got = self._connector(ATTORNEY_SCRIPT, matter_id)
        if not got.get("ok"):
            return {"ok": False, "error": str(got.get("error") or "attorney_not_read")}
        roster = self._read_file(firm_rules.roster_path()) or b""
        whose = library_choice.decide(got.get("responsible_attorney"), request, roster)
        return {"ok": True, "whose": whose.to_json()}

    def op_lead_attorney(
        self, matter_id: str, request: str, sender: str = "", signer: str = "", thread: str = ""
    ) -> dict[str, Any]:
        """Whose examples and rules the lead is given, and who else is named (library_who.py ``decide``): the same two
        reads of the seat as ``matter_attorney``, the matter's only where there is one."""
        got: dict[str, Any] = self._connector(ATTORNEY_SCRIPT, matter_id) if matter_id else {"ok": True}
        if not got.get("ok"):
            return {"ok": False, "error": str(got.get("error") or "attorney_not_read")}
        roster = self._read_file(firm_rules.roster_path()) or b""
        return {
            "ok": True,
            **library_who.decide(got.get("responsible_attorney"), request, roster, sender, signer, thread),
            "attorneys": attorney_marks.people(roster),  # kept for the check of the finished document
        }

    def op_library(
        self,
        kind: str,
        base_dir: str,
        examples_dir: str,
        whose: dict[str, Any] | None = None,
        forms_dir: str | None = None,
        others_dir: str | None = None,
    ) -> dict[str, Any]:
        """The accepted base and examples of ``kind``; with ``whose`` (op_matter_attorney's), only the files
        that attorney's job takes, each kind of set's own or the firm's (library_choice.choose), recorded
        beside the examples. ``forms_dir``: where the firm's served court forms are laid out, every attorney's
        (form_sets.py: the caption takes the job's attorney's own copy). With nothing under ``kind``,
        ``kinds``: every kind name the library holds a base or an example under. ``others_dir``: the lead's own
        layout, each file once and the other attorneys' kept apart (library_lead.py). Where the firm names one
        person's papers for its standard (firm_standard.py), ``standard``: what the lead is told of it."""
        done = self._root(["python3", "-I", "-c", LIBRARY_SCRIPT, SPECS, kind])
        got = self._payload(done.stdout)
        if got.get("error") == "no_payload":
            raise SeatUnreachable("no library from the seat")
        who = library_choice.Whose.of(whose) if whose is not None else None
        named = firm_standard.setting(getattr(self, "repo", None), getattr(self, "app", ""))
        got, told = firm_standard.stand_in(got, who, named, kind)
        standard = {"standard": told} if told else {}
        if others_dir is not None:
            folders = (Path(base_dir), Path(examples_dir), Path(others_dir))
            out = library_lead.lay_out(got, who, folders, library_name)
            if who is None and not told and (told := firm_standard.unsigned(got, named, kind, folders[:2])):
                standard = {"standard": told}
            return out | standard
        kept: dict[str, list[dict[str, Any]]] = {}
        laid: dict[str, list[dict[str, Any]]] = {}
        for folder, key in ((base_dir, "base"), (examples_dir, "examples")):
            entries = list(got.get(key) or [])
            picked = library_choice.choose(entries, who) if who is not None else [(e, "") for e in entries]
            kept[key], laid[key] = [], [e for e, _tier in picked]
            for i, (entry, tier) in enumerate(picked):
                name = library_name(key, i + 1, entry)
                (Path(folder) / name).write_bytes(base64.b64decode(entry["data"]))
                kept[key].append({"name": name, "set_type": entry.get("set_type"), "tier": tier})
        if not kept["base"] and laid["examples"]:
            # No accepted base: the newest of the job's own examples is its base. It is still the firm's own
            # document, so nobody is asked; only no base and no example asks (documents/job.py _library). A paper
            # standing for the firm's (firm_standard.py) is one only where there is no other.
            newest = max(laid["examples"], key=lambda e: ("standard_of" not in e, str(e.get("accepted_at") or "")))
            name = library_name("base", 1, newest)
            (Path(base_dir) / name).write_bytes(base64.b64decode(newest["data"]))
            kept["base"].append({"name": name, "set_type": newest.get("set_type"), "tier": "example"})
        if who is not None:
            library_choice.write_choice(Path(examples_dir), who, kept)
        out = {"ok": bool(got.get("ok")), "base": len(kept["base"]), "examples": len(kept["examples"])}
        if not kept["base"] and not kept["examples"]:
            out["kinds"] = [str(k) for k in got.get("kinds") or []]
        if forms_dir is not None:
            form_sets.write_stocked(Path(forms_dir), list(got.get("forms") or []))
            out |= form_sets.counts(Path(forms_dir), (whose or {}).get("name"))
        return out | standard

    def op_rules(
        self,
        kind: str,
        dest: str,
        requester: str | None = None,
        whose: dict[str, Any] | None = None,
        every: bool = False,
        unread: bool = False,
    ) -> dict[str, Any]:
        """The firm's wording and layout rules for this kind, the firm-wide ones and those of the job's attorney
        (``whose``, op_matter_attorney's, never whoever sent the request: a paralegal asking about an
        attorney's matter gets that attorney's rules). Without it, the requester's, the roster's by their
        email, as before the attorney was read. One numbered rules.txt (firm_rules.py). ``kind`` may be a library
        slot's name: its kind's rules. ``every``: the lead's, the other kinds' after them (firm_rules ``for_lead``).
        ``unread``: the job's attorney could not be read, and rules.txt says so. The lead's own Library folder takes
        SMD's working notes beside them (working_notes.py); a recipe's ``inputs/`` never does."""
        slot, folder = kind, Path(dest).parent
        kind, variant = firm_rules.kind_of(kind)
        stores = {n: self._read_file(f"{SPECS}/classes/work_product/{n}.json") for n in ("wording", "layout")}
        if whose is not None:
            who = library_choice.Whose.of(whose).name
        else:
            who = (
                firm_rules.attorney_of(self._read_file(firm_rules.roster_path()) or b"", requester)
                if requester
                else None
            )
        reader = firm_rules.reader_of(kind, variant)
        if every:
            text, told = firm_rules.for_lead(kind, stores, who, reader)
            Path(dest).write_text(text, encoding="utf-8")
            try:  # after the rules, asked once: notes that cannot be read never hold the firm's rules back
                left_out = working_notes.lay(self._root, slot, folder) if slot else ""
            except (SeatUnreachable, subprocess.SubprocessError, ConnectionError, TimeoutError):
                left_out = "the notes could not be read"
            return {"ok": True, **told, **({"notes_skipped": left_out} if left_out else {})}
        text, count = firm_rules.compose(kind, stores["wording"], stores["layout"], who, reader, unread)
        Path(dest).write_text(text, encoding="utf-8")
        return {"ok": True, "rules": count}

    def _ssh_seat(self) -> Any:
        from jobs.seat import SshSeat  # pyright: ignore[reportMissingImports] - the jobs runner, from this checkout

        seat = SshSeat(self.slug, probe=str(self.probe))
        seat.mark = self.mark  # its calls are this workspace's too
        return seat

    def _pull(self, matter_id: str, dest: str, cache: str | None = None) -> list[dict[str, Any]]:
        """The whole matter's files fetched over https; each row carries its local ``path``. With
        ``cache`` (a readiness snapshot build's, pull_cache.py) the pull resumes in it, its rows checked first."""
        from jobs.matter import pull  # pyright: ignore[reportMissingImports] - the jobs runner, from this checkout

        seat = self._ssh_seat()
        listed = [f for f in seat.list_files(matter_id) if not f.get("deleted")]
        targets = [pull.target(f) for f in listed]
        if cache:
            from workrunner_adapters import pull_cache

            pull_cache.prune(Path(cache), listed)
            pull_cache.record(Path(cache), listed)
            return pull.fetch_all(seat, matter_id, targets, Path(cache), lambda _line: None)
        return pull.fetch_all(seat, matter_id, targets, Path(dest).parent / ".pull", lambda _line: None)

    def op_pull_matter(self, matter_id: str, dest: str, cache: str | None = None) -> dict[str, Any]:
        """The matter's files in ``dest``, one copy: each download MOVED from the download folder, which is
        removed after and before (a killed attempt's cache names files already moved). Each exact name laid
        out is recorded beside ``dest`` (``file_marks.write_layout``). A file not fetched
        is answered by name and reason (``not_read``), never silent; a full disk ends ``no_space``. ``copies``: how
        many files were left out because another file laid out holds the same bytes."""
        if not cache:  # a cache handed in is kept, and resumed (pull_cache.py)
            shutil.rmtree(Path(dest).parent / ".pull", ignore_errors=True)
        rows = self._pull(matter_id, dest, cache)
        folder = Path(dest)
        for old in folder.iterdir():  # a pull run again lays out afresh, never beside an earlier one
            shutil.rmtree(old) if old.is_dir() else old.unlink()
        laid, not_read, written = 0, [], []
        for row in rows:
            if row.get("ok") and row.get("path"):
                target = fit_name(folder, file_marks.laid_name(str(row["id"]), shown_name(row)))
                _lay(row["path"], target, keep=bool(cache))
                written.append((str(row["id"]), target.name))
                laid += 1
            elif not row.get("ok"):
                not_read.append({"name": shown_name(row), "why": why_not_read(row)})
        if not cache:
            shutil.rmtree(folder.parent / ".pull", ignore_errors=True)
        # Every exact name laid out, beside the folder: the no-marks check holds these strings, and only these,
        # in a document the job makes (records_contract.file_marks.read_layout).
        file_marks.write_layout(folder, written)
        if any(f["why"] == "no_space" for f in not_read):
            return {"ok": False, "error": "no_space", "files": laid}
        return {"ok": True, "files": laid, "not_read": not_read, "copies": len(rows) - laid - len(not_read)}

    def op_read_sha(self, matter_id: str, file_id: str) -> dict[str, Any]:
        """One file's current bytes' sha256, folder and name, by id. Read only."""
        meta = self._connector(META_SCRIPT, matter_id, file_id)
        if not meta.get("ok") or meta.get("deleted"):
            return {"ok": False, "error": "not_readable"}
        sha = self._remote_sha(matter_id, file_id)
        return {"ok": sha is not None, "sha256": sha, "folder_id": meta["folder_id"], "name": meta["name"]}

    def _connector(self, script: str, *args: str) -> dict[str, Any]:
        """One connector script on the seat as the hermes user, through seat-probe.sh (it names the writer),
        bounded on the seat (``probe_env``: the probe runs it under ``timeout``)."""
        code = f"import sys;sys.argv=['seat',{','.join(json.dumps(a) for a in args)}];exec({script!r})"
        done = run_call(
            [str(self.probe), self.slug, CONNECTOR_PYTHON, "-c", code],
            TIMEOUT_S,
            run=subprocess.run,
            sleep=time.sleep,
            clock=time.monotonic,
            capture_output=True,
            env={**os.environ, "SMD_ACTOR": BY, **probe_env(TIMEOUT_S, self.mark)},
        )
        return self._payload(done.stdout)

    def _remote_sha(self, matter_id: str, file_id: str) -> str | None:
        from jobs.proof.readback import remote_sha  # pyright: ignore[reportMissingImports] - the jobs runner, from this checkout

        scratch = self.scratch
        try:
            return remote_sha(self._ssh_seat(), matter_id, file_id, scratch)
        finally:
            shutil.rmtree(scratch, ignore_errors=True)

    def op_stop(self, job: str) -> dict[str, Any]:
        argv = [
            self.layout["JOBS_PYTHON"],
            "-m",
            "jobs.stop",
            "drafting",
            job,
            "--by",
            BY,
            "--why",
            "answered by the work runner",
        ]
        done = self._root(argv)
        if done.returncode == NOT_YET_RECORDED:
            # Exit 3: the stop is requested and not yet read back (jobs/stop.py ``_read_back``); asking
            # again reads it back, or answers "already stopped" (exit 0).
            done = self._root(argv)
        if done.returncode != 0:
            return {"ok": False, "error": f"stop_exit_{done.returncode}"}
        # Exit 0 is also "already stopped by <someone>" and "already ended failed": only a stop read back
        # as the work runner's own (jobs/stop.py prints who stopped it) lets this job be delivered.
        lines = done.stdout.decode("utf-8", "replace").splitlines()
        ours = any(
            ln.startswith((f"after: state=stopped_by_smd by={BY} ", f"already stopped by {BY}:")) for ln in lines
        )
        return {"ok": True} if ours else {"ok": False, "error": "stopped_by_another"}

    def broker_env(self) -> str:
        """``<the daemon's socket variable>=<the seat's broker socket>``, for a root command that asks the broker."""
        from jobs.seat_env import SOCKET_ENV  # pyright: ignore[reportMissingImports] - the jobs runner, from this checkout

        return f"{SOCKET_ENV}={self.layout['BROKER_SOCKET']}"

    @contextmanager
    def _placed(self, path: str, data: bytes, owner: str = "", timeout_s: int | None = None) -> Iterator[bool]:
        """A file in the seat's /tmp for one command (root's, or ``owner``'s for the connector), removed when
        the call ends, whatever its end: a draft's bytes never wait there for the Machine's next restart.
        ``timeout_s``: the shorter bound of the call it is placed for (``_root``)."""
        give = f" && chown {owner} {path}" if owner else ""  # placed only when the whole write and the chown went
        # Passed only when given: a stand-in ``_root`` (the tests') takes no bound.
        root = partial(self._root, timeout_s=timeout_s) if timeout_s else self._root
        # A put the seat refused says so (NOT_PLACED); one with no answer at all never reached the seat, as while a
        # release restarts it: the seat out of reach, asked again later, never "not placed" (unanswered_call).
        refused = f"{SENTINEL}NOT_PLACED"
        put = root(["sh", "-c", f"umask 077; {{ cat > {path}{give}; }} || {{ echo {refused}; exit 1; }}"], stdin=data)
        try:
            if unanswered_call(put, refused.encode()):
                raise SeatUnreachable(PUT_UNANSWERED)
            yield put.returncode == 0
        finally:
            root(["rm", "-f", path])

    def op_measures(
        self, lane: str, job: str, limits: dict[str, Any], measures: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """A job's limits as they stood (and measurements), on its seat row (job_measures.py)."""
        argv = [self.layout["JOBS_PYTHON"], "-m", "jobs.job_measures", lane, job]
        argv += ["--limits", json.dumps(limits, sort_keys=True)]
        done = self._root(argv + (["--measures", json.dumps(measures, sort_keys=True)] if measures else []))
        try:
            got = json.loads(done.stdout.decode("utf-8", "replace").strip().splitlines()[-1])
        except (ValueError, IndexError):
            got = {}
        if done.returncode == 0 and isinstance(got, dict) and got.get("ok"):
            return {"ok": True, "written": bool(got.get("written"))}
        return {"ok": False, "error": f"measures_exit_{done.returncode}"}

    def op_deliver(self, job: str, record: dict[str, Any], confirm: str | None, notify: bool = True) -> dict[str, Any]:
        """The job's delivery recorded (dry run, or confirm with its digest). ``notify`` (the default) arms the
        delivery email; off, the delivery is recorded and nothing is sent (seat_answered.py sends its own line)."""
        path = f"/tmp/workrunner-record-{job}.json"
        with self._placed(path, json.dumps(record).encode()) as placed:
            if not placed:
                return {"ok": False, "error": "record_not_placed"}
            return self._deliver(job, path, confirm, notify)

    def _deliver(self, job: str, path: str, confirm: str | None, notify: bool = True) -> dict[str, Any]:
        argv = [self.layout["JOBS_PYTHON"], "-m", "jobs.drafting.deliver_by_smd", job, path, "--by", BY]
        argv += ["--notify"] if notify else []
        done = self._root(argv + (["--confirm", confirm] if confirm else ["--dry-run"]))
        if done.returncode != 0:  # a call cut off before it answered is the seat out of reach (seat_take)
            already = b"already delivered" in done.stderr
            exited = {"ok": already, "error": "already_delivered" if already else f"deliver_exit_{done.returncode}"}
            return unanswered(done) or exited
        try:
            plan = json.loads(
                done.stdout.decode("utf-8", "replace").split("\nEMAIL:")[0].split("\nNothing was written")[0]
            )
        except ValueError:
            plan = {}
        return {"ok": True, "digest": plan.get("digest")}

    def _graph_id(self, request_ref: str) -> dict[str, Any]:
        index = self.layout["REQUESTS_DB"]  # the seat's request index (seat_layout.REQUESTS_DB)
        got = self._payload(self._root(["python3", "-I", "-c", GRAPH_ID_SCRIPT, index, request_ref]).stdout)
        if got.get("ok") and not got.get("graph_id"):
            return {"ok": False, "error": "no_request_email"}
        return got

    def op_ask(self, job: str, request_ref: str, text: str, approved_by: str, confirm: str | None) -> dict[str, Any]:
        """The fixed question as an SMD note in the request's thread, through the broker's ``note_preview``
        and ``note_send`` (seat_notes.py, workspace_broker/note_send.py): the dry run's digest, or the send.

        The confirm run is ``note_send``: the broker records the note and sends its words itself, once per
        email and words, with no wake and no model. ``sent``, ``already_sent`` and ``unknown`` are asked:
        ``unknown`` is a send that was attempted and may have reached the firm, never resent (the seat records
        it ``unknown`` for a person, and the job's asked mark keeps ``unknown``), so it is never handed back
        as "not asked": someone asking again in other words would ask the firm twice. The old route counted a
        recorded note asked the same way. If it never went, the question's wait runs out. ``refused``, ``failed`` and
        a lost answer are not, and the caller may ask the same confirm again, which answers what the first
        call settled.
        """
        found = self._graph_id(request_ref)
        if not found.get("ok"):
            return found
        request = {"graph_message_id": str(found["graph_id"]), "text": text, "approved_by": approved_by}
        if confirm is None:
            reply = self.op_note_preview(request).get("reply") or {}
            if reply.get("ok") is not True or reply.get("accepted") is not True or not reply.get("digest"):
                return {"ok": False, "error": "note_refused"}
            return {"ok": True, "digest": str(reply["digest"])}
        got = self.op_note_send({**request, "confirm": confirm, "recorded_by": BY})
        if not got.get("ok"):
            return {"ok": False, "error": str(got.get("error") or "no_answer")}
        outcome = str((got.get("reply") or {}).get("outcome") or "")
        if outcome in ("sent", "already_sent", "unknown"):
            return {"ok": True, "asked": outcome}
        return {"ok": False, "error": f"note_{outcome or 'no_outcome'}"}


#: The take's own writes, for every lane whose take RealSeat answers (seat_take ``TakeOps``): a repeat of one
#: already made answers "already so" (workspace_take.py, exit 4) and writes nothing, so asking one again when it
#: never reached the seat is safe, like a read (``again``).
TAKE_WRITES = frozenset(
    f"{name.removeprefix('op_').removesuffix('_take')}_{verb}"
    for name in dir(RealSeat)
    if name.startswith("op_") and name.endswith("_take")
    for verb in TAKE_VERBS
    if verb != "progress"  # a stage note never blocks the sitting (sitting.py ``note``)
)
