"""No way out of the checking agent reads nothing silently (check_exits.py). Invented values only."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from workrunner_adapters import check_agent, check_exits, rehearse_seat, result_check, still_ours
from workrunner_adapters.tests.check_support import Confirm, Model, claim, doc, file_of, home_of, run, world

__all__ = ["world"]

CLAIMS = {"claims": [claim("Invented Clinic saw the plaintiff on May 6, 2024.", "visit.pdf", 3)]}
LETTER = ("Invented Clinic saw the plaintiff on May 6, 2024.", "The defendant answered on June 9, 2024.")


def _bare_home(tmp_path: Path) -> Path:
    """A row the lead worked from fetched files alone: no prepared matter, no saved page."""
    home = tmp_path / "workrunner" / "owed-7"
    home.mkdir(parents=True)
    (home / "cap_usd").write_text("50")
    return home


def _unread(out: tuple[list[Any], list[dict[str, Any]], list[str]], what: str) -> None:
    findings, notes, skipped = out
    assert findings == [] and skipped == ["verify"]
    (note,) = notes
    assert note["code"] == check_agent.PARTIAL and note["what"] == what and note["at"] == [0, 2]
    assert "2 sentences" in note["say"]


def test_a_row_a_person_holds_is_noted_never_a_silent_pass(tmp_path: Path, world: Confirm) -> None:
    """The silent exit of the first real checked request's shape: no prepared/, claims on pages no route saved."""
    home = _bare_home(tmp_path)
    (tmp_path / "inbox").mkdir()
    (tmp_path / "inbox" / "task-hand.md").write_text("Look at owed-7 by hand.")
    model = Model(lambda u, r: {"findings": []})
    _unread(run(home, [file_of(doc(*LETTER))], model, CLAIMS, lane="drafting"), check_exits.HELD)
    assert model.calls == []


def test_a_row_closed_while_it_is_read_is_noted(
    tmp_path: Path, world: Confirm, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = home_of(tmp_path, {"visit.pdf": ["Visit note.", "More.", "Seen May 6, 2024."]})

    def closed(self: Any) -> None:
        raise still_ours.RowClosed("already_delivered")

    monkeypatch.setattr(still_ours.Gate, "__call__", closed)
    _unread(run(home, [file_of(doc(*LETTER))], Model(lambda u, r: {"findings": []}), CLAIMS), check_exits.CLOSED)


def test_a_rehearsal_is_noted(tmp_path: Path, world: Confirm, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(rehearse_seat.ENV, "1")
    home = _bare_home(tmp_path)
    _unread(run(home, [file_of(doc(*LETTER))], Model(lambda u, r: {"findings": []}), CLAIMS), check_exits.REHEARSAL)


def test_sentences_that_make_no_section_are_noted(
    tmp_path: Path, world: Confirm, monkeypatch: pytest.MonkeyPatch
) -> None:
    import dataclasses

    from workrunner_adapters import check_questions, facts_question

    none = dataclasses.replace(facts_question.QUESTION, units=lambda ctx, f: [])
    monkeypatch.setattr(check_agent, "questions", lambda: [none])
    assert check_questions.questions()[0] is facts_question.QUESTION
    home = _bare_home(tmp_path)
    _unread(run(home, [file_of(doc(*LETTER))], Model(lambda u, r: {"findings": []}), CLAIMS), check_exits.NO_UNITS)


def test_nothing_to_read_is_the_one_quiet_way_out(tmp_path: Path, world: Confirm) -> None:
    """Proof of "nothing to check": the filed Word file prints no sentence, counted; and a file that is no Word file."""
    home = _bare_home(tmp_path)
    assert run(home, [file_of(doc(""))], Model(lambda u, r: {"findings": []}), CLAIMS) == ([], [], [])
    assert run(home, [file_of(b"%PDF-1.4 invented", "Exhibit.pdf")], Model(lambda u, r: {}), CLAIMS) == ([], [], [])


def test_a_replay_files_nothing_and_adds_nothing(tmp_path: Path, world: Confirm) -> None:
    home = _bare_home(tmp_path)
    assert run(home, [file_of(doc(*LETTER))], Model(lambda u, r: {}), CLAIMS, replay=True) == ([], [], [])


def test_the_lead_reads_the_note_and_verify_skipped_in_check_json(tmp_path: Path, world: Confirm) -> None:
    """Through result_check.run, as filing runs it: a held row's document is never written as checked clean."""
    home = _bare_home(tmp_path)
    (tmp_path / "inbox").mkdir()
    (tmp_path / "inbox" / "task-hand.md").write_text("owed-7")
    letter = home / "out" / "Opposition.docx"
    letter.parent.mkdir()
    letter.write_bytes(
        doc("Invented Clinic saw the plaintiff on May 6, 2024.", "The defendant answered the complaint.")
    )
    result = {"form": "new_document", "message": "Attached is Opposition.docx",
              "files": [{"path": str(letter), "name": "Opposition.docx"}], **CLAIMS}  # fmt: skip
    result_check.run(
        home, {"id": "owed-7", "matter_id": "m-1", "envelope": {"lane": "drafting"}}, result, owed="owed-7"
    )
    got = json.loads((home / result_check.CHECK_JSON).read_text())
    assert "verify" in got["skipped"]
    assert [n["what"] for n in got["notes"] if n["code"] == check_agent.PARTIAL] == [check_exits.HELD]


def test_dry_reads_a_real_rows_staged_result_and_says_which_source_is_gone(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from workrunner_adapters import check_dry

    home = _bare_home(tmp_path)
    assert check_dry.main(["dry", str(home)]) == 2
    assert capsys.readouterr().out.strip() == "no result: none of staged/staged.json, result.json in the row"
    (home / "staged").mkdir()
    (home / "staged" / "staged.json").write_text(json.dumps({"files": [{"path": str(home / "gone.docx")}]}))
    assert check_dry.main(["dry", str(home)]) == 1
    assert "none of prepared, pages, inputs, case-files" in capsys.readouterr().out
    (home / "case-files" / "files").mkdir(parents=True)
    assert check_dry.main(["dry", str(home)]) == 1
    assert capsys.readouterr().out.strip() == "sources gone: 1 of 1 result files not on disk"
