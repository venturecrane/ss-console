"""A kept case holds its request and documents beside its miss.json (``workrunner_adapters/case_keep.py``),
read from the firm's seat through the work runner's own seat calls, in the scorer's layout. Every id, word
and file here is invented; the seat is a stand-in answering the ops the keeper asks.

WHY (2026-12-10). The 62 cases on the workspace were kept as miss.json alone: ops-triage saves a miss with
its codes, so piece 0's scorer had nothing to run on.
"""

from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.tests import revise_support as docs
from workrunner_adapters import case_keep, handover_score

JOB = "01KTJ0BX0000000000000000B2"
PRIOR, WRONG, FINAL = docs.responses(), docs.brief(), docs.responses() + b"\0"


def _b(data: bytes, name: str = "x.docx") -> dict[str, str]:
    return {"name": name, "data": base64.b64encode(data).decode()}


class Seat:
    """The seat as the keeper asks it: ``case_job`` (the job's own record) and ``pull_files`` (by id)."""

    def __init__(self, job: dict[str, Any] | None = None, current: bytes | None = FINAL) -> None:
        self.job = job if job is not None else _revision()
        self.current, self.calls = current, []

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        self.calls.append(op)
        if op == "case_job":
            return self.job
        if op == "read_sha":
            if self.current is None:
                return {"ok": False, "error": "not_readable"}
            return {"ok": True, "sha256": hashlib.sha256(self.current).hexdigest(), "version": "V-7"}
        if op == "pull_files":
            if self.current is None:
                return {"ok": False, "error": "delivered_file_missing"}
            ((fid, name),) = args["files"].items()
            (Path(args["dest"]) / name).write_bytes(self.current)
            return {"ok": True, "sha256": {fid: hashlib.sha256(self.current).hexdigest()}}
        return {"ok": False, "error": "no_such_op"}


def _revision(**over: Any) -> dict[str, Any]:
    env = {"request_text": "Please change the answer to number 5 to Yes.", "matter_id": "M-1", "message_ref": "<m1@x>",
           "revise": {"files": [{"file_id": "F-1", "name": "Responses.docx"}]}}  # fmt: skip
    return {"ok": True, "envelope": {**env, **over}, "filed": [_b(PRIOR, "filed.docx")],
            "made": [_b(WRONG, "Responses.docx")], "filed_ids": []}  # fmt: skip


def _miss(root: Path, lane: str = "drafting", job: str = JOB) -> Path:
    case = root / lane / job
    case.mkdir(parents=True)
    (case / "miss.json").write_text(json.dumps({"lane": lane, "job": job, "kind": "discovery_response.revise"}))
    return case


def _pending(case: Path) -> dict[str, str]:
    path = case / "pending.json"
    return json.loads(path.read_text())["pending"] if path.exists() else {}


def test_a_case_saved_with_its_codes_gets_its_request_and_documents_in_the_scorers_layout(tmp_path) -> None:
    """FALSIFIER: keep the codes alone and the scorer counts the case no_documents, with nothing to run on."""
    case = _miss(tmp_path)
    case_keep.keep(case, Seat())
    assert (case / "request.txt").read_text() == "Please change the answer to number 5 to Yes."
    assert (case / "prior.docx").read_bytes() == PRIOR
    assert (case / "wrong-1.docx").read_bytes() == WRONG
    assert (case / "final.docx").read_bytes() == FINAL
    assert _pending(case) == {"label-wrong-1": "label_not_read"}  # what was wrong is read by a person first
    assert not list(case.glob(".*"))  # no fetch folder left behind


def test_keeping_again_is_idempotent_and_asks_the_seat_nothing_once_kept(tmp_path) -> None:
    case = _miss(tmp_path)
    case_keep.keep(case, Seat())
    before = {p.name: p.read_bytes() for p in case.iterdir() if p.name != "pending.json"}
    (case / "label-wrong-1.json").write_text(json.dumps({"code": "left_undone"}))
    again = Seat(current=b"changed since")
    case_keep.keep(case, again)
    assert again.calls == [] and _pending(case) == {}
    assert {p.name: p.read_bytes() for p in case.iterdir() if p.name in before} == before


def test_no_firm_final_yet_is_recorded_as_pending_with_why(tmp_path) -> None:
    """The matter's file still holds the job's own result (or the prior): no firm final exists yet."""
    for current, why in ((WRONG, "no_firm_final"), (PRIOR, "no_firm_final"), (None, "final_not_read")):
        case = _miss(tmp_path / why / str(len(current or b"")))
        case_keep.keep(case, Seat(current=current))
        assert not (case / "final.docx").exists()
        assert _pending(case)["final"] == why
    later = _miss(tmp_path / "later")
    case_keep.keep(later, Seat(current=WRONG))
    case_keep.keep(later, Seat(current=FINAL))  # the firm's final has come: the next keep takes it
    assert (later / "final.docx").read_bytes() == FINAL and "final" not in _pending(later)


