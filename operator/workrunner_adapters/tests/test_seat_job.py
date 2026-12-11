"""The seat driver against a fake seat and a fake agent program: what it files, stops and sends, and in what order.

No seat, workspace or model is reached: every seat call goes to ``FakeSeat``,
which records the op and answers as the seat would, and the agent is the fake
command of test_rehearse_job.py.
"""

from __future__ import annotations

import hashlib
import os
import sys
from pathlib import Path
from typing import Any

from workrunner.ports.errors import ReceiverError
from workrunner_adapters import seat_job
from workrunner_adapters.tests.test_rehearse_job import FAKE
from workrunner_adapters.worker_cli import CliWorker

JOB = "01HZZZZZZZZZZZZZZZZZZZZZZZ"


class FakeSeat:
    def __init__(
        self,
        *,
        readback: str = "ok",
        examples: int = 1,
        ref: str = "",
        base: int = 1,
        klass: str = "discovery_response",
    ) -> None:
        self.ops: list[str] = []
        self.readback = readback
        self.examples, self.base = examples, base
        self.ref, self.klass = ref, klass

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        self.ops.append(f"{op}:{'confirm' if args.get('confirm') else 'dry'}" if op == "deliver" else op)
        if op == "envelope":
            job = {"job_id": JOB, "matter_id": "m-1", "matter_number": "M-1", "document_class": self.klass}
            job |= {"message_ref": self.ref} if self.ref else {}
            return {"ok": True, "job": {**job, "requester": "a@firm.example", "request_text": "responses please"}}
        if op == "matter_attorney":  # the matter's attorney, not whoever sent the request (library_choice.py)
            return {"ok": True, "whose": {"key": "lee park", "name": "Lee Park", "source": "matter"}}
        if op == "pull_matter":
            (Path(args["dest"]) / "Special Interrogatories.pdf").write_bytes(b"%PDF fake")
            return {"ok": True, "files": 1}
        if op == "library":
            for i in range(self.base):
                (Path(args["base_dir"]) / f"base-{i + 1}.docx").write_bytes(b"PK base")
            for i in range(self.examples):
                (Path(args["examples_dir"]) / f"examples-{i + 1}.docx").write_bytes(b"PK example")
            return {"ok": True, "base": self.base, "examples": self.examples}
        if op == "rules":
            assert args["whose"]["name"] == "Lee Park"  # the matter's attorney's rules, not the requester's
            Path(args["dest"]).write_text("Use the firm's caption.")
            return {"ok": True, "rules": True}
        if op == "voice":  # the same attorney's voice, laid out beside the examples (voice_inputs.py)
            assert args["whose"]["name"] == "Lee Park" and args["dest"].endswith("examples")
            return {"ok": True, "finals": 0, "codes": []}
        if op == "file":
            data = Path(args["path"]).read_bytes()
            sha = hashlib.sha256(data).hexdigest() if self.readback == "ok" else "mismatch"
            return {
                "ok": True,
                "folder_id": "fo-1",
                "file_id": f"fi-{len(self.ops)}",
                "name": args["name"],
                "bytes": len(data),
                "sha256": sha,
            }
        if op == "stop":
            return {"ok": True}
        if op == "deliver":
            return {"ok": True, "digest": "abc123" if not args["confirm"] else None}
        return {"ok": False, "error": "no_such_op"}


def _run(tmp: Path, seat: FakeSeat, mode: str) -> str:
    (tmp / "fake.py").write_text(FAKE)
    os.environ["FAKE_MODE"] = mode
    try:
        return seat_job.run_job(
            JOB,
            home_root=tmp / "workrunner",
            seat=seat,
            make_worker=lambda: CliWorker(f"{sys.executable} {tmp / 'fake.py'} {tmp}"),
            cap_usd=20.0,
        )
    finally:
        del os.environ["FAKE_MODE"]


def test_a_finished_job_files_once_then_stops_then_delivers_dry_run_then_confirm(tmp_path: Path) -> None:
    seat = FakeSeat()
    assert _run(tmp_path, seat, "ok") == "delivered"
    assert seat.ops == [
        "envelope",
        "matter_attorney",
        "pull_matter",
        "library",
        "rules",
        "voice",
        "file",
        "measures",
        "stop",
        "deliver:dry",
        "deliver:confirm",
    ]  # fmt: skip (``measures``: the cap the job ran under, on its seat row: workrunner_adapters/job_measures.py)


def test_a_question_for_the_firm_files_nothing_and_sends_nothing(tmp_path: Path) -> None:
    seat = FakeSeat()
    assert _run(tmp_path, seat, "missing") == "needs_smd:served_missing"
    assert not {"file", "stop", "deliver:dry", "deliver:confirm"} & set(seat.ops)


