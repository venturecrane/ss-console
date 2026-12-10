"""Piece 0's scorer (``handover_score.py``): code scores the check against real wrong results and delivered
originals. Here every case is invented (``packs/law_ca/tests/revise_support.py``); the real ones are the
firm's kept cases, on its workspace."""

from __future__ import annotations

import json
import os
from functools import partial
import tempfile
from pathlib import Path

import pytest

from packs.general.handover import checks as checks_mod
from packs.law_ca.tests import revise_support as docs
from records_contract.filing_check import Checks
from workrunner_adapters import handover_score

CLEAN = {"findings": []}
LEFT = {"findings": [{"code": "left_undone", "file": "wrong-1.docx"}]}


def _case(root: Path, name: str, *, wrong_check: dict | None = LEFT, final_check: dict | None = CLEAN,
          label: str | None = "left_undone") -> Path:  # fmt: skip
    case = root / name
    case.mkdir(parents=True)
    (case / "request.txt").write_text("Please change the answer to number 5 to Yes.")
    (case / "prior.docx").write_bytes(docs.responses())
    (case / "final.docx").write_bytes(docs.responses())
    (case / "wrong-1.docx").write_bytes(docs.brief())
    if label is not None:
        (case / "label-wrong-1.json").write_text(json.dumps({"code": label}))
    for stem, verdict in (("final", final_check), ("wrong-1", wrong_check)):
        if verdict is not None:
            (case / f"check-{stem}.json").write_text(json.dumps(verdict))
    return case


@pytest.fixture
def merged(monkeypatch):
    """The shared check's parts as they will be once #4496 and #4508 merge: here, passing stand-ins."""
    parts = Checks(format=lambda n, d, e: [], marks=lambda d: [])
    monkeypatch.setattr(checks_mod, "pack_checks", lambda pack, ex, **_: parts)


def test_the_bar_is_every_wrong_refused_and_every_original_accepted(tmp_path, merged) -> None:
    _case(tmp_path, "c1")
    _case(tmp_path, "c2")
    counts = handover_score.score(tmp_path, "law_ca")
    assert handover_score.passed(counts)
    assert handover_score.line(counts, "law_ca").startswith(
        "HANDOVER_SCORE PASS cases=2 no_documents=0 wrong=2 wrong_refused=2"
    )
    assert handover_score.main([str(tmp_path)]) == 0


@pytest.mark.parametrize(
    "over",
    [
        {"wrong_check": CLEAN},  # one wrong result accepted
        {"final_check": LEFT},  # one delivered original refused
        {"label": None},  # a wrong result read first and fitting no code: the list is short
        {"label": "looked_odd"},
        {"wrong_check": None},  # not read: a miss, never a pass
    ],
)
def test_one_miss_fails_the_piece(tmp_path, merged, over) -> None:
    """FALSIFIER: score an unread or an unlabelled case as passing and the piece passes on nothing."""
    _case(tmp_path, "c1")
    _case(tmp_path, "c2", **over)
    assert not handover_score.passed(handover_score.score(tmp_path, "law_ca"))
    assert handover_score.main([str(tmp_path)]) == 1


def test_while_the_shared_check_is_unmerged_every_original_is_refused_and_it_says_so(tmp_path, monkeypatch) -> None:
    """The pack supplies neither part (as before #4496 and #4508 merge), whatever has merged since."""
    monkeypatch.setattr(checks_mod, "pack_checks", lambda pack, ex, **_: Checks())
    _case(tmp_path, "c1")
    counts = handover_score.score(tmp_path, "law_ca")
    assert counts["originals_refused"] == 1 and not handover_score.passed(counts)
    assert "shared_check=unavailable:format,marks" in handover_score.line(counts, "law_ca")


def test_no_cases_is_a_fail_never_a_pass(tmp_path, merged) -> None:
    assert not handover_score.passed(handover_score.score(tmp_path, "law_ca"))


# -- the workspace's $0 proof, 2026-12-10: 3 of 3 wrong refused, 0 of 5 of the firm's finals accepted ---------