@pytest.mark.parametrize(
    "answer, piece, why",
    [
        ({"ok": False, "error": "no_job"}, "case", "no_job"),
        (_revision(request_text=" "), "request", "request_text_missing"),
        ({**_revision(), "made": []}, "wrong", "no_job_result"),
        ({**_revision(), "filed": []}, "prior", "no_prior"),
        ({**_revision(), "made": [_b(WRONG), _b(PRIOR)]}, "case", "several_documents"),
    ],
)
def test_what_the_seat_cannot_give_is_pending_by_its_code(tmp_path, answer, piece, why) -> None:
    case = _miss(tmp_path)
    case_keep.keep(case, Seat(job=answer))
    assert _pending(case)[piece] == why


def test_a_new_draft_finds_its_final_by_the_file_id_it_filed(tmp_path) -> None:
    job = {"ok": True, "envelope": {"request_text": "Draft the brief.", "matter_id": "M-1"}, "filed": [],
           "made": [_b(WRONG, "Brief.docx")], "filed_ids": [{"file_id": "F-9", "name": "Brief.docx"}]}  # fmt: skip
    case = _miss(tmp_path)
    case_keep.keep(case, Seat(job=job))
    assert not (case / "prior.docx").exists() and "prior" not in _pending(case)
    assert (case / "final.docx").read_bytes() == FINAL


def test_a_lane_the_keeper_does_not_read_is_pending_and_the_seat_is_not_asked(tmp_path) -> None:
    case = _miss(tmp_path, lane="medchron")
    seat = Seat()
    case_keep.keep(case, seat)
    assert seat.calls == [] and _pending(case) == {"case": "lane_not_kept"}


def test_the_back_fill_keeps_every_case_and_says_counts_only(tmp_path, capsys) -> None:
    _miss(tmp_path, job="J1")
    _miss(tmp_path, job="J2")
    _miss(tmp_path, lane="medchron", job="J3")

    class ByJob(Seat):
        def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
            if op == "case_job":
                self.current = WRONG if args["job"] == "J2" else FINAL
            return super().__call__(op, args)

    counts = case_keep.back_fill(tmp_path, ByJob())
    assert counts["cases"] == 3 and counts["pending_label_not_read"] == 2 and counts["pending_no_firm_final"] == 1
    assert counts["pending_lane_not_kept"] == 1
    line = case_keep.line(counts)
    assert line.startswith("CASE_KEEP cases=3 ") and JOB not in line and "Please" not in line


def test_the_keeper_runs_on_a_workspace_only(tmp_path, monkeypatch) -> None:
    """Law 15: a client's documents are read on its own workspace, never on smd-ops or a laptop."""
    monkeypatch.delenv("OPS_SEAT_APP", raising=False)
    assert case_keep.main(["all", "--cases", str(tmp_path)]) == 2
    monkeypatch.setenv("OPS_SEAT_APP", "hermes-firm")
    monkeypatch.delenv("FLY_API_TOKEN", raising=False)
    assert case_keep.main(["all", "--cases", str(tmp_path)]) == 2


def test_the_scorer_counts_a_pending_case_as_pending_never_failed(tmp_path, monkeypatch) -> None:
    from packs.general.handover import checks as checks_mod
    from records_contract.filing_check import Checks

    monkeypatch.setattr(
        checks_mod, "pack_checks", lambda pack, ex, **_: Checks(format=lambda n, d, e: [], marks=lambda d: [])
    )
    done = _miss(tmp_path, job="J1")
    case_keep.keep(done, Seat())
    (done / "label-wrong-1.json").write_text(json.dumps({"code": "left_undone"}))
    case_keep.keep(done, Seat())
    for verdict, stem in (({"findings": [{"code": "left_undone"}]}, "wrong-1"), ({"findings": []}, "final")):
        (done / f"check-{stem}.json").write_text(json.dumps(verdict))
    waiting = _miss(tmp_path, job="J2")
    case_keep.keep(waiting, Seat(current=WRONG))
    counts = handover_score.score(tmp_path, "law_ca")
    assert counts["pending"] == 1 and counts["pending_no_firm_final"] == 1 and counts["no_documents"] == 0
    assert counts["wrong"] == 1 and counts["originals"] == 1 and handover_score.passed(counts)
    assert "pending=1" in handover_score.line(counts, "law_ca")


# -- the ids are the record of truth; the copies are a cache (the seat session, 2026-12-10) ------------------


def test_a_kept_case_records_the_ids_its_documents_came_from(tmp_path) -> None:
    case = _miss(tmp_path)
    case_keep.keep(case, Seat())
    refs = json.loads((case / "refs.json").read_text())
    assert refs["matter_id"] == "M-1" and refs["request_ref"] == "<m1@x>" and refs["job"] == JOB
    assert refs["final"] == {"file_id": "F-1", "version": "V-7", "sha256": hashlib.sha256(FINAL).hexdigest()}
    assert refs["prior"]["sha256"] == hashlib.sha256(PRIOR).hexdigest() and refs["prior"]["from"] == "seat_job"
    assert refs["wrong-1"]["sha256"] == hashlib.sha256(WRONG).hexdigest()
    assert refs["request"]["sha256"] == hashlib.sha256(b"Please change the answer to number 5 to Yes.").hexdigest()


