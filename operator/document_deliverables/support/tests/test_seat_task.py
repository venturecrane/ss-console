"""The seat driver against a fake seat: a document task is never run here, and what it reads and files for the rest.

No seat, workspace or model is reached: every seat call goes to ``FakeSeat``, which records the op and answers
as the seat would.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Any

from document_deliverables.runs.ports.errors import ReceiverError
from document_deliverables.support import work_kind_queues, sitting_work_kinds
from document_deliverables.coordinator import seat_task
from document_deliverables.support import chron_waits
from document_deliverables.seat.calls.seat_doorway import SeatDoorway

TASK = "01HZZZZZZZZZZZZZZZZZZZZZZZ"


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
            task = {"task_id": TASK, "matter_id": "m-1", "matter_number": "M-1", "document_class": "discovery_response"}
            task |= {"message_ref": self.ref} if self.ref else {}
            return {"ok": True, "task": {**task, "requester": "a@firm.example", "request_text": "responses please"}}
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


def test_a_document_task_offered_here_ends_named_and_touches_nothing(tmp_path: Path) -> None:
    """The firm's workspace roles make documents: one offered to this driver all the same is held by its name,
    with its envelope read and nothing laid out, run, filed, stopped or sent."""

    def no_worker() -> Any:
        raise AssertionError("a document job asked for a model")

    for given in ("discovery_response", "memo", "a_class_added_later"):

        class Other(FakeSeat):
            def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
                got = super().__call__(op, args)
                if op == "envelope":
                    got["task"]["document_class"] = given
                return got

        seat = Other()
        end = seat_task.run_task(TASK, home_root=tmp_path / given, seat=seat, make_worker=no_worker, cap_usd=20.0)
        assert end == f"kind_not_built:{given}" and seat.ops == ["envelope"]


def _undriven() -> dict[str, str]:
    """Every kind queue no driver takes, and what its task is called: read from the two tables."""
    driven = {work_kind.envelope_op for work_kind in sitting_work_kinds.WORK_KIND_TASKS}
    return {op: work_kind_queues.queue_kind(op) for op in work_kind_queues.WORK_KIND_QUEUES if op not in driven}


def _queued_in(holds: str) -> tuple[list[str], Any]:
    ops: list[str] = []

    def seat(op: str, args: dict[str, Any]) -> dict[str, Any]:
        ops.append(op)
        return {"ok": True, "task": {"task_id": TASK}} if op == holds else {"ok": False, "error": "not_queued"}

    return ops, seat


def test_a_task_in_a_queue_no_driver_takes_ends_by_its_kind(tmp_path: Path, monkeypatch: Any) -> None:
    """A demand has its own queue and no document class: it ended ``envelope_not_found``. One rule for every
    queue the seat has and no driver takes, a kind of work whose driver goes later included."""
    assert _undriven() == {"demand_envelope": "demand_letter"}
    monkeypatch.setitem(
        work_kind_queues.WORK_KIND_QUEUES, "later_envelope", work_kind_queues.WORK_KIND_QUEUES["demand_envelope"]
    )
    monkeypatch.setattr(
        sitting_work_kinds, "WORK_KIND_TASKS", sitting_work_kinds.WORK_KIND_TASKS[:1]
    )  # the other drivers removed too
    undriven = _undriven()
    assert set(undriven) >= {"demand_envelope", "negotiation_envelope", "later_envelope"}
    for op, kind in undriven.items():
        ops, seat = _queued_in(op)
        end = seat_task.run_task(TASK, home_root=tmp_path / op, seat=seat, make_worker=lambda: None, cap_usd=1.0)
        assert end == f"kind_not_built:{kind}", op
        assert all(o.endswith("envelope") for o in ops)  # read only: nothing taken, run, filed, stopped or sent


def test_a_task_no_queue_holds_is_still_not_found(tmp_path: Path) -> None:
    _ops, seat = _queued_in("no queue")
    end = seat_task.run_task(TASK, home_root=tmp_path, seat=seat, make_worker=lambda: None, cap_usd=1.0)
    assert end == "envelope_not_found"


def test_an_example_that_arrives_later_keeps_its_attorney_and_its_voice(tmp_path: Path) -> None:
    """The library read again for a task waiting on an example (chron_waits.py): nothing changes until one comes;
    then the run's folders hold the new files and the voice read beside them, for the attorney first chosen.
    FALSIFIER: move only the Word files and the task goes on with the old folder's voice."""
    inputs = tmp_path / "inputs"
    for name in ("base", "examples"):
        (inputs / name).mkdir(parents=True)
    (inputs / ".ready").write_text("")
    (inputs / "examples" / "old.txt").write_text("the folder as it was")
    (inputs / chron_waits.WHOSE).write_text(json.dumps({"key": "lee park", "name": "Lee Park", "source": "matter"}))
    task = {"task_id": TASK, "document_class": "medical_chronology"}
    empty = FakeSeat(examples=0, base=0)
    assert chron_waits.example_arrived(empty, task, inputs) is False
    assert empty.ops == ["library"] and (inputs / "examples" / "old.txt").exists()  # the library alone, each poll
    later = FakeSeat()
    assert chron_waits.example_arrived(later, task, inputs) is True
    assert later.ops == ["library", "voice"]  # its voice for the same attorney (FakeSeat checks the name)
    assert (inputs / "examples" / "examples-1.docx").exists() and (inputs / "base" / "base-1.docx").exists()
    assert not (inputs / "examples" / "old.txt").exists()