class _Worker:
    """The walled agent as the scorer calls it: records what reached its folders and answers ``verdict``."""

    def __init__(self, verdict: dict | None = CLEAN) -> None:
        self.verdict, self.tasks, self.seen = verdict, [], {}

    def run(self, key: str, task: dict):
        self.tasks.append(task)
        inputs = Path(task["inputs_dir"])
        self.seen = {str(p.relative_to(inputs)): p.read_bytes() for p in inputs.rglob("*") if p.is_file()}
        if self.verdict is not None:
            (Path(task["out_dir"]) / "check.json").write_text(json.dumps(self.verdict))

        class Reply:
            ok = self.verdict is not None

        return Reply()


def test_the_second_read_runs_in_a_folder_the_walled_wrapper_takes_never_tmp(tmp_path) -> None:
    """FALSIFIER: lay the read's folders out under the system's temp folder and the wrapper refuses every
    one (workrunner-agent: real directories under /home/ops/workrunner/ only), so --read reads nothing."""
    case = _case(tmp_path / "cases", "c1", final_check=None)
    root = tmp_path / "workrunner" / "score"
    worker = _Worker()
    verdict = handover_score.run_read(case, "final", work_root=root, worker=worker)
    assert verdict == CLEAN and json.loads((case / "check-final.json").read_text()) == CLEAN
    (task,) = worker.tasks
    for key in ("inputs_dir", "out_dir"):
        assert Path(task[key]).is_relative_to(root.resolve()) and task[key] == os.path.realpath(task[key])
    assert not any(root.iterdir())  # the read's folder goes with the read
    assert handover_score.WORK_ROOT == Path.home() / "workrunner" / "score"
    assert not handover_score.WORK_ROOT.is_relative_to(Path(tempfile.gettempdir()))


def test_main_takes_the_work_folder(tmp_path, merged, monkeypatch) -> None:
    _case(tmp_path / "cases", "c1", final_check=None)
    roots: list[Path] = []

    def read(case, stem, *, work_root, worker=None):
        roots.append(work_root)
        return CLEAN

    monkeypatch.setattr(handover_score, "run_read", read)
    handover_score.main([str(tmp_path / "cases"), "--read", "--work-dir", str(tmp_path / "w")])
    assert set(roots) == {tmp_path / "w"}


def test_the_second_read_is_given_the_ask_and_the_document(tmp_path) -> None:
    case = _case(tmp_path / "cases", "c1", final_check=None)
    worker = _Worker()
    handover_score.run_read(case, "final", work_root=tmp_path / "w", worker=worker)
    assert worker.seen["request/request.txt"] == (case / "request.txt").read_bytes()
    assert worker.seen["made/final.docx"] == (case / "final.docx").read_bytes()
    assert worker.seen["delivered/prior.docx"] == (case / "prior.docx").read_bytes()
    assert "cannot_read" in worker.tasks[0]["brief"]


@pytest.mark.parametrize("broken", ["request", "made"])
def test_a_missing_input_is_cannot_read_never_left_undone(tmp_path, merged, broken) -> None:
    """FALSIFIER: hand the checker an empty request or a document with no text and it judges the ask
    left undone; code finds the missing input first, and no agent is asked."""
    case = _case(tmp_path / "cases", "c1", final_check=None)
    if broken == "request":
        (case / "request.txt").write_text("  \n")
    else:
        (case / "final.docx").write_bytes(b"not a word file")
    worker = _Worker(LEFT)
    verdict = handover_score.run_read(case, "final", work_root=tmp_path / "w", worker=worker)
    assert worker.tasks == [] and not (case / "check-final.json").exists()
    assert [f["code"] for f in verdict["findings"]] == ["cannot_read"]
    reader = partial(handover_score.run_read, work_root=tmp_path / "w", worker=worker)
    counts = handover_score.score(tmp_path / "cases", "law_ca", reader)
    assert counts["originals_cannot_read"] == 1 and counts["originals_refused"] == 0
    assert not handover_score.passed(counts)


