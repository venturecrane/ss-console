"""A job request passed on at intake (reason ``request``) goes straight to the monitor agent's worker: the work
runner lays out its inputs and its kind's own cap and runs no model (handover_worker.prepare), and the worker's
result is staged through the held seat and filed once by the checked finish (handover_worker.stage_result,
finish_from lane ``handover``). Every value is invented."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from workrunner.core.declaration import load
from workrunner_adapters import finish_from, handover_job, handover_staged, handover_worker
from workrunner_adapters.tests.test_handover_job import OWED
from workrunner_adapters.tests.test_handover_staged import RowSeat


class RequestSeat(RowSeat):
    """The row as the seat answers a job request passed on at intake."""

    def __init__(self, *, klass: str = "", lane: str = "", matter: str = "m-1", base: str = "") -> None:
        super().__init__(base=base)
        self.klass, self.lane, self.matter = klass, lane, matter

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        got = super().__call__(op, args)
        if op == "handover_row" and got.get("ok"):
            got["row"].update(kind="job_request", reason="request", refusal_code="", document_class=self.klass,
                              envelope={"lane": self.lane}, delivered=[])  # fmt: skip
        return got


@pytest.fixture(autouse=True)
def _inbox(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv(handover_staged.INBOX_ENV, str(tmp_path / "inbox"))
    return tmp_path / "inbox"


def _no_model():
    raise AssertionError("a job request never runs the walled general kind")


def _run(tmp: Path, seat: RowSeat) -> str:
    return handover_job.run_job(
        OWED, home_root=tmp / "workrunner", seat=seat, make_worker=_no_model, pack="law_ca", cap_usd=20.0
    )


def _kind_cap(kind: str) -> float:
    return load(handover_worker.PACK_KINDS / kind / "kind.toml").cap_micros / 1_000_000


@pytest.mark.parametrize(
    ("klass", "lane", "kind"),
    [("memo", "drafting", "legal_memo"), ("", "demand", "demand_letter"), ("", "", "")],
)
def test_a_request_row_runs_no_model_and_goes_to_the_monitor_with_its_kinds_cap(tmp_path, klass, lane, kind) -> None:
    """FALSIFIER: drop the ``request`` branch from run_job and the walled run starts (``_no_model`` raises)."""
    seat = RequestSeat(klass=klass, lane=lane)
    assert _run(tmp_path, seat) == handover_worker.ENDING
    home = tmp_path / "workrunner" / OWED
    assert (home / "inputs" / "request" / handover_job.flow.REQUEST_FILES[0]).read_text().strip()
    want = _kind_cap(kind) if kind else handover_job.DEFAULT_CAP_USD
    assert float((home / handover_worker.CAP_FILE).read_text()) == pytest.approx(want)
    assert not {"file", "file_version", "handover_deliver", "handover_end"} & set(seat.ops)
    if kind == "demand_letter":
        assert want != handover_job.DEFAULT_CAP_USD  # a known kind's own cap, not the general one


def test_the_other_reasons_still_take_the_walled_run(tmp_path) -> None:
    seat = RowSeat()  # reason change_to_filed
    with pytest.raises(AssertionError, match="never runs the walled"):
        _run(tmp_path, seat)


def _result(tmp: Path, base: bytes) -> tuple[Path, str]:
    doc = tmp / "work" / "Responses.docx"
    doc.parent.mkdir(parents=True, exist_ok=True)
    doc.write_bytes(base + b" revised")
    sha = hashlib.sha256(base).hexdigest()
    path = tmp / "work" / "result.json"
    path.write_text(
        json.dumps({"form": "revision", "files": [{"path": str(doc), "revises": "fi-0", "base_sha256": sha}]})
    )
    return path, sha


def test_a_worker_result_is_staged_then_filed_once_by_the_checked_finish(tmp_path) -> None:
    path, sha = _result(tmp_path, b"the delivered draft")
    seat = RequestSeat(klass="memo", lane="drafting", base=sha)
    result = json.loads(path.read_text())
    home_root = tmp_path / "workrunner"
    assert handover_worker.stage_result(OWED, home_root=home_root, seat=seat, result=result) == handover_staged.ENDING
    assert not {"file", "file_version"} & set(seat.ops) and seat.sends == 0 and seat.staged == 1
    out = home_root / OWED / handover_staged.OUT
    staged = json.loads((out / handover_staged.STAGED_JSON).read_text())
    assert staged["record"]["form"] == "revision" and "new version" in staged["reply"]
    # Staged once: a second stage changes nothing.
    assert handover_worker.stage_result(OWED, home_root=home_root, seat=seat, result=result) == handover_staged.ENDING
    claims = tmp_path / "claims"
    assert finish_from.finish(OWED, out=out, home_root=home_root, seat=seat, claims=claims) == "delivered"
    assert seat.ops.count("file_version") == 1 and seat.sends == 1
    again = finish_from.finish(OWED, out=out, home_root=home_root, seat=seat, claims=claims)
    assert again == "already_delivered" and seat.ops.count("file_version") == 1 and seat.sends == 1


def test_a_result_the_reply_cannot_word_or_a_filing_with_no_matter_is_not_staged(tmp_path) -> None:
    home_root = tmp_path / "workrunner"
    asks = {"form": "answer", "answer": [{"sentence": "Can you send the file?", "page": 2, "file_name": "Notice.txt"}]}
    got = handover_worker.stage_result(OWED, home_root=home_root, seat=RequestSeat(), result=asks)
    assert got == "not_staged:unworded"
    path, _sha = _result(tmp_path, b"x")
    no_matter = RequestSeat(matter="")
    got = handover_worker.stage_result(OWED, home_root=home_root, seat=no_matter, result=json.loads(path.read_text()))
    assert got == "not_staged:no_matter"
    assert not (home_root / OWED / handover_staged.OUT / handover_staged.STAGED_JSON).exists()


def test_a_request_rows_worker_stops_at_its_kinds_wall_or_the_rows_deadline(tmp_path) -> None:
    """``stop_by``: the kind's own wall (``[limits] wall_s``, else the work runner's general wall) from now, or the
    row's deadline on the seat, whichever comes first. FALSIFIER: drop STOP_FILE from prepare and bin/ops-monitor
    lets a worker run on a row the seat has already swept could-not."""
    from workrunner_adapters import seat_job

    seat = RequestSeat(lane="medchron")
    assert _run(tmp_path, seat) == handover_worker.ENDING
    written = int((tmp_path / "workrunner" / OWED / handover_worker.STOP_FILE).read_text())
    row = {"envelope": {"lane": "medchron"}, "deadline_at": ""}
    assert handover_worker.wall_s(row) == seat_job.WALL_S  # the chronology kind declares no wall of its own
    assert handover_worker.stop_by(row, 1000.0) == 1000 + seat_job.WALL_S
    soon = {**row, "deadline_at": "1970-01-01T00:30:00.000Z"}  # the seat's deadline comes first
    assert handover_worker.stop_by(soon, 1000.0) == 1800
    assert written > 0
    walled = tmp_path / "kinds" / "medical_chronology"
    walled.mkdir(parents=True)
    src = (handover_worker.PACK_KINDS / "medical_chronology" / "kind.toml").read_text()
    (walled / "kind.toml").write_text(src + "\n[limits]\nwall_s = 600\n")
    assert handover_worker.wall_s(row, tmp_path / "kinds") == 600  # a kind's own declared wall governs
