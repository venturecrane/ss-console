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
        self, *, readback: str = "ok", examples: int = 1, ref: str = "", ask: str = "ok", base: int = 1
    ) -> None:
        self.ops: list[str] = []
        self.readback = readback
        self.examples, self.base = examples, base
        self.ref, self.ask = ref, ask
        self.asked: list[dict[str, Any]] = []

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        sends = op in ("deliver", "ask")
        self.ops.append(f"{op}:{'confirm' if args['confirm'] else 'dry'}" if sends else op)
        if op == "envelope":
            job = {"job_id": JOB, "matter_id": "m-1", "matter_number": "M-1", "document_class": "discovery_response"}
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
        if op == "ask":
            if self.ask == "refused":
                return {"ok": False, "error": "note_refused_2"}
            self.asked.append(args)
            return {"ok": True, "digest": "d1"} if not args["confirm"] else {"ok": True, "asked": "recorded"}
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
        "drafting_levers",  # the firm's switches, read once with the inputs (drafting_levers.py)
        "file",
        "measures",
        "stop",
        "deliver:dry",
        "deliver:confirm",
    ]  # fmt: skip (``measures``: the cap the job ran under, on its seat row: workrunner_adapters/job_measures.py)


def test_a_question_for_the_firm_files_nothing_and_sends_nothing(tmp_path: Path) -> None:
    seat = FakeSeat()
    assert _run(tmp_path, seat, "missing") == "needs_firm:served_missing"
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


def test_no_base_and_no_finished_example_waits_on_the_firm_with_nothing_filed_or_sent(tmp_path: Path) -> None:
    seat = FakeSeat(examples=0, base=0)
    assert _run(tmp_path, seat, "ok") == "needs_firm:example_needed"
    assert seat.ops == [
        "envelope",
        "matter_attorney",
        "pull_matter",
        "library",
        "rules",
        "voice",
        "drafting_levers",
        "measures",
    ]  # no filing, no stop, no delivery
    assert not (tmp_path / "checks").exists()  # and no paid run


REF = "<request-1@firm.example>"
SENDS = {"file", "stop", "deliver:dry", "deliver:confirm"}


def test_the_firm_is_asked_the_kinds_question_once_across_two_runs(tmp_path: Path) -> None:
    from workrunner.core import responses
    from workrunner.core.declaration import load

    first = FakeSeat(examples=0, base=0, ref=REF)
    assert _run(tmp_path, first, "ok") == "asked_firm:example_needed"
    assert first.ops[-2:] == ["ask:dry", "ask:confirm"] and not SENDS & set(first.ops)
    decl = load(seat_job.PACK_KINDS / "discovery_responses" / "kind.toml")
    assert first.asked[0]["text"] == responses.NEED_PREFIX + responses.question_text(decl, "example_needed")
    assert first.asked[0]["request_ref"] == REF and first.asked[1]["confirm"] == "d1"
    again = FakeSeat(examples=0, base=0, ref=REF)
    assert _run(tmp_path, again, "ok") == "asked_firm:example_needed"
    assert again.ops == ["envelope", "library"]  # the library read alone: no voice until an example comes, no run


def test_examples_but_no_base_takes_the_newest_example_as_its_base_and_asks_nobody(tmp_path: Path) -> None:
    """A kind whose library holds two finished examples and no accepted base: the job runs on the firm's own
    document, nobody is asked, and it is delivered."""
    seat = FakeSeat(examples=2, base=0, ref=REF)
    assert _run(tmp_path, seat, "ok") == "delivered"
    assert seat.asked == [] and not any(o.startswith("ask") for o in seat.ops)
    assert not (tmp_path / "workrunner" / JOB / "asked.json").exists()


def test_a_refused_dry_run_sends_nothing_and_leaves_it_to_smd(tmp_path: Path) -> None:
    seat = FakeSeat(examples=0, base=0, ref=REF, ask="refused")
    assert _run(tmp_path, seat, "ok") == "needs_firm:example_needed"
    assert "ask:dry" in seat.ops and "ask:confirm" not in seat.ops and not SENDS & set(seat.ops)
    assert not (tmp_path / "workrunner" / JOB / "asked.json").exists()


def test_an_example_added_later_answers_the_question_and_the_job_is_delivered(tmp_path: Path) -> None:
    assert _run(tmp_path, FakeSeat(examples=0, base=0, ref=REF), "ok") == "asked_firm:example_needed"
    later = FakeSeat(examples=1, ref=REF)
    assert _run(tmp_path, later, "ok") == "delivered"
    assert later.ops == ["envelope", "library", "voice", "file", "measures", "stop", "deliver:dry", "deliver:confirm"]


def test_a_request_with_no_graph_id_on_the_seat_sends_no_note(monkeypatch: Any) -> None:
    import subprocess

    from workrunner_adapters import seat_calls

    seat = seat_calls.RealSeat("hermes-example", Path(__file__).resolve().parents[3], log=lambda _line: None)
    ran: list[list[str]] = []

    def root(argv: list[str], stdin: bytes = b"") -> subprocess.CompletedProcess[bytes]:
        ran.append(argv)
        return subprocess.CompletedProcess(argv, 0, b'@@SEAT@@{"ok": true, "graph_id": ""}\n', b"")

    monkeypatch.setattr(seat, "_root", root)
    args = {"job": JOB, "request_ref": REF, "text": "t", "approved_by": "w"}
    assert seat("ask", {**args, "confirm": None}) == {"ok": False, "error": "no_request_email"}
    assert len(ran) == 1 and "jobs.note_by_smd" not in ran[0]  # the index read only: no text placed, no note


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
