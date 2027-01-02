"""The calls SMD's hand-finish tools and the kinds' programs make to a client's seat, each by its op's name.

    seat = RealSeat(seat_app, repo)
    seat("envelope", {"task": ...})    -> {"ok": True, ...} or {"ok": False, "error": <code>}

One op is one ``op_<name>`` below or on the class of its subject: a chronology's in seat_chron.py, a note's in
seat_notes.py, a handed request's in seat_handed.py, a matter's listing, parties and page readings in seat_order.py, and
so on through ``RealSeat``'s bases. Each says on itself what it does. What holds for all of them:

- An op runs on the seat as root over ssh, or through the connector's own client over ``seat-probe.sh``, and prints one
  answer after ``SENTINEL``. Nothing here needs a seat release.
- A read is asked again when the connection fails, and through a restart (seat_errors.py ``Restart``). A write is asked
  once: it may have landed. A filing looks first for what it would file, so a resume never files twice.
- A failure is logged as the op and its code, never a client's words.

The Document Deliverables System's own way to a seat is ``seat/door.py``.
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
from pathlib import Path
from typing import Any

from records_contract import file_marks

from bin.lib.seat_names import known_fields
from document_deliverables.support import (
    attorney_marks,
    firm_rules,
    firm_standard,
    library_choice,
    library_lead,
    library_who,
)
from document_deliverables.support import rehearse_seat, working_notes
from document_deliverables.support.drafting_levers import DraftingLeverOps
from document_deliverables.support.names import fit_name
from document_deliverables.seat.calls.seat_answers import ANSWER_READS, AnswerOps
from document_deliverables.seat.calls.seat_chron import CHRON_READS, ChronOps
from document_deliverables.seat.calls.seat_demand import DEMAND_READS, DemandOps
from document_deliverables.seat.calls.seat_errors import SENTINEL as SENTINEL, SeatUnreachable as SeatUnreachable
from document_deliverables.seat.calls.seat_errors import PUT_UNANSWERED, error_code as error_code, unanswered_call
from document_deliverables.seat.calls.seat_errors import CAUGHT, NO_PAYLOAD, READ_PAUSE_S, READ_TRIES, Restart
from document_deliverables.seat.calls.seat_errors import (
    case_turns,
    probe_env,
    reached_nothing,
    run_call,
    seat_command,
    workspace_mark,
)
from document_deliverables.seat.calls.seat_errors import logged_run, shown_name, transient as transient, why_not_read
from document_deliverables.seat.calls.seat_handed import HANDED_READS, HandedOps
from document_deliverables.seat.calls.seat_negotiation import NEGOTIATION_READS, NegotiationOps
from document_deliverables.seat.calls.seat_notes import NOTE_READS, NoteOps
from document_deliverables.seat.calls.seat_order import ORDER_READS, OrderOps
from document_deliverables.seat.calls.seat_matter_record import MATTER_RECORD_READS, MatterRecordOps
from document_deliverables.seat.calls.seat_litigation import LITIGATION_READS, LitigationOps
from document_deliverables.seat.calls.seat_pull import PullOps
from document_deliverables.support.voice_inputs import VoiceOps
from document_deliverables.seat.calls.seat_take import TAKE_VERBS, unanswered
from document_deliverables.support.matter_folders import FolderOps
from document_deliverables.seat.calls.seat_upload import UploadOps
from document_deliverables.seat.calls.seat_scripts import (
    ATTORNEY_SCRIPT,
    LIBRARY_SCRIPT,
    META_SCRIPT,
    GRAPH_ID_SCRIPT,
)

SeatCall = Callable[[str, dict[str, Any]], dict[str, Any]]
#: The ops that only read the seat: asked again when the connection fails. A write is asked once: it may have landed.
READS = (
    frozenset(
        "envelope pull_files pull_matter library rules read_sha matter_attorney lead_attorney voice drafting_levers".split()
    )
    | CHRON_READS
    | NEGOTIATION_READS
    | DEMAND_READS
    | NOTE_READS
    | LITIGATION_READS
    | HANDED_READS
    | ANSWER_READS
    | ORDER_READS
    | MATTER_RECORD_READS
)
#: A call the release guard refused (a release about to restart the seat) is waited out where it is made, in
#: ``_root`` and ``_connector`` (seat_errors ``run_call``), never by asking the whole op again: an op's later
#: call refused after its write went through re-runs alone, so nothing is ever filed twice.


TIMEOUT_S = 900
SPECS = "/var/lib/smd-config/specs"
CONNECTOR_PYTHON = "/opt/connectors/smokeball/.venv/bin/python3"
BY = "workrunner"
#: tasks.stop's exit when its stop is requested and not yet recorded by the kind of work.
NOT_YET_RECORDED = 3


def layout(repo: Path) -> dict[str, str]:
    """The seat's folder layout from this checkout's generated file (operator/contracts/seat-layout.yaml)."""
    out = {}
    for line in (repo / "operator" / "templates" / "_seat-layout.generated.sh").read_text().splitlines():
        key, sep, value = line.partition("=")
        if sep and key.startswith("SMD_LAYOUT_"):
            out[key[len("SMD_LAYOUT_") :]] = value.strip("'")
    return out


def library_name(key: str, n: int, entry: dict[str, Any]) -> str:
    """A library file's name in a task's inputs: whose it is and, for an example, the kind of set.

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


