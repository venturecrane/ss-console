"""A dry sitting: the real driver's own sitting against the seat, writing nothing to it.

Run twice on the same seat and the same stand-in agents, once for real and once dry: the dry one makes no
seat write of any kind (every op the seat saw is a read) and leaves in its out folder the same documents the
real one filed. Once on the stand-in kind, once on the law pack's REAL kind with the shared fictional matter
(packs/law_ca/tests/fixtures/chronology) laid out as the seat would pull it.
"""

from __future__ import annotations

import argparse
import io
import json
import subprocess
import time
import zipfile
from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.tests import chron_support as kind
from document_deliverables.support import dry_sitting, seat_chron_task, seat_task, seat_take
from document_deliverables.support.tests.chron_fakes import TASK, ChronSeat, FakeTools, FakeWorker
from document_deliverables.support.tests.test_real_kind_case import KindAgents

STAND_IN = Path(__file__).parent / "chron_kind"


def _args(out: Path, **over: Any) -> argparse.Namespace:
    base = {"task_id": TASK, "out": str(out), "cap_usd": 450.0, "worker": "subscription", "ask_file": None}
    base |= {k: None for k in ("matter", "matter_number", "client", "birth_date", "chronology_file_id")}
    return argparse.Namespace(**{**base, "revise": False, **over})


def _real(tmp: Path, seat: ChronSeat, make: Any) -> str:
    return seat_task.run_task(TASK, home_root=tmp / "real", seat=seat, make_worker=make, cap_usd=20.0)


def _same_documents(real: ChronSeat, out: Path) -> None:
    dry = {p.name: p.read_bytes() for p in (out / "filed").iterdir()}
    assert dry.keys() == real.filed.keys() and dry.keys()
    for name, data in real.filed.items():
        if name.endswith(".docx") and zipfile.is_zipfile(io.BytesIO(data)):
            assert kind.text_of(dry[name]) == kind.text_of(data), name  # the same words; a zip's times may differ
        else:
            assert dry[name] == data, name


def test_a_dry_sitting_makes_no_seat_write_and_leaves_what_a_real_one_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(seat_task, "PACK_KINDS", STAND_IN)
    monkeypatch.setattr(seat_chron_task.chron_records, "Poppler", FakeTools)
    real = ChronSeat()
    assert _real(tmp_path, real, FakeWorker) == "delivered"
    seen = ChronSeat()
    line = dry_sitting.run(_args(tmp_path / "dry"), seen, FakeWorker)
    assert line["ending"] == "delivered"
    assert set(seen.ops) <= dry_sitting.READ_OPS, set(seen.ops) - dry_sitting.READ_OPS  # not one write reached it
    writes = (tmp_path / "dry" / "seat-writes.log").read_text().splitlines()
    assert writes[0].endswith(f"tasks.medchron.workspace_task take {TASK} --by workrunner")
    assert any(" --confirm " in w and "deliver_by_smd" in w for w in writes)
    record = json.loads((tmp_path / "dry" / "record.json").read_text())
    assert record["read"] == real.delivered["record"]["read"] and record["cents"] == real.delivered["record"]["cents"]
    assert (
        json.loads((tmp_path / "dry" / "score.json").read_text())["pages_read"] == 5
    )  # every page of the two files read
    _same_documents(real, tmp_path / "dry")


def _recorder() -> None:
    """The seat recorder's code, as the workspace's tasks venv holds it (it needs the connector and httpx)."""
    import sys

    for rel in ("connectors/smokeball", "connectors/_sdk"):
        path = str(Path(__file__).resolve().parents[3] / rel)
        if path not in sys.path:
            sys.path.append(path)
    pytest.importorskip("httpx", reason="the recorder's dependencies are the jobs venv's")
    pytest.importorskip("tasks.medchron.deliver_by_smd")


def test_a_record_the_recorder_would_refuse_is_caught_in_the_dry_sitting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _recorder()
    from tasks.hand_delivery import Refused
    from tasks.medchron import deliver_by_smd

    def refuse(rec: Any, covered: Any) -> Any:
        raise Refused("record.read: a covered file with no pages read")

    monkeypatch.setattr(seat_task, "PACK_KINDS", STAND_IN)
    monkeypatch.setattr(seat_chron_task.chron_records, "Poppler", FakeTools)
    monkeypatch.setattr(deliver_by_smd, "_read_pages", refuse)
    line = dry_sitting.run(_args(tmp_path / "dry"), ChronSeat(), FakeWorker)
    assert line["ending"] == "deliver_refused_locally"  # the seat's recorder would refuse it
    assert "no pages read" in (tmp_path / "dry" / "record-refused.txt").read_text()


