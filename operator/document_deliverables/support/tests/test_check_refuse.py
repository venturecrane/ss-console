"""The independent read is asked on what will refuse, decided once (check_refuse.py): a repeated format finding about
to pass as a note never keeps the facts from being read. Invented values only (test_result_check's documents)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from records_contract import wordxml
from packs.law_ca.tests import revise_support as docs
from document_deliverables.support import check_refuse, handover_from_worker, result_check, verify_gate
from document_deliverables.support.tests import test_result_check as rc


@pytest.fixture
def reads(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The read switched on; each call of it recorded, answering nothing wrong."""
    calls: list[str] = []

    def read(home: Path, *a: Any, **k: Any) -> tuple[verify_gate.Answer, int]:
        calls.append(home.name)
        return ([], [], []), 3  # three sections read, nothing wrong

    monkeypatch.setattr(verify_gate, "read", read)
    monkeypatch.setattr(verify_gate, "switched_on", lambda: True)
    return calls


def _single(*lines: str) -> bytes:
    good = rc._brief(*lines)
    return wordxml.with_xml(good, wordxml.read_xml(good).replace(docs.DOUBLE, rc.SINGLE))


def _lead(home: Path, result: dict[str, Any]) -> dict[str, Any]:
    """The lead's own check (row_tools check): result_check.run on the row."""
    result_check.run(home, rc._row(), result, owed="owed-1")
    return rc._check(home)


def test_the_lead_checking_again_after_a_format_finding_is_read(tmp_path: Path, reads: list[str]) -> None:
    home, result = rc._home(tmp_path), rc._new(tmp_path, _single(*rc.GOOD_TEXT), rc.CLAIMS)
    first = _lead(home, result)
    assert [f["code"] for f in first["findings"]] == ["format_differs"] and reads == []  # it refuses: no read yet
    again = _lead(home, result)
    assert again["ok"] is True and reads == ["owed-1"]  # the format finding passes as a note, and the facts are read
    assert "format_differs" in {n["code"] for n in again["notes"]} and check_refuse.NOT_RUN not in str(again)


def test_the_filing_check_after_the_lead_passed_its_format_finding_is_read(
    tmp_path: Path, reads: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    home, result = rc._home(tmp_path), rc._new(tmp_path, _single(*rc.GOOD_TEXT), rc.CLAIMS)
    _lead(home, result)
    _lead(home, result)  # the lead checked twice: the format finding is now a note
    reads.clear()
    end, _seat = rc._stage(tmp_path, home, rc._row(), result, monkeypatch)
    assert end != handover_from_worker.CHECK_FAILED, rc._check(home)
    assert reads == ["owed-1"]  # the check before filing reads the facts too


def test_a_finding_that_refuses_beside_a_repeated_format_finding_skips_the_read(
    tmp_path: Path, reads: list[str]
) -> None:
    home, result = rc._home(tmp_path), rc._new(tmp_path, _single(*rc.DIGIT_TEXT), rc.CLAIMS)
    _lead(home, result)
    got = _lead(home, result)
    assert got["ok"] is False and reads == []  # the lead fixes what refuses first; the read waits for a clean draft
    assert "format_differs" not in {f["code"] for f in got["findings"]}
    assert "format_differs" in {n["code"] for n in got["notes"]} and got["repeat"] is True


def test_a_check_that_ends_ok_without_the_read_says_so(
    tmp_path: Path, reads: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """FALSIFIER: a future path that skips the read on a switched-on workspace is noted, never a silent pass."""
    monkeypatch.setattr(check_refuse, "asks", lambda refusing: False)
    home = rc._home(tmp_path)
    got = _lead(home, rc._new(tmp_path, rc._brief(*rc.GOOD_TEXT), rc.CLAIMS))
    assert got["ok"] is True and reads == []
    assert check_refuse.NOT_RUN in {n["code"] for n in got["notes"]} and "verify" in got["skipped"]
    monkeypatch.setattr(verify_gate, "switched_on", lambda: False)  # switched off: as before, nothing to say
    got = _lead(rc._home(tmp_path / "off"), rc._new(tmp_path / "off", rc._brief(*rc.GOOD_TEXT), rc.CLAIMS))
    assert check_refuse.NOT_RUN not in json.dumps(got)


def test_an_empty_answer_from_a_read_that_read_nothing_says_so(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """FALSIFIER, from what the read RETURNED: the agent switched on, an answer with no finding, note or skip and no
    section read (a way out a future change leaves silent) is noted; the same answer after a real read is not."""
    from document_deliverables.support import check_agent, check_questions

    monkeypatch.setattr(check_questions, "mode", lambda *a, **k: check_questions.AGENT)
    monkeypatch.setattr(check_agent, "check", lambda *a, **k: ([], [], []))  # leaves no evidence of a read
    home = rc._home(tmp_path)
    got = _lead(home, rc._new(tmp_path, rc._brief(*rc.GOOD_TEXT), rc.CLAIMS))
    assert got["ok"] is True and check_refuse.NOT_RUN in {n["code"] for n in got["notes"]}
    assert "verify" in got["skipped"]

    def read_all(*a: Any, asked: list[int], **k: Any) -> verify_gate.Answer:
        asked.append(2)
        return [], [], []

    monkeypatch.setattr(check_agent, "check", read_all)
    got = _lead(rc._home(tmp_path / "read"), rc._new(tmp_path / "read", rc._brief(*rc.GOOD_TEXT), rc.CLAIMS))
    assert got["ok"] is True and check_refuse.NOT_RUN not in json.dumps(got)
