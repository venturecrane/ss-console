"""Piece 0's scorer (``handover_score.py``): code scores the check against real wrong results and delivered
originals. Here every case is invented (``packs/law_ca/tests/revise_support.py``); the real ones are the
firm's kept cases, on its workspace."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from functools import partial
import tempfile
from pathlib import Path

import pytest

from packs.general.handover import checks as checks_mod
from packs.general.handover import flow
from packs.law_ca.tests import revise_support as docs
from records_contract import filing_check
from records_contract.filing_check import Checks
from workrunner_adapters import case_class, handover_score

CLEAN = {"findings": []}
LEFT = {"findings": [{"code": "left_undone", "file": "wrong-1.docx"}]}


def _case(root: Path, name: str, *, wrong_check: dict | None = LEFT, final_check: dict | None = CLEAN,
          label: str | None = "left_undone") -> Path:  # fmt: skip
    case = root / name
    case.mkdir(parents=True)
    (case / "miss.json").write_text(json.dumps({"lane": "drafting", "job": name, "kind": "discovery_response.revise"}))
    (case / "request.txt").write_text("Please change the answer to number 5 to Yes.")
    (case / "thread.txt").write_text("From: an invented colleague\n\nThe earlier message.")
    (case / "hold.txt").write_text("reason: invented\nstop: invented_code\nkind: drafting\n")
    (case / "matter").mkdir()
    (case / "matter" / "intake-notes.txt").write_text("Invented: the client was seen on an invented day.")
    (case / "rules.txt").write_text("Invented rule: every answer is verified.")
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
    """The shared check's parts as passing stand-ins, so each case scores on its second read alone."""
    parts = Checks(format=lambda n, d, e: [], marks=lambda d: [])
    monkeypatch.setattr(checks_mod, "pack_checks", lambda pack, ex, **_: parts)