def test_a_filing_whose_read_back_differs_is_never_delivered(tmp_path: Path) -> None:
    seat = FakeSeat(readback="mismatch")
    end = _run(tmp_path, seat, "ok")
    assert end.startswith("help_")
    assert seat.ops.count("file") == 1 and "stop" not in seat.ops and not any(o.startswith("deliver") for o in seat.ops)


def test_a_second_run_after_delivery_files_and_sends_nothing(tmp_path: Path) -> None:
    first = FakeSeat()
    assert _run(tmp_path, first, "ok") == "delivered"
    again = FakeSeat()
    assert _run(tmp_path, again, "ok") == "already_delivered"
    assert again.ops == []


def test_a_filing_for_another_matter_is_refused_before_the_seat(tmp_path: Path) -> None:
    seat = FakeSeat()
    door = seat_job.SeatDoorway(seat=seat, matter="M-1", matter_id="m-1", folders={}, home=tmp_path)
    try:
        door.perform("1:1:file:x:file_document:0", "file_document", "M-2", {"matter": "M-2", "name": "x.docx"})
        raised = False
    except ReceiverError:
        raised = True
    assert raised and seat.ops == []


REF = "<request-1@firm.example>"
SENDS = {"file", "stop", "deliver:dry", "deliver:confirm"}
#: Every op that could put words in a firm's thread. The driver calls none of them; each test checks none was tried.
MESSAGES = {"ask", "note_send", "note_preview"}


def test_no_base_and_no_finished_example_is_held_for_smd_and_the_firm_is_sent_nothing(tmp_path: Path) -> None:
    """No client loops (2026-12-11): a drafting kind whose library holds no base and no finished example never asks
    in the attorney's thread, even with a thread to ask in; it is held for SMD before any paid run, and a second run
    of it sends nothing either. SMD's workspace builds it from the firm's nearest finals."""
    seat = FakeSeat(examples=0, base=0, ref=REF)
    assert _run(tmp_path, seat, "ok") == "needs_smd:library_empty"
    assert seat.ops == [
        "envelope",
        "matter_attorney",
        "pull_matter",
        "library",
        "rules",
        "voice",
        "measures",
    ]  # no ask, no filing, no stop, no delivery
    assert not (tmp_path / "checks").exists()  # no message and no paid run
    again = FakeSeat(examples=0, base=0, ref=REF)
    assert _run(tmp_path, again, "ok") == "needs_smd:library_empty"
    assert not (SENDS | MESSAGES) & set(again.ops)


def test_a_kinds_question_is_held_for_smd_and_never_asked_of_the_firm_across_two_runs(tmp_path: Path) -> None:
    """No client loops (an attorney at the firm, 2026-11-23): any message we cause in his thread asks nothing.
    The kind's declared question ends the job held for SMD, even with a thread to ask in; the next run reads
    the open question first and ends the same, with no matter pulled, no run and no message."""
    first = FakeSeat(ref=REF)
    assert _run(tmp_path, first, "missing") == "needs_smd:served_missing"
    assert not (SENDS | MESSAGES) & set(first.ops)
    assert not (tmp_path / "workrunner" / JOB / "asked.json").exists()
    again = FakeSeat(ref=REF)
    assert _run(tmp_path, again, "missing") == "needs_smd:served_missing"
    assert again.ops == ["envelope"]  # no matter, no run, no message


#: An agent that stops at its first draft on the question named in FAKE_NEED.
NEEDS = """\
import json, os, re, sys
from pathlib import Path
task = sys.stdin.read()
out = Path(re.search(r"Your out folder \\(write only here\\): (.+)", task).group(1).strip())
(out / "result.json").write_text(json.dumps({"documents": [], "need": os.environ["FAKE_NEED"]}))
print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "total_cost_usd": 0.25,
                  "permission_denials": []}))
"""


def _held(tmp: Path, seat: FakeSeat, need: str, cap_usd: float) -> str:
    (tmp / "needs.py").write_text(NEEDS)
    os.environ["FAKE_NEED"] = need
    try:
        return seat_job.run_job(
            JOB,
            home_root=tmp / "workrunner",
            seat=seat,
            make_worker=lambda: CliWorker(f"{sys.executable} {tmp / 'needs.py'}"),
            cap_usd=cap_usd,
        )
    finally:
        del os.environ["FAKE_NEED"]


def test_a_deposition_outline_short_a_witness_is_held_for_smd_twice_and_messages_nobody(tmp_path: Path) -> None:
    """A variation the fix was not built from: another kind (a deposition outline) and another of its declared
    questions (``witness_needed``), with a thread to ask in. Two runs in a row end ``needs_smd:witness_needed``
    and nothing is filed or sent to anyone; the second run does not run the kind again."""
    runs = []
    for _ in range(2):
        seat = FakeSeat(ref="<depo-request-7@lawfirm.example>", klass="depo_outline")
        runs.append((_held(tmp_path, seat, "witness_needed", 12.0), seat.ops))
    assert [end for end, _ in runs] == ["needs_smd:witness_needed", "needs_smd:witness_needed"]
    assert all(not (SENDS | MESSAGES) & set(ops) for _, ops in runs)
    assert runs[1][1] == ["envelope"]  # held: the open question read, nothing pulled or run


