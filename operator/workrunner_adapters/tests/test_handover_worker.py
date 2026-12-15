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

    def __init__(
        self, *, klass: str = "", lane: str = "", matter: str = "m-1", base: str = "", follow_ups: list | None = None
    ) -> None:
        super().__init__(base=base)
        self.klass, self.lane, self.matter, self.follow_ups = klass, lane, matter, follow_ups

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        got = super().__call__(op, args)
        if op == "handover_row" and got.get("ok"):
            got["row"].update(kind="job_request", reason="request", refusal_code="", document_class=self.klass,
                              envelope={"lane": self.lane, **({"follow_ups": self.follow_ups}
                                                              if self.follow_ups is not None else {})},
                              delivered=[])  # fmt: skip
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


def _example(tmp: Path) -> None:
    """The firm's example as the work runner lays it out in the row's home (handover_job.lay_out)."""
    from packs.law_ca.tests import revise_support as docs

    folder = tmp / "workrunner" / OWED / "inputs" / "examples"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "examples-1 Responses.docx").write_bytes(docs.responses())


def _off_format() -> bytes:
    """An invented Word file set single-spaced and centred, unlike the firm's double-spaced example."""
    from packs.law_ca.tests import revise_support as docs

    p_pr = '<w:pPr><w:spacing w:line="240" w:lineRule="auto"/><w:jc w:val="center"/></w:pPr>'
    return docs.docx("".join(docs.para(docs.run(f"Invented paragraph {i}."), p_pr=p_pr) for i in range(8)))


def _result(tmp: Path, base: bytes, made: bytes | None = None, *, example: bool = True) -> tuple[Path, str]:
    from packs.law_ca.tests import revise_support as docs

    if example:
        _example(tmp)
    doc = tmp / "work" / "Responses.docx"
    doc.parent.mkdir(parents=True, exist_ok=True)
    doc.write_bytes(docs.responses() if made is None else made)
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


FOLLOW_UPS = [
    {"message_id": "<CAfu1@mail.firm.example>", "sender": "atty@firm.example", "at": "2026-12-15T01:00:00.000Z",
     "text": "Also add the invented section."},
    {"message_id": "<CAfu2@mail.firm.example>", "sender": "para@firm.example", "at": "2026-12-15T02:00:00.000Z",
     "text": "And the invented exhibit list."},
]  # fmt: skip


def test_a_result_that_names_every_follow_up_is_staged(tmp_path) -> None:
    path, sha = _result(tmp_path, b"the delivered draft")
    seat = RequestSeat(klass="memo", lane="drafting", base=sha, follow_ups=FOLLOW_UPS)
    result = {**json.loads(path.read_text()), "follow_ups": [f["message_id"] for f in FOLLOW_UPS]}
    home_root = tmp_path / "workrunner"
    assert handover_worker.stage_result(OWED, home_root=home_root, seat=seat, result=result) == handover_staged.ENDING
    assert not (home_root / OWED / handover_worker.SEND_BACK).exists()


def test_a_result_missing_a_follow_up_is_refused_and_the_worker_gets_its_words(tmp_path) -> None:
    """FALSIFIER: drop the follow-up check from stage_result and a document the firm asked to change is staged
    (then filed) without what the firm added."""
    path, sha = _result(tmp_path, b"the delivered draft")
    seat = RequestSeat(klass="memo", lane="drafting", base=sha, follow_ups=FOLLOW_UPS)
    result = {**json.loads(path.read_text()), "follow_ups": [FOLLOW_UPS[0]["message_id"]]}
    home_root = tmp_path / "workrunner"
    home = home_root / OWED
    assert (
        handover_worker.stage_result(OWED, home_root=home_root, seat=seat, result=result) == handover_worker.FOLLOW_UP
    )
    assert not (home / handover_staged.OUT / handover_staged.STAGED_JSON).exists()
    assert not {"file", "file_version"} & set(seat.ops) and seat.staged == 0
    written = (home / handover_worker.FOLLOW_UPS_FILE).read_text()
    assert "And the invented exhibit list." in written and "para@firm.example" in written
    assert "Also add the invented section." not in written  # only what the result left out
    assert (home / handover_worker.SEND_BACK).read_text().split() == [FOLLOW_UPS[1]["message_id"]]
    # A result with no follow_ups at all is refused the same way.
    bare = json.loads(path.read_text())
    assert handover_worker.stage_result(OWED, home_root=home_root, seat=seat, result=bare) == handover_worker.FOLLOW_UP
    # The worker takes it in: the next stage goes through.
    result["follow_ups"].append(FOLLOW_UPS[1]["message_id"])
    assert handover_worker.stage_result(OWED, home_root=home_root, seat=seat, result=result) == handover_staged.ENDING


