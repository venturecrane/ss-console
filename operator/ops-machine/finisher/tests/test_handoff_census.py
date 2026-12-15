"""The hand-over census: every SMD-owed ending by stop code, marked allow-listed or not, codes and counts only.

Every id, code and file here is invented; no test makes a network call.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

CENSUS = Path(__file__).resolve().parents[1] / "handoff_census.py"
SECRET = "Pat Example v. Acme, matter 4242, refused on our side"


def _row(ts: str, action: str, **md: object) -> dict[str, object]:
    return {"ts": ts, "action_type": action, "metadata": json.dumps(md)}


def _job(ts: str, state: str, job: str, lane: str = "DRAFTING", **md: object) -> dict[str, object]:
    return _row(ts, f"{lane}_JOB_{state}", job_id=job, **md)


def _owed(ts: str, kind: str, detail: str = "") -> dict[str, object]:
    return _row(ts, "DELIVERY_PROOF_FAILED", code="smd_owed", kind=kind, detail=detail, request_ref="<a@b.example>")


ROWS = [
    # Before the window: never counted.
    _owed("2031-01-01T00:00:00Z", "help_question"),
    # Owed rows: a hand refusal that is allow-listed, one that is not, a help question, a rule task.
    _owed("2031-03-01T10:00:00Z", "drafting_refused", f"{SECRET}: prior_filed_by_smd (job 01H)"),
    _owed("2031-03-01T10:01:00Z", "drafting_refused", f"{SECRET}: prior_filed_by_smd"),
    _owed("2031-03-01T10:02:00Z", "drafting_refused", f"{SECRET}: prior_which_delivery"),
    _owed("2031-03-01T10:03:00Z", "drafting_refused", f"{SECRET}: allowance_unauthored"),
    _owed("2031-03-01T10:04:00Z", "help_question", "a question the help guide does not answer"),
    _owed("2031-03-01T10:05:00Z", "rule_stated"),
    # A proof failure that is not an owed row: not counted as owed.
    _row("2031-03-01T10:06:00Z", "DELIVERY_PROOF_FAILED", code="reply_unproven"),
    # Replies stamped could-not.
    _row("2031-03-02T09:00:00Z", "REPLY_SENT", could_not="looking_into"),
    _row("2031-03-02T09:01:00Z", "REPLY_SENT", could_not="looking_into"),
    _row("2031-03-02T09:02:00Z", "REPLY_SENT", could_not="not_permitted"),
    _row("2031-03-02T09:03:00Z", "REPLY_SENT"),
    # Job A: held on an allow-listed stop, stopped by SMD, then delivered by hand.
    _job("2031-03-03T08:00:00Z", "SUBMITTED", "A"),
    _job("2031-03-03T08:10:00Z", "HELD", "A", reason=f"revise_no_such_number: {SECRET}"),
    _job("2031-03-03T08:20:00Z", "FAILED", "A", reason="stopped_by_smd: by someone: " + SECRET),
    _job("2031-03-03T09:00:00Z", "DELIVERED", "A"),
    # Job B: held on a gate, still held.
    _job("2031-03-03T08:00:00Z", "SUBMITTED", "B"),
    _job("2031-03-03T08:30:00Z", "HELD", "B", reason="gate_refused: " + SECRET),
    # Job C: stopped by SMD with no stop of its own before it, never delivered.
    _job("2031-03-03T08:00:00Z", "SUBMITTED", "C"),
    _job("2031-03-03T08:40:00Z", "FAILED", "C", reason="stopped_by_smd: by someone"),
    # Job D: delivered with no stop: not an SMD-owed ending.
    _job("2031-03-03T08:00:00Z", "SUBMITTED", "D"),
    _job("2031-03-03T08:50:00Z", "DELIVERED", "D"),
    # Job E: another lane's hold: handed over by the same one rule (12-14).
    _job("2031-03-03T08:00:00Z", "SUBMITTED", "E", lane="RECORDS"),
    _job("2031-03-03T08:55:00Z", "HELD", "E", lane="RECORDS", reason="finder_failed"),
    # Job F: a reason that is not a code at all.
    _job("2031-03-03T08:56:00Z", "HELD", "F", reason="Pat Example's file"),
]


def _run(tmp: Path, *more: str) -> subprocess.CompletedProcess[str]:
    rows = tmp / "rows.json"
    rows.write_text(json.dumps(ROWS), encoding="utf-8")
    argv = [sys.executable, str(CENSUS), "--rows", str(rows), "--since", "2031-02-01", *more]
    return subprocess.run(argv, capture_output=True, text=True, check=False)  # noqa: S603 - argv is this interpreter, the script under test and temp paths; no shell


def _table(out: str) -> dict[tuple[str, str], list[str]]:
    lines = [line.split("\t") for line in out.splitlines() if line and not line.startswith("#")]
    return {(c[0], c[1]): c[2:] for c in lines if c[0] in ("owed", "reply", "job")}


def test_counts_every_ending_by_code_and_marks_the_allow_list(tmp_path: Path) -> None:
    done = _run(tmp_path)
    assert done.returncode == 0, done.stderr
    t = _table(done.stdout)
    # source, code -> admitted, count, of which by SMD's hand, of which delivered after, of which still stopped
    assert t[("owed", "drafting_refused:prior_filed_by_smd")] == ["yes", "2", "-", "-", "-"]
    assert t[("owed", "drafting_refused:prior_which_delivery")] == ["no", "1", "-", "-", "-"]
    assert t[("owed", "drafting_refused:allowance_unauthored")] == ["no", "1", "-", "-", "-"]
    assert t[("owed", "help_question")] == ["yes", "1", "-", "-", "-"]
    assert t[("owed", "rule_stated")] == ["no", "1", "-", "-", "-"]
    assert t[("reply", "looking_into")] == ["yes", "2", "-", "-", "-"]
    assert t[("reply", "not_permitted")] == ["no", "1", "-", "-", "-"]
    assert t[("job", "drafting:revise_no_such_number")] == ["yes", "1", "1", "1", "0"]
    assert t[("job", "drafting:gate_refused")] == ["yes", "1", "0", "0", "1"]
    assert t[("job", "drafting:stopped_by_smd")] == ["no", "1", "1", "0", "1"]
    assert t[("job", "records:finder_failed")] == ["yes", "1", "0", "0", "1"]
    assert t[("job", "drafting:unreadable")] == ["no", "1", "0", "0", "1"]
    assert ("job", "drafting:delivered") not in t and len(t) == 12
    # 2 + 1 + 2 + 3 handed over of 14 endings counted: every job's stop but SMD's own stop and an unreadable one.
    assert "total\t14\tallow_listed\t8\tnot\t6" in done.stdout


def test_prints_codes_and_counts_only(tmp_path: Path) -> None:
    out = _run(tmp_path).stdout
    for word in ("Pat", "Example", "Acme", "4242", "someone", "@", "01H", "question the help"):
        assert word not in out


def test_kept_wrong_revisions_are_counted_never_named(tmp_path: Path) -> None:
    cases = tmp_path / "cases"
    for lane, case, files in (
        ("drafting", "J1", ("miss.json", "final.docx", "wrong.docx", "job/x.json")),
        ("drafting", "J2", ("miss.json", "wrong-round-1.docx")),
        ("drafting", "J3", ("miss.json", "key.json")),
        ("medchron", "J4", ("miss.json",)),
    ):
        for name in files:
            path = cases / lane / case / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"x")
    done = _run(tmp_path, "--cases", str(cases))
    assert done.returncode == 0, done.stderr
    assert "kept\tdrafting\tcases\t3\twith_job\t1\twith_final\t1\twith_key\t1\twrong_revisions\t2" in done.stdout
    assert "kept\tmedchron\tcases\t1\twith_job\t0\twith_final\t0\twith_key\t0\twrong_revisions\t0" in done.stdout
    assert "wrong_revisions_kept\t2\tof\t22" in done.stdout
    assert "J1" not in done.stdout and str(tmp_path) not in done.stdout


def test_an_unreadable_rows_file_is_an_error_never_an_empty_table(tmp_path: Path) -> None:
    argv = [sys.executable, str(CENSUS), "--rows", str(tmp_path / "absent.json")]
    done = subprocess.run(argv, capture_output=True, text=True, check=False)  # noqa: S603 - argv is this interpreter, the script under test and temp paths; no shell
    assert done.returncode == 2 and "total" not in done.stdout


def test_the_census_marks_what_the_broker_admits_read_from_its_own_table() -> None:
    """The census reads the broker's own judgement, never a copy: a job's stop by its one rule (any lane, any code
    not SMD's alone), anything else by ``ADMITS``. FALSIFIER: keep a census copy and the one rule never reaches
    the count."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("_census_admits", CENSUS)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    for code in ("drafting:revise_not_pinned", "drafting:gate_refused", "drafting:work_failed", "demand:a_new_code"):
        assert module.admitted("job", code), code
    for code in (
        "drafting:stopped_by_smd",
        "drafting:held_for_smd_discarded",
        "drafting:held_for_smd",
        "drafting:review_held",
        "medchron:cost_declined",
        "drafting:unreadable",
    ):
        assert not module.admitted("job", code), code
    admits = module.ADMITS
    assert ("owed", "reply_not_fulfilled") in admits
    assert ("owed", "drafting_refused:prior_filed_by_smd") in admits and ("reply", "looking_into") in admits
    assert not {c for c in admits if c[0] == "job"}