def test_a_cleanup_never_breaks_a_case_its_documents_are_read_again_by_id(tmp_path) -> None:
    """FALSIFIER: trust the stored copies alone and a tidy that removes them loses the case for good."""
    case = _miss(tmp_path)
    case_keep.keep(case, Seat())
    (case / "label-wrong-1.json").write_text(json.dumps({"code": "left_undone"}))
    for name in ("request.txt", "prior.docx", "wrong-1.docx", "final.docx"):
        (case / name).unlink()
    seat = Seat()
    assert case_keep.keep(case, seat) == {}
    assert (case / "final.docx").read_bytes() == FINAL and (case / "prior.docx").read_bytes() == PRIOR
    assert (case / "wrong-1.docx").read_bytes() == WRONG and (case / "request.txt").exists()


def test_a_document_that_moved_since_it_was_kept_is_pending_never_swapped(tmp_path) -> None:
    case = _miss(tmp_path)
    case_keep.keep(case, Seat())
    (case / "final.docx").unlink()
    (case / "wrong-1.docx").unlink()
    moved = Seat(job={**_revision(), "made": [_b(b"rebuilt since", "Responses.docx")]}, current=b"edited again")
    pending = case_keep.keep(case, moved)
    assert pending["final"] == "final_moved" and pending["wrong-1"] == "document_moved"
    assert not (case / "final.docx").exists() and not (case / "wrong-1.docx").exists()


def test_the_scorer_reads_missing_documents_by_id_before_it_scores(tmp_path, monkeypatch) -> None:
    from packs.general.handover import checks as checks_mod
    from records_contract.filing_check import Checks

    monkeypatch.setattr(
        checks_mod, "pack_checks", lambda pack, ex, **_: Checks(format=lambda n, d, e: [], marks=lambda d: [])
    )
    case = _miss(tmp_path)
    case_keep.keep(case, Seat())
    (case / "label-wrong-1.json").write_text(json.dumps({"code": "left_undone"}))
    (case / "check-wrong-1.json").write_text(json.dumps({"findings": [{"code": "left_undone"}]}))
    (case / "check-final.json").write_text(json.dumps({"findings": []}))
    (case / "final.docx").unlink()
    counts = handover_score.score(tmp_path, "law_ca", fetch=lambda c: case_keep.keep(c, Seat()))
    assert counts["originals_accepted"] == 1 and handover_score.passed(counts)
    (case / "final.docx").unlink()
    gone = handover_score.score(tmp_path, "law_ca", fetch=lambda c: case_keep.keep(c, Seat(current=None)))
    assert gone["pending"] == 1 and gone["pending_final_not_read"] == 1


def test_the_seat_script_reads_the_jobs_own_record_and_nothing_outside_its_dir(tmp_path) -> None:
    """seat_cases CASE_SCRIPT, run here as the seat runs it, on an invented job dir."""
    import subprocess
    import sys

    from workrunner_adapters import seat_cases

    jd = tmp_path / "run" / "drafting-jobs" / JOB
    (jd / "data" / "units" / "a").mkdir(parents=True)
    (jd / "data" / "out").mkdir(parents=True)
    (jd / "data" / "runs" / "u").mkdir(parents=True)
    (jd / "envelope.json").write_text(json.dumps({"request_text": "Change number 5.", "matter_id": "M-1"}))
    (jd / "data" / "units" / "a" / "filed.docx").write_bytes(PRIOR)
    (jd / "data" / "out" / "Responses.docx").write_bytes(WRONG)
    (tmp_path / "elsewhere.docx").write_bytes(b"not this job's")
    rows = [{"name": "Responses.docx", "local_path": str(jd / "data" / "out" / "Responses.docx")},
            {"name": "x.docx", "local_path": str(tmp_path / "elsewhere.docx")}]  # fmt: skip
    (jd / "data" / "out" / "upload_manifest.json").write_text(json.dumps(rows))
    (jd / "data" / "runs" / "u" / "delivery.json").write_text(json.dumps({"files": [{"file_id": "F-9", "name": "R"}]}))
    argv = [sys.executable, "-I", "-c", seat_cases.CASE_SCRIPT, str(tmp_path / "run"), "drafting-jobs",
            "drafting-queue", JOB, str(seat_cases.MAX_BYTES)]  # fmt: skip

    def run(args: list[str]) -> dict[str, Any]:
        out = subprocess.run(args, capture_output=True, text=True, check=True).stdout  # noqa: S603 - the module's own seat script, run on invented files in tmp_path
        return json.loads(out.split("@@SEAT@@", 1)[1])

    got = run(argv)
    assert got["ok"] and got["envelope"]["request_text"] == "Change number 5."
    assert [base64.b64decode(r["data"]) for r in got["filed"]] == [PRIOR]
    assert [base64.b64decode(r["data"]) for r in got["made"]] == [WRONG]
    assert got["filed_ids"] == [{"file_id": "F-9", "name": "R"}]
    assert run([*argv[:-1], "10"]) == {"ok": False, "error": "too_large"}
    assert run([*argv[:7], "NOJOB", argv[-1]]) == {"ok": False, "error": "no_job"}