def test_the_worker_rereads_the_rows_follow_ups_from_the_seat(tmp_path, capsys) -> None:
    """``follow-ups``: re-read from the seat and written to the row's home; stdout carries ids, never words."""
    home_root = tmp_path / "workrunner"
    seat = RequestSeat(lane="drafting", follow_ups=FOLLOW_UPS)
    assert handover_worker.read_follow_ups(OWED, home_root=home_root, seat=seat) == 0
    out = capsys.readouterr().out
    assert out.split() == ["FOLLOW_UPS", OWED, "2", *[f["message_id"] for f in FOLLOW_UPS]]
    assert "invented" not in out
    written = (home_root / OWED / handover_worker.FOLLOW_UPS_FILE).read_text()
    assert all(f["text"] in written for f in FOLLOW_UPS)
    assert not (home_root / OWED / handover_worker.SEND_BACK).exists()


def test_a_document_failing_the_format_check_is_not_staged_and_the_worker_gets_the_codes(tmp_path) -> None:
    """FALSIFIER: drop check_findings from handover_staged.stage and an off-format document is staged, then filed,
    though the firm was told its format is checked before anything is filed."""
    path, sha = _result(tmp_path, b"the delivered draft", _off_format())
    seat = RequestSeat(klass="memo", lane="drafting", base=sha)
    home = tmp_path / "workrunner" / OWED
    got = handover_worker.stage_result(OWED, home_root=home.parent, seat=seat, result=json.loads(path.read_text()))
    assert got == handover_staged.NOT_STAGED_CHECK
    assert not (home / handover_staged.OUT / handover_staged.STAGED_JSON).exists() and seat.staged == 0
    found = json.loads((home / handover_staged.CHECK_FILE).read_text())
    assert {f["code"] for f in found} == {"format_differs"} and {f["file"] for f in found} == {"Responses.docx"}
    assert (home / handover_worker.CHECK_SEND).exists()
    # Fixed in the firm's format: staged, and the findings go.
    from packs.law_ca.tests import revise_support as docs

    (tmp_path / "work" / "Responses.docx").write_bytes(docs.responses())
    got = handover_worker.stage_result(OWED, home_root=home.parent, seat=seat, result=json.loads(path.read_text()))
    assert got == handover_staged.ENDING and not (home / handover_staged.CHECK_FILE).exists()


class _StoppedSeat(RequestSeat):
    """The shape of a real workspace row: reason job_stopped, no document class (values invented)."""

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        got = super().__call__(op, args)
        if op == "handover_row" and got.get("ok"):
            got["row"].update(reason="job_stopped", kind="drafting_job_stopped", document_class="", envelope={})
        return got