@pytest.mark.parametrize("verdict", [{}, {"findings": "none"}, {"findings": [{"code": "cannot_read"}]}])
def test_a_verdict_that_judged_nothing_is_counted_cannot_read_never_refused(tmp_path, merged, verdict) -> None:
    """FALSIFIER: count an unreadable verdict as a refusal and every wrong result is refused on nothing."""
    _case(tmp_path, "c1", wrong_check=verdict)
    counts = handover_score.score(tmp_path, "law_ca")
    assert counts["wrong_cannot_read"] == 1 and counts["wrong_refused"] == 0 and not handover_score.passed(counts)


def test_a_mark_the_filing_scrub_cleans_does_not_refuse_a_firm_final(tmp_path, monkeypatch) -> None:
    parts = Checks(
        format=lambda n, d, e: [], marks=lambda d: ["SMD"] if b"SMD-MARK" in d else [],
        ready=lambda d: d.replace(b"SMD-MARK", b""),
    )  # fmt: skip
    monkeypatch.setattr(checks_mod, "pack_checks", lambda pack, ex, **_: parts)
    case = _case(tmp_path, "c1")
    (case / "final.docx").write_bytes(docs.responses() + b"SMD-MARK")
    assert handover_score.score(tmp_path, "law_ca")["originals_accepted"] == 1


# -- the kept cases as ops-case-save keeps them: <cases>/<lane>/<job>/miss.json ------------------------------


def _miss(root: Path, lane: str, job: str, **codes: str) -> Path:
    case = root / lane / job
    case.mkdir(parents=True)
    (case / "miss.json").write_text(json.dumps({"lane": lane, "job": job, **codes}))
    return case


def test_the_kept_cases_are_read_where_ops_case_save_keeps_them(tmp_path, merged) -> None:
    """FALSIFIER: read only the top folder's children as cases and ~/cases (lane folders, each a folder of
    jobs) scores nothing at all."""
    cases = tmp_path / "cases"
    for job in ("J1", "J2"):
        kept = _miss(cases, "drafting", job, kind="discovery_response.revise", code="stopped_by_smd")
        scored = _case(tmp_path / "src", job)
        for f in scored.iterdir():
            (kept / f.name).write_bytes(f.read_bytes())
    counts = handover_score.score(cases, "law_ca")
    assert counts["cases"] == 2 and counts["wrong"] == 2 and counts["originals"] == 2
    assert handover_score.passed(counts)


def test_a_case_kept_as_its_miss_json_alone_is_counted_and_fails_the_bar(tmp_path, merged) -> None:
    """ops-triage saves a miss with its codes only (no job copy, no final): such a case is counted
    ``no_documents``, never dropped and never a pass."""
    cases = tmp_path / "cases"
    _miss(cases, "drafting", "J1", kind="discovery_set", code="stopped_by_smd")
    _miss(cases, "medchron", "J2", code="audit_unrepaired")
    counts = handover_score.score(cases, "law_ca")
    assert counts["cases"] == 2 and counts["no_documents"] == 2 and not handover_score.passed(counts)
    assert "cases=2 no_documents=2" in handover_score.line(counts, "law_ca")
    assert handover_score.main([str(cases)]) == 1


def test_a_cases_kind_from_its_miss_json_reaches_the_shared_check(tmp_path, monkeypatch) -> None:
    kinds: list[str] = []

    def parts(pack, ex, *, kind=""):
        kinds.append(kind)
        return Checks(format=lambda n, d, e: [], marks=lambda d: [])

    monkeypatch.setattr(checks_mod, "pack_checks", parts)
    kept = _miss(tmp_path / "cases", "drafting", "J1", kind="revise_discovery_set")
    for f in _case(tmp_path / "src", "J1").iterdir():
        (kept / f.name).write_bytes(f.read_bytes())
    handover_score.score(tmp_path / "cases", "law_ca")
    assert set(kinds) == {"discovery_set"}