def test_a_job_held_for_an_example_goes_on_by_itself_once_the_library_holds_one(tmp_path: Path) -> None:
    """The one hold SMD clears without touching the job: the firm's library stocked with a base and an example.
    The next run answers the open question through the runner's own signal and delivers, messaging nobody."""
    first = FakeSeat()
    assert _held(tmp_path, first, "example_needed", 20.0) == "needs_smd:example_needed"
    assert not (SENDS | MESSAGES) & set(first.ops)
    shelf = FakeSeat(examples=0)
    assert _run(tmp_path, shelf, "ok") == "needs_smd:example_needed"  # not stocked yet: the library read, nothing else
    assert shelf.ops == ["envelope", "library"]
    stocked = FakeSeat()
    assert _run(tmp_path, stocked, "ok") == "delivered"
    assert not MESSAGES & set(stocked.ops)


def test_a_library_file_is_named_for_whose_it_is_and_the_kind_of_set() -> None:
    from workrunner_adapters.seat_calls import library_name

    assert library_name("base", 1, {"attorney": None}) == "base - firm - 1.docx"
    assert library_name("base", 2, {"attorney": "j.doe"}) == "base - j doe - 2.docx"
    named = library_name("examples", 3, {"attorney": "j.doe", "set_type": "special_interrogatories"})
    assert named == "example - special interrogatories - j doe - 3.docx"
    assert library_name("examples", 1, {"attorney": "../x", "set_type": None}) == "example - any set - x - 1.docx"


def test_a_chronology_base_and_example_in_the_ledger_are_laid_into_the_jobs_inputs(
    tmp_path: Path, monkeypatch: Any
) -> None:
    """The seat's ledger holding one ``medical_chronology`` base (contract ``styles``, as ``jobs library-stock
    --kind medical_chronology`` makes it) and one finished chronology (``example``): the chronology job's read
    answers one of each and lays each file under the name its kind expects. LIBRARY_SCRIPT runs here, not on
    a seat: only the ssh hop is replaced."""
    import json
    import subprocess

    from workrunner_adapters import seat_calls
    from workrunner_adapters.chron_waits import LIBRARY_KIND

    specs = tmp_path / "specs"
    (specs / "library" / "files").mkdir(parents=True)
    files = {"base": b"PK chronology base", "example": b"PK finished chronology", "memo": b"PK memo base"}
    sha = {k: hashlib.sha256(v).hexdigest() for k, v in files.items()}
    for k, v in files.items():
        (specs / "library" / "files" / f"{sha[k]}.docx").write_bytes(v)
    entry = {"attorney": None, "file_id": "f", "version": "filed", "accepted_by": "smd", "replaces": None}
    entries = [
        {**entry, "kind": LIBRARY_KIND, "contract": "styles", "sha256": sha["base"]},
        {**entry, "kind": LIBRARY_KIND, "contract": "example", "sha256": sha["example"]},
        {**entry, "kind": "memo", "contract": "styles", "sha256": sha["memo"]},
    ]
    (specs / "library" / "accepted.json").write_text(json.dumps({"version": 1, "entries": entries}))

    seat = seat_calls.RealSeat("hermes-example", Path(__file__).resolve().parents[3], log=lambda _line: None)

    def root(argv: list[str], stdin: bytes = b"") -> subprocess.CompletedProcess[bytes]:
        assert argv[:4] == ["python3", "-I", "-c", seat_calls.LIBRARY_SCRIPT] and argv[5] == LIBRARY_KIND
        here = [sys.executable, "-I", "-c", argv[3], str(specs), argv[5]]
        return subprocess.run(here, capture_output=True, check=True)  # noqa: S603 - this interpreter, a fixed script

    monkeypatch.setattr(seat, "_root", root)
    base_dir, examples_dir = tmp_path / "firm_base", tmp_path / "examples"
    base_dir.mkdir()
    examples_dir.mkdir()
    got = seat("library", {"kind": LIBRARY_KIND, "base_dir": str(base_dir), "examples_dir": str(examples_dir)})
    assert got == {"ok": True, "base": 1, "examples": 1}
    assert {p.name: p.read_bytes() for p in base_dir.iterdir()} == {"base - firm - 1.docx": files["base"]}
    assert {p.name: p.read_bytes() for p in examples_dir.iterdir()} == {
        "example - any set - firm - 1.docx": files["example"]
    }