@pytest.mark.parametrize(("klass", "lane", "reason"), [("memo", "drafting", "request"), ("", "", "job_stopped")])
def test_a_row_with_no_firm_example_ends_once_and_pages_never_loops(tmp_path, klass, lane, reason) -> None:
    """No example of the firm's laid out (the library read nothing; or a row of reason job_stopped with no class,
    inputs ready, 0 base files and 0 examples): the Word file would be checked against nothing, so it is never
    staged, and since the worker cannot fix that the row ends once, paged, with no send-back. FALSIFIER: drop the
    backstop from stage_result and the worker is sent back to the cap; drop the no-example finding in
    check_findings and it is staged unchecked."""
    path, sha = _result(tmp_path, b"the delivered draft", example=False)
    seat = (RequestSeat if reason == "request" else _StoppedSeat)(klass=klass, lane=lane, base=sha)
    home = tmp_path / "workrunner" / OWED
    (home / "inputs" / "base").mkdir(parents=True, exist_ok=True)
    (home / "inputs" / "examples").mkdir(parents=True, exist_ok=True)
    (home / "inputs" / ".ready").write_text("ready\n")
    if reason != "request":
        assert seat("handover_row", {"owed_id": OWED})["row"]["reason"] == "job_stopped"
    got = handover_worker.stage_result(OWED, home_root=home.parent, seat=seat, result=json.loads(path.read_text()))
    assert got.startswith("could_not:work_not_finished"), got
    assert seat.ended == "work_not_finished" and seat.ops.count("handover_end") == 1
    found = json.loads((home / handover_staged.CHECK_FILE).read_text())
    assert {"code": "check_unavailable", "file": "Responses.docx", "part": "format"} in found
    assert not (home / handover_worker.CHECK_SEND).exists()
    assert not (home / handover_staged.OUT / handover_staged.STAGED_JSON).exists() and seat.staged == 0


def test_a_rows_library_slot_rules_and_check_read_one_name() -> None:
    """The class; else the lane's own slot (chronology; a demand of a settled variant); else none."""
    from workrunner_adapters import chron_layout, demand_sitting

    name = handover_job.library_name
    assert name({"document_class": "memo", "envelope": {"lane": "drafting"}}) == "memo"
    assert name({"document_class": "", "envelope": {"lane": "medchron"}}) == chron_layout.LIBRARY_KIND
    pre = {"document_class": "", "envelope": {"lane": "demand", "variant": "pre_suit"}}
    assert name(pre) == demand_sitting.SLOT.format(variant="pre_suit")
    assert name({"document_class": "", "envelope": {"lane": "demand"}}) == ""  # variant not settled: none
    assert name({"document_class": "", "envelope": {}}) == ""


def test_a_follow_up_after_staging_blocks_the_finish_and_sends_the_worker_back(tmp_path) -> None:
    """FALSIFIER: drop _late_follow_ups from finish_handover and the document is filed without the follow-up."""
    path, sha = _result(tmp_path, b"the delivered draft")
    seat = RequestSeat(klass="memo", lane="drafting", base=sha, follow_ups=[])
    home_root = tmp_path / "workrunner"
    home = home_root / OWED
    out = home / handover_staged.OUT
    result = {**json.loads(path.read_text()), "follow_ups": []}
    assert handover_worker.stage_result(OWED, home_root=home_root, seat=seat, result=result) == handover_staged.ENDING
    seat.follow_ups = FOLLOW_UPS[:1]  # the firm writes again after the staging
    claims = tmp_path / "claims"
    got = finish_from.finish(OWED, out=out, home_root=home_root, seat=seat, claims=claims)
    assert got == handover_worker.FOLLOW_UP
    assert not {"file", "file_version"} & set(seat.ops) and seat.sends == 0
    assert (home / handover_worker.SEND_BACK).exists() and not (out / handover_staged.STAGED_JSON).exists()
    assert FOLLOW_UPS[0]["text"] in (home / handover_worker.FOLLOW_UPS_FILE).read_text()
    # Taken in and staged again: the finish files once and replies once.
    result["follow_ups"] = [FOLLOW_UPS[0]["message_id"]]
    assert handover_worker.stage_result(OWED, home_root=home_root, seat=seat, result=result) == handover_staged.ENDING
    assert finish_from.finish(OWED, out=out, home_root=home_root, seat=seat, claims=claims) == "delivered"
    assert seat.ops.count("file_version") == 1 and seat.sends == 1