def test_a_sitting_on_the_subscription_records_its_pages_at_no_cost(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The workspace's agent runs on SMD's subscription: the record carries 0 cents and its pages, and the
    # seat's recorder takes it (and flags it ``pages_debit``, so its pages debit at 0 cents).
    _recorder()
    monkeypatch.setattr(seat_task, "PACK_KINDS", STAND_IN)
    monkeypatch.setattr(seat_chron_task.chron_records, "Poppler", FakeTools)
    line = dry_sitting.run(_args(tmp_path / "dry"), ChronSeat(), lambda: _subscription(FakeWorker(cost=4_000_000)))
    assert line["ending"] == "delivered", line
    record = json.loads((tmp_path / "dry" / "record.json").read_text())
    assert record["cents"] == 0 and record["metered"] is False and sum(len(r["pages"]) for r in record["read"]) == 5


def test_a_metered_sitting_that_reports_no_cost_is_refused_as_before(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The release window: a workspace still on the metered wrapper, a run that reported no cost. Its pages
    # were read on the firm's key with the cost unreported: the seat's recorder refuses it, as it always did.
    _recorder()
    monkeypatch.setattr(seat_task, "PACK_KINDS", STAND_IN)
    monkeypatch.setattr(seat_chron_task.chron_records, "Poppler", FakeTools)
    line = dry_sitting.run(_args(tmp_path / "dry"), ChronSeat(), lambda: FakeWorker(cost=0))
    assert line["ending"] == "deliver_refused_locally", line
    assert json.loads((tmp_path / "dry" / "record.json").read_text())["metered"] is True
    assert "metered run" in (tmp_path / "dry" / "record-refused.txt").read_text()


def _subscription(worker: FakeWorker) -> FakeWorker:
    worker.metered = False  # type: ignore[attr-defined]  # the walled agent: settled at 0 metered micros
    return worker


# -- the real kind on the shared fictional matter -----------------------------------------------------


def _fixture_pdf(f: dict[str, Any]) -> bytes:
    """One fixture file as the seat would hand it: each page's text layer, and what its picture shows."""
    texts, images = [], []
    for p in f["pages"]:
        text = (kind.FIXTURE / p["text"]).read_text() if p.get("text") else ""
        texts.append(text if p["has_text_layer"] else "")
        images.append((kind.FIXTURE / p["image"]).read_text() if p.get("image") else text)
    return json.dumps({"pages": texts, "images": images}).encode()


class FixtureSeat(ChronSeat):
    def matter(self) -> dict[str, tuple[str, bytes]]:
        return {f"f{n}": (f["file"], _fixture_pdf(f)) for n, f in enumerate(kind.manifest("new")["files"], 1)}

    def op_matter_listing(self, matter_id: str) -> dict[str, Any]:
        rows = [
            {"id": k, "name": n, "ext": "", "size": len(d), "folderId": "fo-records"}
            for k, (n, d) in self.matter().items()
        ]
        return {"ok": True, "files": rows}


class FixtureTools(FakeTools):
    def render(self, pdf: Path, page: int, dest: Path) -> None:
        self.rendered.append((pdf.name, page))
        dest.write_text(json.loads(pdf.read_bytes())["images"][page - 1])


def test_the_real_kind_dry_on_the_fixture_writes_nothing_and_files_what_the_real_sitting_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(seat_chron_task.chron_records, "Poppler", FixtureTools)
    real = FixtureSeat()
    assert _real(tmp_path, real, lambda: KindAgents("new")) == "delivered"
    seen = FixtureSeat()
    started = time.monotonic()
    line = dry_sitting.run(_args(tmp_path / "dry"), seen, lambda: KindAgents("new"))
    assert line["ending"] == "delivered", line
    assert set(seen.ops) <= dry_sitting.READ_OPS
    _same_documents(real, tmp_path / "dry")
    score = json.loads((tmp_path / "dry" / "score.json").read_text())
    assert score["pages_read"] == kind.KEY["new"]["pages_read"] and score["rows"] == len(kind.KEY["new"]["visits"])
    assert score["left_out"] == {"other_patient": 1} and time.monotonic() - started < 60


def test_the_command_line_takes_a_task_or_a_matter_and_builds_the_brokers_envelope_shape() -> None:
    common = ["--dry", "--seat-app", "hermes-firm", "--repo", "/repo", "--out", "/out"]
    by_task = dry_sitting.build_parser().parse_args([TASK, *common])
    assert by_task.task_id == TASK and by_task.worker == "stub"  # no paid call unless asked (stub_worker.py)
    by_matter = dry_sitting.build_parser().parse_args(
        [*common, "--matter", "m-1", "--matter-number", "FX-0412", "--client", "Dana  Whitcombe",
         "--birth-date", "1984-03-17", "--ask-file", "/ask.txt", "--revise", "--chronology-file-id", "c-1"]
    )  # fmt: skip
    env = dry_sitting.synthetic_envelope(by_matter)
    assert env["units"] == [
        {"unit": "whitcombe", "client_name": "Dana Whitcombe", "surname": "Whitcombe", "name_token": "Whitcombe",
         "dob": "03/17/1984"}
    ]  # fmt: skip
    assert env["matter"]["number"] == "FX-0412" and env["update"]["chronology_file_id"] == "c-1"


def test_a_task_no_queue_holds_ends_envelope_not_found_and_never_raises(tmp_path: Path) -> None:
    """A dry sitting of an id the seat keeps nowhere (2026-12-13, the first field replay): every queue says so,
    or a kind's read comes back ok with no envelope; the sitting ends ``envelope_not_found``, a declared ending,
    never ``KeyError: 'job'``."""

    def seat(op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op == "envelope":
            return {"ok": False, "error": "not_queued"}
        return {"ok": True} if op.endswith("_envelope") else {"ok": False, "error": "no_such_op"}

    line = dry_sitting.run(_args(tmp_path / "dry", task_id="01JNOWHERENOWHERENOWHERENO"), seat, FakeWorker)
    assert line["ending"] == "envelope_not_found"


def test_every_work_kinds_envelope_read_is_a_read_in_a_dry_sitting() -> None:
    """A kind's envelope op the dry seat did not know was answered as a write ("ok", no envelope): the class
    behind the field KeyError. Each kind's envelope read passes through as a read."""
    from document_deliverables.support.sitting_work_kinds import WORK_KIND_TASKS

    assert {work_kind.envelope_op for work_kind in WORK_KIND_TASKS} | {"envelope"} <= dry_sitting.READ_OPS


class _PastChronSeat(ChronSeat):
    """A past chronology: the seat's daemon claimed it, so its queue file is gone and only its task dir keeps it."""

    def op_chron_envelope(self, task: str) -> dict[str, Any]:
        return {"ok": False, "error": "not_queued"}

    def op_kept_envelope(self, task: str, envelope_op: str = "envelope") -> dict[str, Any]:
        return (
            {"ok": True, "task": self.envelope()}
            if envelope_op == "chron_envelope"
            else {"ok": False, "error": "not_queued"}
        )


def test_a_hand_run_dry_sitting_of_a_past_chronology_is_refused_by_finish_from(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review of #4608: a dry sitting reads a claimed task's dir copy (a dry read only), and its manifest says the
    task was not waiting then: ``--finish-from`` never files it. A waiting task's dry run stays finishable."""
    from document_deliverables.support import finish_from

    monkeypatch.setattr(seat_task, "PACK_KINDS", STAND_IN)
    monkeypatch.setattr(seat_chron_task.chron_records, "Poppler", FakeTools)
    line = dry_sitting.run(_args(tmp_path / "past"), _PastChronSeat(), FakeWorker)
    assert line["ending"] == "delivered", line
    past = json.loads((tmp_path / "past" / dry_sitting.FINISH).read_text())
    assert past["dry"] is True and past["waiting_at_dry"] is False
    assert finish_from.check_outputs(TASK, tmp_path / "past") == "finish_not_waiting_at_dry"
    assert dry_sitting.run(_args(tmp_path / "waiting"), ChronSeat(), FakeWorker)["ending"] == "delivered"
    waiting = json.loads((tmp_path / "waiting" / dry_sitting.FINISH).read_text())
    assert waiting["waiting_at_dry"] is True and isinstance(finish_from.check_outputs(TASK, tmp_path / "waiting"), dict)


class _WorkKind:
    """A kind row standing in for the chronology's, to see which task the table runs."""

    work_kind, envelope_op, envelope_file = "chron", "chron_envelope", "fake-envelope.json"

    def kept(self, home: Path) -> bool:
        return False

    def run(self, task_id: str, **kw: Any) -> str:
        return f"resumed:{kw['envelope']['task_id']}"


@pytest.mark.parametrize(
    ("take", "want", "released"),
    [({"ok": True, "already": True}, "resumed:01JPAUSED", False),  # the workspace's own paused take: resumes
     ({"ok": False, "error": "take_refused"}, None, False),  # the seat's daemon claimed it: not ours
     ({"ok": True}, None, True)],  # a fresh take this check made: given back, never run
)  # fmt: skip
def test_a_live_sitting_resumes_only_a_task_the_workspace_itself_holds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, take: dict[str, Any], want: str | None, released: bool
) -> None:
    from document_deliverables.support import sitting_work_kinds

    monkeypatch.setattr(sitting_work_kinds, "WORK_KIND_TASKS", (_WorkKind(),))
    ops: list[str] = []

    def seat(op: str, args: dict[str, Any]) -> dict[str, Any]:
        ops.append(op)
        if op == "kept_envelope":
            return {"ok": True, "task": {"task_id": "01JPAUSED"}}
        if op == "chron_take":
            return take
        return {"ok": False, "error": "not_queued"}  # no queue holds it: the queue file moved at the take

    end, got = sitting_work_kinds.run_work_kind(
        "01JPAUSED", home=tmp_path, seat=seat, make_worker=FakeWorker, cap_usd=1.0
    )
    assert end == want
    if want is None:
        assert got == {"ok": False, "error": "not_queued"}  # seat_task ends envelope_not_queued
    assert ("chron_release" in ops) is released


def test_a_past_requests_work_kind_reads_are_dry_reads(tmp_path: Path) -> None:
    seen: list[tuple[str, dict[str, Any]]] = []

    def seat(op: str, args: dict[str, Any]) -> dict[str, Any]:
        seen.append((op, args))
        return {"ok": False, "error": "inputs_refused:not_waiting"}

    dry = dry_sitting.DrySeat(seat, tmp_path)
    for op in ("demand_inputs", "negotiation_plan"):
        dry(op, {"task": "01JX"})
    assert [a.get("dry") for _op, a in seen] == [True, True]
    assert dry.refusals[0] == {"op": "demand_inputs", "error": "inputs_refused:not_waiting"}


def test_a_real_envelope_read_is_the_queues_alone_and_the_task_dir_copy_is_a_dry_read_only(tmp_path: Path) -> None:
    """Review of #4608: the copy a drafting task's dir keeps exists only once the seat's daemon claimed the task. A
    real sitting's or a finish's envelope read is the queue's alone (a claimed task is never drafted or filed
    again); only the dry sitting, replaying a past request, reads that copy (``kept_envelope``)."""
    from document_deliverables.support.seat_calls import RealSeat

    seat = RealSeat.__new__(RealSeat)
    seat.layout = {"DRAFTING_QUEUE": "/q", "TASKS_RUN": "/run"}
    seat.log = lambda _line: None  # type: ignore[method-assign]
    files = {"/run/drafting-jobs/01JKEPT/envelope.json": b'{"task_id": "01JKEPT", "document_class": "memo"}'}
    seat._read_file = lambda path: files.get(path)  # type: ignore[method-assign]
    assert seat.op_envelope("01JKEPT") == {"ok": False, "error": "not_queued"}  # claimed by the seat: not ours
    assert seat.op_kept_envelope("01JKEPT") == {"ok": True, "task": {"task_id": "01JKEPT", "document_class": "memo"}}
    dry = dry_sitting.DrySeat(seat, tmp_path)
    assert dry("envelope", {"task": "01JKEPT"})["task"]["task_id"] == "01JKEPT"  # the dry sitting's read only
    assert dry("envelope", {"task": "01JGONE"}) == {"ok": False, "error": "not_queued"}


def test_a_demand_inputs_refusal_is_its_fixed_code() -> None:
    """The demand reader refuses as the plan readers do (``code``), read by the one helper."""
    from document_deliverables.support.seat_demand import DemandOps

    out = '{"ok": false, "error": "refused", "why": "job 01JX is failed", "code": "not_waiting"}\n'

    class Seat(DemandOps):
        layout = {"TASKS_PYTHON": "/py"}

        def _root(self, argv: list[str]) -> subprocess.CompletedProcess[bytes]:
            return subprocess.CompletedProcess(argv, 2, out.encode(), b"")

    assert Seat().op_demand_inputs("01JX") == {"ok": False, "error": "inputs_refused:not_waiting"}


def test_a_seat_on_a_release_before_its_dry_reads_says_so_never_unreachable() -> None:
    """Until the seat runs a release with ``--dry``, the reader's argparse refuses it on stderr: named as such."""
    done = subprocess.CompletedProcess(["x"], 2, b"", b"error: unrecognized arguments: --dry\n")
    assert seat_take.dry_unknown(done) == {"ok": False, "error": "dry_read_unknown"}
    assert seat_take.dry_unknown(subprocess.CompletedProcess(["x"], 2, b"", b"")) is None