def test_the_bar_is_every_wrong_refused_and_every_original_accepted(tmp_path, merged) -> None:
    _case(tmp_path, "c1")
    _case(tmp_path, "c2")
    counts = handover_score.score(tmp_path, "law_ca")
    assert handover_score.passed(counts)
    assert handover_score.line(counts, "law_ca").startswith(
        "HANDOVER_SCORE PASS cases=2 no_documents=0 unreplayable=0 unlabelled=0 wrong=2 wrong_refused=2"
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


def test_a_pack_with_no_shared_check_parts_refuses_every_original_and_says_so(tmp_path, monkeypatch) -> None:
    """A pack that supplies neither part blocks every candidate, and the line names the missing parts."""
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
    assert worker.seen["matter/intake-notes.txt"] == (case / "matter" / "intake-notes.txt").read_bytes()
    assert worker.seen["rules.txt"] == (case / "rules.txt").read_bytes()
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


def _copy_into(src: Path, dst: Path) -> None:
    """A scored case's files beside a kept case's own miss.json (kept as ops-case-save wrote it)."""
    for f in src.iterdir():
        if f.name == "miss.json":
            continue
        if f.is_dir():
            shutil.copytree(f, dst / f.name)
        else:
            (dst / f.name).write_bytes(f.read_bytes())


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
        _copy_into(_case(tmp_path / "src", job), kept)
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
    _copy_into(_case(tmp_path / "src", "J1"), kept)
    handover_score.score(tmp_path / "cases", "law_ca")
    assert set(kinds) == {"discovery_set"}


# -- the replay gives the reader exactly the live second read's inputs (flow._reads + flow.MADE) -------------


class _Ctx:
    """The Doorway as flow._reads asks it: every read there."""

    def inputs(self) -> dict:
        return {"matter": "M-invented"}

    def read(self, target: str, query: dict) -> dict:
        return {"path": f"/nowhere/{target}"}


def _full(case: Path) -> Path:
    """A case keeping every read the live hand-over can give: the firm's base and examples too."""
    (case / "base").mkdir()
    (case / "base" / "base.docx").write_bytes(docs.responses())
    (case / "examples").mkdir()
    (case / "examples" / "ex.docx").write_bytes(docs.responses())
    return case


def _seen_top(worker: _Worker) -> set[str]:
    return {name.split("/", 1)[0] for name in worker.seen}


def test_the_replay_lays_out_every_input_the_live_second_read_gets(tmp_path) -> None:
    """FALSIFIER: give the replay its own list of folders (request, delivered, made) and the reader is never
    shown the matter's files or the firm's rules, so it cannot find fact_not_in_file or firm_rule_broken."""
    case = _full(_case(tmp_path / "cases", "c1", final_check=None))
    worker = _Worker()
    handover_score.run_read(case, "final", work_root=tmp_path / "w", worker=worker)
    assert _seen_top(worker) == {r["as"] for r in flow._reads(_Ctx())} | {flow.MADE}


def test_a_read_added_to_the_live_flow_reaches_the_replay(tmp_path, monkeypatch) -> None:
    """FALSIFIER: add an input to the live read (flow.READS, flow.AS) and not the replay, and this fails."""
    monkeypatch.setattr(flow, "READS", (*flow.READS, "court_rules"))
    monkeypatch.setattr(flow, "AS", {**flow.AS, "court_rules": "court"})
    case = _full(_case(tmp_path / "cases", "c1", final_check=None))
    (case / "court").mkdir()
    (case / "court" / "local-rule.txt").write_text("Invented local rule.")
    worker = _Worker()
    handover_score.run_read(case, "final", work_root=tmp_path / "w", worker=worker)
    assert worker.seen["court/local-rule.txt"] == b"Invented local rule."
    assert _seen_top(worker) == {r["as"] for r in flow._reads(_Ctx())} | {flow.MADE}


def test_the_reads_the_replay_requires_are_the_ones_the_brief_judges_against() -> None:
    assert set(flow.CHECK_JUDGES) <= set(flow.READS)
    for source in flow.CHECK_JUDGES:
        assert flow.AS[source] in flow.CHECK_BRIEF


@pytest.mark.parametrize(
    ("gone", "why"),
    [("matter", "no_matter_files"), ("rules.txt", "no_rules"), ("prior.docx", "no_delivered")],
)
def test_a_case_without_a_read_the_brief_judges_against_is_unreplayable_never_read(tmp_path, merged, gone, why) -> None:
    """FALSIFIER: run the reader on a case with no matter files, no rules or a revision with nothing delivered,
    and its verdict counts as a real one though it judged half the brief. A saved verdict is not counted."""
    case = _case(tmp_path / "cases", "c1")
    target = case / gone
    if target.is_dir():
        shutil.rmtree(target)
    else:
        target.unlink()
    worker = _Worker(LEFT)
    assert handover_score.run_read(case, "final", work_root=tmp_path / "w", worker=worker) is None
    assert worker.tasks == []
    notes: list[str] = []
    counts = handover_score.score(tmp_path / "cases", "law_ca", notes=notes)
    assert notes == [f"HANDOVER_CASE c1 unreplayable:{why}"]
    assert counts["unreplayable"] == 1 and counts["originals_reader_unreplayable"] == 1
    assert counts["originals_code_accepted"] == 1  # code still gives its own verdict
    assert not handover_score.passed(counts)


def test_code_and_reader_verdicts_are_counted_apart_and_either_refusal_catches(tmp_path, monkeypatch) -> None:
    """FALSIFIER: hold code's verdict back until a reader verdict exists and a wrong result code refuses is
    counted a miss. Here the reader has not read it: code's refusal still catches it, and the bar still
    fails until the reader has judged every candidate."""
    parts = Checks(format=lambda n, d, e: ["format_differs"] if n.startswith("wrong") else [], marks=lambda d: [])
    monkeypatch.setattr(checks_mod, "pack_checks", lambda pack, ex, **_: parts)
    _case(tmp_path, "c1", wrong_check=None)
    _case(tmp_path, "c2", wrong_check=CLEAN)  # the reader passed it: code alone refuses
    counts = handover_score.score(tmp_path, "law_ca")
    assert counts["wrong_refused"] == 2 and counts["wrong_code_refused"] == 2
    assert counts["wrong_reader_unread"] == 1 and counts["wrong_reader_accepted"] == 1
    assert counts["originals_accepted"] == 2
    assert not handover_score.passed(counts)  # one wrong result unread by the reader
    (tmp_path / "c1" / "check-wrong-1.json").write_text(json.dumps(CLEAN))
    assert handover_score.passed(handover_score.score(tmp_path, "law_ca"))


# -- the case's kind, as the workspace's case keeper writes it ---------------------------------------------

CASE_SAVE = Path(__file__).resolve().parents[2] / "ops-machine" / "bin" / "ops-case-save"


def _kept_by_case_save(root: Path, job: str, kind: str, final: Path) -> Path:
    """A case written by ops-case-save itself, as ops-triage calls it, then given the scorer's files."""
    env = {**os.environ, "OPS_CASES": str(root)}
    args = [str(CASE_SAVE), "save", "drafting", job, f"kind={kind}", "event=stop", "code=stopped_by_smd",
            "--final", str(final)]  # fmt: skip
    done = subprocess.run(  # noqa: S603 - the repo's own script and an argv the test built; no shell
        args, env=env, capture_output=True, text=True, check=True
    )
    out = done.stdout
    assert out.startswith(f"SAVED drafting {job} job=no final=yes")
    return root / "drafting" / job


@pytest.mark.parametrize(
    ("kind", "pack_kind", "klass"),
    [("discovery_response.revise", "discovery_responses", "discovery_response"),
     ("memo", "legal_memo", "memo"), ("revise_discovery_set", "discovery_set", "discovery_set"),
     ("mediation_brief.revise", "mediation_brief", "mediation_brief")],
)  # fmt: skip
def test_a_case_kept_by_ops_case_save_is_checked_with_its_class_as_the_live_hand_over_passes_it(
    tmp_path, monkeypatch, kind, pack_kind, klass
) -> None:
    """FALSIFIER: map the seat's class to the pack's kind before the shared check, and the replay is held to a
    rule the live check is not (``discovery_responses`` is held to strict.py's rule, the class the live
    hand-over passes, ``discovery_response``, is not), so a wrong result live would file counts as caught.
    The pack kind is read only to tell the case can be replayed."""
    kinds: list[str] = []

    def parts(pack, ex, *, kind=""):
        kinds.append(kind)
        return Checks(format=lambda n, d, e: [], marks=lambda d: [])

    monkeypatch.setattr(checks_mod, "pack_checks", parts)
    final = tmp_path / "final.docx"
    final.write_bytes(docs.responses())
    kept = _kept_by_case_save(tmp_path / "cases", "J1", kind, final)
    _copy_into(_case(tmp_path / "src", "J1"), kept)
    assert handover_score.kind_of(kept) == pack_kind
    handover_score.score(tmp_path / "cases", "law_ca")
    assert set(kinds) == {klass}


@pytest.mark.parametrize(
    "miss",
    [None, {"kind": "drafting"}, {"kind": ""}, {"kind": "no_such_class"}, {"kind": "."}, {"kind": ".."},
     {"kind": "./discovery_set"}],
)  # fmt: skip
def test_a_case_whose_kind_does_not_read_is_unreplayable_never_checked_with_no_kind(
    tmp_path, monkeypatch, miss
) -> None:
    """FALSIFIER: score a case with no readable kind as kind "" and the firm's own final is compared with
    examples of another kind and refused for format_differs. The workspace's hand-laid cases hold no
    miss.json; ops-case-save writes the lane's name when the seat named no class."""
    kinds: list[str] = []

    def parts(pack, ex, *, kind=""):
        kinds.append(kind)
        return Checks()

    monkeypatch.setattr(checks_mod, "pack_checks", parts)
    case = _full(_case(tmp_path / "cases", "c1"))
    if miss is None:
        (case / "miss.json").unlink()
    else:
        (case / "miss.json").write_text(json.dumps(miss))
    notes: list[str] = []
    counts = handover_score.score(tmp_path / "cases", "law_ca", notes=notes)
    assert kinds == [] and notes == ["HANDOVER_CASE c1 unreplayable:no_kind"]
    assert counts["originals_unreplayable"] == 1 and counts["wrong_unreplayable"] == 1
    assert counts["originals_code_unreplayable"] == 1 and counts["originals_refused"] == 0
    assert not handover_score.passed(counts)
    worker = _Worker()
    assert handover_score.run_read(case, "final", work_root=tmp_path / "w", worker=worker) is None
    assert worker.tasks == []


def _case_save(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """ops-case-save itself, on the workspace's layout: the cases under ``root``, this checkout as the repo, this
    test's python as the jobs venv's."""
    env = {**os.environ, "OPS_CASES": str(root), "OPS_REPO": str(CASE_SAVE.parents[3]), "OPS_JOBS_PY": sys.executable}
    return subprocess.run(  # noqa: S603 - the repo's own script and an argv the test built; no shell
        [str(CASE_SAVE), *args], env=env, capture_output=True, text=True, check=False
    )


@pytest.mark.parametrize("klass", ["osc_response", "revise_pleadings_chart", "depo_outline.revise"])
def test_a_hand_laid_case_stamped_with_its_class_is_replayed_not_no_kind(tmp_path, merged, klass) -> None:
    """FALSIFIER: read a case's class only from what a failed job wrote and a case laid by hand (no miss.json,
    as the workspace's hand-laid cases are) is ``unreplayable:no_kind`` for good. Stamped with ops-case-save
    ``class`` it is scored on its documents like any other; the classes here are none the fix was built on."""
    cases = tmp_path / "cases"
    case = _full(_case(cases / "drafting", "H1"))
    (case / "miss.json").unlink()
    notes: list[str] = []
    handover_score.score(cases, "law_ca", notes=notes)
    assert notes == ["HANDOVER_CASE drafting/H1 unreplayable:no_kind"]
    done = _case_save(cases, "class", "drafting", "H1", klass)
    assert done.returncode == 0 and done.stdout.strip() == f"CLASSED drafting/H1 {klass}"
    assert handover_score.kind_of(case) and handover_score.library_class(case) == case_class.bare(klass)
    notes = []
    counts = handover_score.score(cases, "law_ca", notes=notes)
    assert notes == [] and counts["originals_unreplayable"] == 0 and counts["wrong_unreplayable"] == 0


def test_a_case_laid_by_hand_must_name_a_seat_document_class(tmp_path) -> None:
    """FALSIFIER: let ``lay`` keep a case with no class, or with the lane's name for one, and it is laid only to
    score ``no_kind``. Nothing is written for a class that does not read."""
    cases = tmp_path / "cases"
    assert _case_save(cases, "lay", "drafting", "H2").returncode == 2
    for bad in ("drafting", "no_such_class", "revise_"):
        assert _case_save(cases, "lay", "drafting", "H2", "--class", bad).returncode == 2
    assert not (cases / "drafting" / "H2").exists()
    assert _case_save(cases, "class", "drafting", "H3", "memo").returncode == 2  # no such folder: never made
    assert not (cases / "drafting" / "H3").exists()
    done = _case_save(cases, "lay", "drafting", "H2", "--class", "discovery_set")
    assert done.returncode == 0
    assert handover_score.kind_of(cases / "drafting" / "H2") == "discovery_set"


# -- the replay's code check is the live one: the same function, given what live gives it -------------------


class _LiveCtx:
    """The Doorway as flow._pack_checks asks it, for a hand-over row that names ``klass``."""

    def __init__(self, examples: Path, klass: str) -> None:
        self.examples, self.klass = examples, klass

    def inputs(self) -> dict:
        return {"matter": "M-invented", "pack": "law_ca", "library_class": self.klass}

    def read(self, target: str, query: dict) -> dict:
        if target != "examples":
            raise LookupError(target)
        return {"path": str(self.examples)}


def test_the_replay_passes_the_shared_check_exactly_what_the_live_hand_over_passes(tmp_path, monkeypatch) -> None:
    """FALSIFIER: build the replay's check parts its own way (its own reading of examples, a mapped kind) and
    it judges by a different check than the one that files."""
    calls: list[tuple] = []

    def parts(pack, ex, *, kind=""):
        calls.append((pack, [bytes(e) for e in ex], [getattr(e, "own", None) for e in ex], kind))
        return Checks(format=lambda n, d, e: [], marks=lambda d: [])

    monkeypatch.setattr(checks_mod, "pack_checks", parts)
    case = _full(_case(tmp_path / "cases", "c1"))
    (case / "examples" / "notes.txt").write_text("not a Word file")
    handover_score.code_verdict(case, case / "final.docx", "law_ca")
    flow._pack_checks(_LiveCtx(case / "examples", "discovery_response"))
    replay, live = calls
    assert replay == live


def test_a_wrong_result_live_would_file_is_not_counted_caught_by_a_stricter_replay(tmp_path) -> None:
    """An invented discovery response with one italic heading run: the live check, given the class
    ``discovery_response``, files it, and the replay's code verdict says the same (the real pack check)."""
    italic = docs.docx(
        docs.para(docs.run("RESPONSE TO INTERROGATORY NO. 1:", "<w:rPr><w:i/></w:rPr>")) + docs.para(docs.run("Yes."))
    )
    case = _full(_case(tmp_path / "cases", "c1"))
    (case / "wrong-1.docx").write_bytes(italic)
    live = filing_check.check(
        [filing_check.Document(name="wrong-1.docx", data=italic, matter="case")],
        matter="case", handed_files=None, checks=flow._pack_checks(_LiveCtx(case / "examples", "discovery_response")),
    )  # fmt: skip
    mapped = filing_check.check(
        [filing_check.Document(name="wrong-1.docx", data=italic, matter="case")],
        matter="case", handed_files=None, checks=flow.checks_for("law_ca", case / "examples", "discovery_responses"),
    )  # fmt: skip
    assert "check_failed" not in {f.get("code") for f in [*live, *mapped]}  # the real check ran, both times
    assert mapped  # the pack kind's strict rule refuses it: a replay that mapped the class would count it caught
    expected = "refused" if live else "accepted"
    assert handover_score.code_verdict(case, case / "wrong-1.docx", "law_ca") == expected


def test_a_prior_document_on_a_case_that_is_not_a_revision_is_never_laid_out_as_delivered(tmp_path) -> None:
    """FALSIFIER: lay out prior.docx for every case and the reader of a new document is shown a delivered
    document the live hand-over never gives it."""
    case = _case(tmp_path / "cases", "c1", final_check=None)
    (case / "miss.json").write_text(json.dumps({"kind": "memo"}))
    worker = _Worker()
    handover_score.run_read(case, "final", work_root=tmp_path / "w", worker=worker)
    assert worker.tasks and not any(name.startswith("delivered/") for name in worker.seen)
    assert handover_score.read_gaps(case) == []


def test_the_request_read_holds_its_thread_and_hold_as_live(tmp_path) -> None:
    case = _case(tmp_path / "cases", "c1", final_check=None)
    worker = _Worker()
    handover_score.run_read(case, "final", work_root=tmp_path / "w", worker=worker)
    assert {n for n in worker.seen if n.startswith("request/")} == {f"request/{n}" for n in flow.REQUEST_FILES}


@pytest.mark.parametrize("gone", ["thread.txt", "hold.txt"])
def test_a_case_missing_a_file_of_the_request_read_is_unreplayable(tmp_path, merged, gone) -> None:
    case = _case(tmp_path / "cases", "c1")
    (case / gone).unlink()
    notes: list[str] = []
    handover_score.score(tmp_path / "cases", "law_ca", notes=notes)
    assert notes == [f"HANDOVER_CASE c1 unreplayable:no_request_{Path(gone).stem}"]
    worker = _Worker()
    assert handover_score.run_read(case, "final", work_root=tmp_path / "w", worker=worker) is None
    assert worker.tasks == []