class RealSeat(
    ChronOps,
    NegotiationOps,
    DemandOps,
    LitigationOps,
    NoteOps,
    VoiceOps,
    HandedOps,
    DraftingLeverOps,
    AnswerOps,
    OrderOps,
    MatterRecordOps,
    PullOps,
    UploadOps,
    FolderOps,
):
    """The seat, from a client workspace, as the ops user (its seat token in FLY_API_TOKEN)."""

    #: Read before each of this call's own retries (here and in seat_pull's details passes): a caller that is
    #: stopping (library_find.pull side by side) is answered with the last error rather than after another of
    #: those pauses. A download's own retries (tasks/matter/pull.py ``fetch_all``) do not read it. A class default,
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
        #: Where read-backs download, emptied after each: the task's own (seat_task ``main``), so two tasks
        #: filing at once never remove each other's download.
        self.scratch = scratch or Path(tempfile.mkdtemp(prefix="workrunner-readback-"))
        self.layout = layout(repo)
        self.probe = repo / "operator" / "bin" / "seat-probe.sh"
        #: Every call this seat makes carries the workspace's mark: the release waits for it and holds new ones
        #: back while it restarts the seat (seat/wire/seat_bound.py, "A CLIENT WORKSPACE'S CALLS ARE MARKED AND DRAINED").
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
                break
            except CAUGHT as exc:
                out = {"ok": False, "error": error_code(exc)}
                pause = None
                # A take's write is asked again only when it never reached the seat: one that timed out may have run.
                if op in READS or (op in TAKE_WRITES and reached_nothing(exc)):
                    floor = READ_PAUSE_S if op in READS and n < READ_TRIES and transient(exc) else None
                    pause = restart.pause(exc, tried_at, case_turns().waited() - before, floor)
            if pause is None or self.stopping():
                break
            self.log(f"seat {op}: {out['error']}, try {n}, again in {pause:.0f} s")
            time.sleep(pause)
        self.log(f"seat {op}: {'ok' if out.get('ok') else out.get('error')}")
        return out

    # -- transport ------------------------------------------------------------------------------------

    def _root(self, argv: list[str], stdin: bytes = b"") -> subprocess.CompletedProcess[bytes]:
        """One command as root on the seat, from an empty environment, as the hand-work runbooks run it,
        under the seat's own bound (seat_errors ``seat_command``): a command that runs past it is stopped on
        the seat, never left running there after the workspace gives up."""

        return run_call(
            ["fly", "ssh", "console", "-a", self.app, "--pty=false", "-C", seat_command(argv, TIMEOUT_S, self.mark)],
            TIMEOUT_S,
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
        return dict(known_fields(value)) if isinstance(value, dict) else {"ok": False, "error": NO_PAYLOAD}

    # -- the ops --------------------------------------------------------------------------------------

    def _read_file(self, path: str) -> bytes | None:
        """A root-only file's bytes, or None when the seat says it is not there. An answer with neither
        mark raises SeatUnreachable: a dropped connection is never read as an absent file."""
        q = shlex.quote(path)
        script = f"if [ -e {q} ]; then echo {SENTINEL}HAVE; cat {q}; else echo {SENTINEL}NONE; fi"
        argv = ["sh", "-c", script]
        out = self._root(argv).stdout
        # The mark is looked for anywhere: whatever the ssh session printed first is not the file.
        have, none = f"{SENTINEL}HAVE\n".encode(), f"{SENTINEL}NONE".encode()
        if have in out:
            return out.split(have, 1)[1]
        if none in out:
            return None
        raise SeatUnreachable("no answer from the seat")

    def op_envelope(self, task: str) -> dict[str, Any]:
        data = self._read_file(f"{self.layout['DRAFTING_QUEUE']}/{task}.json")
        if data is None:
            return {"ok": False, "error": "not_queued"}  # proven absent: the queue file is not there
        return {"ok": True, "task": known_fields(json.loads(data))}

    def op_kept_envelope(self, task: str, envelope_op: str = "envelope") -> dict[str, Any]:
        """The copy a task's dir keeps once the seat claimed it, for the queue ``envelope_op`` reads (the
        document queue's, or a kind's). A dry sitting's read (``DrySeat``, a past request replayed), or one a
        real caller follows with the seat's own claim check (the kind's take: the workspace holds it). Never a
        plain real read: a task the seat already ran is never run or filed again (review of #4608)."""
        from document_deliverables.support.work_kind_queues import WORK_KIND_QUEUES

        if envelope_op in WORK_KIND_QUEUES:
            return self.work_kind_kept_envelope(WORK_KIND_QUEUES[envelope_op], task)
        data = self._read_task_file(f"{self.layout['TASKS_RUN']}/drafting-tasks/{task}/envelope.json")
        if data is None:
            return {"ok": False, "error": "not_queued"}
        return {"ok": True, "task": known_fields(json.loads(data))}

    def op_matter_attorney(self, matter_id: str, request: str) -> dict[str, Any]:
        """Whose examples, base and rules the task takes (library_choice.decide): the matter's responsible
        attorney, read on the seat the drafting kind's way, checked against the seat's roster, unless the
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
        others_dir: str | None = None,
    ) -> dict[str, Any]:
        """The accepted base and examples of ``kind``; with ``whose`` (op_matter_attorney's), only the files
        that attorney's task takes, each kind of set's own or the firm's (library_choice.choose), recorded
        beside the examples. With nothing under ``kind``, ``kinds``: every kind name the library holds a base or an example under. ``others_dir``: the lead's own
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
            # No accepted base: the newest of the task's own examples is its base. It is still the firm's own
            # document, so nobody is asked; only no base and no example asks (the lay-out's own rule). A paper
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
        """The firm's wording and layout rules for this kind, the firm-wide ones and those of the task's attorney
        (``whose``, op_matter_attorney's, never whoever sent the request: a paralegal asking about an
        attorney's matter gets that attorney's rules). Without it, the requester's, the roster's by their
        email, as before the attorney was read. One numbered rules.txt (firm_rules.py). ``kind`` may be a library
        slot's name: its kind's rules. ``every``: the lead's, the other kinds' after them (firm_rules ``for_lead``).
        ``unread``: the task's attorney could not be read, and rules.txt says so. The lead's own Library folder takes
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
        from document_deliverables.seat.wire.seat import SshSeat

        seat = SshSeat(self.slug, probe=str(self.probe))
        seat.mark = self.mark  # its calls are this workspace's too
        return seat

    def _pull(self, matter_id: str, dest: str) -> list[dict[str, Any]]:
        """The whole matter's files fetched over https; each row carries its local ``path``."""
        from tasks.matter import pull  # pyright: ignore[reportMissingImports] - the task runner, from this checkout

        seat = self._ssh_seat()
        listed = [f for f in seat.list_files(matter_id) if not f.get("deleted")]
        targets = [pull.target(f) for f in listed]
        return pull.fetch_all(seat, matter_id, targets, Path(dest).parent / ".pull", lambda _line: None)

    def op_pull_matter(self, matter_id: str, dest: str) -> dict[str, Any]:
        """The matter's files in ``dest``, one copy: each download MOVED from the download folder, which is
        removed after and before (a killed attempt's cache names files already moved). Each exact name laid
        out is recorded beside ``dest`` (``file_marks.write_layout``). A file not fetched
        is answered by name and reason (``not_read``), never silent; a full disk ends ``no_space``. ``copies``: how
        many files were left out because another file laid out holds the same bytes."""
        shutil.rmtree(Path(dest).parent / ".pull", ignore_errors=True)
        rows = self._pull(matter_id, dest)
        folder = Path(dest)
        for old in folder.iterdir():  # a pull run again lays out afresh, never beside an earlier one
            shutil.rmtree(old) if old.is_dir() else old.unlink()
        laid, not_read, written = 0, [], []
        for row in rows:
            if row.get("ok") and row.get("path"):
                target = fit_name(folder, file_marks.laid_name(str(row["id"]), shown_name(row)))
                os.replace(row["path"], target)
                written.append((str(row["id"]), target.name))
                laid += 1
            elif not row.get("ok"):
                not_read.append({"name": shown_name(row), "why": why_not_read(row)})
        shutil.rmtree(folder.parent / ".pull", ignore_errors=True)
        # Every exact name laid out, beside the folder: the no-marks check holds these strings, and only these,
        # in a document the task makes (records_contract.file_marks.read_layout).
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
        from tasks.proof.readback import remote_sha  # pyright: ignore[reportMissingImports] - the task runner, from this checkout

        scratch = self.scratch
        try:
            return remote_sha(self._ssh_seat(), matter_id, file_id, scratch)
        finally:
            shutil.rmtree(scratch, ignore_errors=True)

    def op_stop(self, task: str) -> dict[str, Any]:
        argv = [
            self.layout["TASKS_PYTHON"],
            "-m",
            "tasks.stop",
            "drafting",
            task,
            "--by",
            BY,
            "--why",
            "answered by the workspace",
        ]
        done = self._root(argv)
        if done.returncode == NOT_YET_RECORDED:
            # Exit 3: the stop is requested and not yet read back (tasks/stop.py ``_read_back``); asking
            # again reads it back, or answers "already stopped" (exit 0).
            done = self._root(argv)
        if done.returncode != 0:
            return {"ok": False, "error": f"stop_exit_{done.returncode}"}
        # Exit 0 is also "already stopped by <someone>" and "already ended failed": only a stop read back
        # as the workspace's own (tasks/stop.py prints who stopped it) lets this task be delivered.
        lines = done.stdout.decode("utf-8", "replace").splitlines()
        ours = any(
            ln.startswith((f"after: state=stopped_by_smd by={BY} ", f"already stopped by {BY}:")) for ln in lines
        )
        return {"ok": True} if ours else {"ok": False, "error": "stopped_by_another"}

    def broker_env(self) -> str:
        """``<the daemon's socket variable>=<the seat's broker socket>``, for a root command that asks the broker."""
        from document_deliverables.seat.wire.seat_env import SOCKET_ENV

        return f"{SOCKET_ENV}={self.layout['BROKER_SOCKET']}"

    @contextmanager
    def _placed(self, path: str, data: bytes, owner: str = "") -> Iterator[bool]:
        """A file in the seat's /tmp for one command (root's, or ``owner``'s for the connector), removed when
        the call ends, whatever its end: a draft's bytes never wait there for the Machine's next restart."""
        give = f" && chown {owner} {path}" if owner else ""  # placed only when the whole write and the chown went
        # A put the seat refused says so (NOT_PLACED); one with no answer at all never reached the seat, as while a
        # release restarts it: the seat out of reach, asked again later, never "not placed" (unanswered_call).
        refused = f"{SENTINEL}NOT_PLACED"
        put = self._root(
            ["sh", "-c", f"umask 077; {{ cat > {path}{give}; }} || {{ echo {refused}; exit 1; }}"], stdin=data
        )
        try:
            if unanswered_call(put, refused.encode()):
                raise SeatUnreachable(PUT_UNANSWERED)
            yield put.returncode == 0
        finally:
            self._root(["rm", "-f", path])

    def op_measures(
        self, work_kind: str, task: str, limits: dict[str, Any], measures: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """A task's limits as they stood (and measurements), on its seat row (task_measures.py)."""
        argv = [self.layout["TASKS_PYTHON"], "-m", "tasks.task_measures", work_kind, task]
        argv += ["--limits", json.dumps(limits, sort_keys=True)]
        done = self._root(argv + (["--measures", json.dumps(measures, sort_keys=True)] if measures else []))
        try:
            got = json.loads(done.stdout.decode("utf-8", "replace").strip().splitlines()[-1])
        except (ValueError, IndexError):
            got = {}
        if done.returncode == 0 and isinstance(got, dict) and got.get("ok"):
            return {"ok": True, "written": bool(got.get("written"))}
        return {"ok": False, "error": f"measures_exit_{done.returncode}"}

    def op_deliver(self, task: str, record: dict[str, Any], confirm: str | None, notify: bool = True) -> dict[str, Any]:
        """The task's delivery recorded (dry run, or confirm with its digest). ``notify`` (the default) arms the
        delivery email; off, the delivery is recorded and nothing is sent (the caller sends its own line)."""
        path = f"/tmp/workrunner-record-{task}.json"
        with self._placed(path, json.dumps(record).encode()) as placed:
            if not placed:
                return {"ok": False, "error": "record_not_placed"}
            return self._deliver(task, path, confirm, notify)

    def _deliver(self, task: str, path: str, confirm: str | None, notify: bool = True) -> dict[str, Any]:
        argv = [self.layout["TASKS_PYTHON"], "-m", "tasks.drafting.deliver_by_smd", task, path, "--by", BY]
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

    def op_ask(self, task: str, request_ref: str, text: str, approved_by: str, confirm: str | None) -> dict[str, Any]:
        """The fixed question as an SMD note in the request's thread, through the broker's ``note_preview``
        and ``note_send`` (seat_notes.py, workspace_broker/note_send.py): the dry run's digest, or the send.

        The confirm run is ``note_send``: the broker records the note and sends its words itself, once per
        email and words, with no wake and no model. ``sent``, ``already_sent`` and ``unknown`` are asked:
        ``unknown`` is a send that was attempted and may have reached the firm, never resent (the seat records
        it ``unknown`` for a person, and the task's asked mark keeps ``unknown``), so it is never handed back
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


#: The take's own writes, for every kind of work whose take RealSeat answers (seat_take ``TakeOps``): a repeat of one
#: already made answers "already so" (workspace_take.py, exit 4) and writes nothing, so asking one again when it
#: never reached the seat is safe, like a read (``again``).
TAKE_WRITES = frozenset(
    f"{name.removeprefix('op_').removesuffix('_take')}_{verb}"
    for name in dir(RealSeat)
    if name.startswith("op_") and name.endswith("_take")
    for verb in TAKE_VERBS
    if verb != "progress"  # a stage note never blocks the sitting (sitting.py ``note``)
)