def test_a_filing_for_another_matter_is_refused_before_the_seat(tmp_path: Path) -> None:
    seat = FakeSeat()
    door = SeatDoorway(seat=seat, matter="M-1", matter_id="m-1", folders={}, home=tmp_path)
    try:
        door.perform("1:1:file:x:file_document:0", "file_document", "M-2", {"matter": "M-2", "name": "x.docx"})
        raised = False
    except ReceiverError:
        raised = True
    assert raised and seat.ops == []


REF = "<request-1@firm.example>"


def test_a_request_with_no_graph_id_on_the_seat_sends_no_note(monkeypatch: Any) -> None:
    import subprocess

    from document_deliverables.seat.calls import seat_calls

    seat = seat_calls.RealSeat("hermes-example", Path(__file__).resolve().parents[4], log=lambda _line: None)
    ran: list[list[str]] = []

    def root(argv: list[str], stdin: bytes = b"") -> subprocess.CompletedProcess[bytes]:
        ran.append(argv)
        return subprocess.CompletedProcess(argv, 0, b'@@SEAT@@{"ok": true, "graph_id": ""}\n', b"")

    monkeypatch.setattr(seat, "_root", root)
    args = {"task": TASK, "request_ref": REF, "text": "t", "approved_by": "w"}
    assert seat("ask", {**args, "confirm": None}) == {"ok": False, "error": "no_request_email"}
    assert len(ran) == 1 and "jobs.note_by_smd" not in ran[0]  # the index read only: no text placed, no note


def test_a_library_file_is_named_for_whose_it_is_and_the_kind_of_set() -> None:
    from document_deliverables.seat.calls.seat_calls import library_name

    assert library_name("base", 1, {"attorney": None}) == "base - firm - 1.docx"
    assert library_name("base", 2, {"attorney": "j.doe"}) == "base - j doe - 2.docx"
    named = library_name("examples", 3, {"attorney": "j.doe", "set_type": "special_interrogatories"})
    assert named == "example - special interrogatories - j doe - 3.docx"
    assert library_name("examples", 1, {"attorney": "../x", "set_type": None}) == "example - any set - x - 1.docx"


def test_a_chronology_base_and_example_in_the_ledger_are_laid_into_the_tasks_inputs(
    tmp_path: Path, monkeypatch: Any
) -> None:
    """The seat's ledger holding one ``medical_chronology`` base (contract ``styles``, as ``jobs library-stock
    --kind medical_chronology`` makes it) and one finished chronology (``example``): the chronology task's read
    answers one of each and lays each file under the name its kind expects. LIBRARY_SCRIPT runs here, not on
    a seat: only the ssh hop is replaced."""
    import subprocess

    from document_deliverables.seat.calls import seat_calls
    from document_deliverables.support.chron_waits import LIBRARY_KIND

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

    seat = seat_calls.RealSeat("hermes-example", Path(__file__).resolve().parents[4], log=lambda _line: None)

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
