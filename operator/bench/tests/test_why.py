"""What a finding on an old row rested on: the row's lack or the work, told by structure, on invented rows. Each of the
ways a real delivered row was once called wrong is made here from the row's own layout."""

from __future__ import annotations

import io
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from bench import replay, run, save, why
from bench.slots import load
from bench.tests import rows
from control.tests import test_flow_joined as joined

SLOT = rows.slot("draft").slot
ID = rows.ROW.lower()
#: Words of the invented client's that no line may hold.
THEIRS = ("etter", "log.", "Bell", "yard", "caretaker", "Drafts", "Casey", "Morgan", "a.docx")


@pytest.fixture(autouse=True)
def _invented(monkeypatch: pytest.MonkeyPatch) -> None:
    rows.use_invented_models(monkeypatch)
    monkeypatch.setattr(replay, "STEP_S", 0.0)


class Told:
    """One saved row: what ``run`` says of it, and what ``why`` does."""

    def __init__(self, tmp_path: Path, capsys: Any, change: Callable[[Path], None], mail: str = "") -> None:
        home, out = rows.old_row(tmp_path), tmp_path / "bench"
        change(home)
        settings = rows.lay(tmp_path / "settings.json", rows.SETTINGS)
        empty = ["--monitor", str(tmp_path / "none"), "--sessions", str(tmp_path / "none")]
        more = []
        if mail:
            said = {**rows.MAIL, "request": {**rows.MAIL["request"], "text": mail}}
            more = ["--mail", str(rows.lay(tmp_path / "mail.json", said))]
        argv = ["save", str(home), "--slot", SLOT, "--out", str(out), "--settings", str(settings), *empty, *more]
        assert save.main(argv) == 0
        self.saved = capsys.readouterr().out
        lines, _ = run.bench(load(), out, rows.HOW, "control", ID)
        self.line = lines[0]
        assert why.main(["why", "--case", ID, "--cases-dir", str(out), *empty]) == 0
        self.why = capsys.readouterr().out
        assert not [w for w in THEIRS if w in self.why.replace("letters", "")], self.why
        # Every finding these rows bring out of the control has its own code: one it reworded would lose it.
        assert "another_finding" not in self.why, self.why

    def finding(self, code: str) -> tuple[str, dict[str, str]]:
        """(what the check's outcome rests on, the facts of the finding)."""
        lines = [x.split(" ") for x in self.why.splitlines()]
        found = next(x for x in lines if x[0] == "FINDING" and x[3] == code)
        check = next(x for x in lines if x[0] == "CHECK" and x[2] == found[2])
        assert check[3] == "sends_back", check
        return check[4].removeprefix("rests_on="), dict(x.split("=", 1) for x in found[4:])


def _same(_home: Path) -> None:
    pass


def _filed(home: Path, **more: Any) -> None:
    path = home / "finish" / "finish-filed.json"
    said = json.loads(path.read_text())
    said["0"] |= more
    rows.lay(path, said)


def _listed(home: Path, *files: dict[str, Any]) -> None:
    path = home / "case-files" / "listing.json"
    rows.lay(path, [*json.loads(path.read_text()), *files])


# -- the folder ------------------------------------------------------------------------------------------------


def _an_earlier_copy_elsewhere(home: Path) -> None:
    _listed(home, {"id": "f2", "name": "a", "ext": ".pdf", "folder": "Drafts", "folderId": "d2", "size": 9})


def test_an_earlier_copy_elsewhere_proves_nothing_while_the_thread_is_not_known(tmp_path: Path, capsys: Any) -> None:
    told = Told(tmp_path, capsys, _an_earlier_copy_elsewhere)
    assert told.line.verdict == "partial" and "folder_words_of_the_thread=" in told.line.reason
    rests, facts = told.finding("earlier_copy_in_another_folder")
    assert rests == "folder_words_of_the_thread"
    assert (facts["type"], facts["same_name"], facts["same_name_types"], facts["asked"]) == ("docx", "1", "pdf", "no")


def test_a_thread_that_names_the_folder_settles_it_and_one_that_does_not_is_a_failure(
    tmp_path: Path, capsys: Any
) -> None:
    told = Told(tmp_path / "a", capsys, _an_earlier_copy_elsewhere, "Please draft it.\nPut it with the letters please.")
    assert told.line.verdict == "partial" and "FINDING" not in told.why
    told = Told(tmp_path / "b", capsys, _an_earlier_copy_elsewhere, "Please draft it.")
    assert told.line.verdict == "fail"
    assert told.finding("earlier_copy_in_another_folder")[0] == "nothing_lacking"


# -- the matter as it was before -------------------------------------------------------------------------------


def test_a_delivered_file_is_not_its_own_earlier_copy(tmp_path: Path, capsys: Any) -> None:
    itself = {"id": "x0", "name": "a.docx", "folder": "Sent/letters", "folderId": "d1", "size": 9}
    told = Told(tmp_path, capsys, lambda home: _listed(home, itself))
    assert told.line.verdict == "partial" and "its_own_files_listed=1" in told.why and "FINDING" not in told.why


def test_another_live_file_of_the_same_name_is_a_failure(tmp_path: Path, capsys: Any) -> None:
    other = {"id": "f2", "name": "a.docx", "folder": "Sent/letters", "folderId": "d1", "size": 9}
    told = Told(tmp_path, capsys, lambda home: _listed(home, other))
    rests, facts = told.finding("name_of_a_live_file")
    assert told.line.verdict == "fail" and rests == "nothing_lacking"
    assert (facts["live_of_this_name"], facts["of_this_size_too"]) == ("1", "0")


# -- a revision ------------------------------------------------------------------------------------------------


def _revision(home: Path, **listed: Any) -> None:
    data = next((home / "checked").glob("*/a.docx")).read_bytes()
    _listed(home, {"id": "f2", "name": "a.docx", "folder": "Sent/letters", "folderId": "d1", "size": 9, **listed})
    rows.finished(home, ("a.docx", data, {"revises": "f2"}))


def test_a_new_version_of_a_file_never_fetched_is_not_judged_on_its_base(tmp_path: Path, capsys: Any) -> None:
    told = Told(tmp_path, capsys, _revision)
    assert told.line.verdict == "partial" and "revised_file=" in told.line.reason
    rests, facts = told.finding("no_base_sha256")
    assert rests == "revised_file"
    assert (facts["revised_listed"], facts["revised_fetched"], facts["base_known"]) == ("yes", "no", "no")
    assert told.finding("revised_copy_not_fetched")[0] == "revised_file"


def test_a_new_version_of_another_type_is_a_failure_all_the_same(tmp_path: Path, capsys: Any) -> None:
    def change(home: Path) -> None:
        _revision(home, name="a.pdf")
        before = home / "library" / "letters" / "examples" / "one.docx"
        rows.put(home / "case-files" / "files" / "f2 a.pdf", before.read_bytes())

    told = Told(tmp_path, capsys, change)
    rests, facts = told.finding("revised_file_of_another_type")
    assert told.line.verdict == "fail" and (rests, facts["revised_type"]) == ("nothing_lacking", "pdf")


# -- the layout ------------------------------------------------------------------------------------------------


def _wide_example(home: Path) -> None:
    from docx import Document

    path = home / "library" / "letters" / "examples" / "one.docx"
    doc, made = Document(str(path)), io.BytesIO()
    section = doc.sections[0]
    section.page_width, section.page_height = section.page_height, section.page_width
    doc.save(made)
    path.write_bytes(made.getvalue())


def test_a_layout_held_against_a_start_the_bench_took_proves_nothing(tmp_path: Path, capsys: Any) -> None:
    told = Told(tmp_path, capsys, _wide_example)
    assert told.line.verdict == "partial" and "starting_example_was_guessed=" in told.line.reason
    rests, facts = told.finding("not_laid_out_as_its_start")
    assert rests == "starting_example_was_guessed" and "starting=one_laid" in told.why
    assert (facts["page_setups_not_its"], facts["paragraphs_in_other_letters"], facts["examples"]) == ("1", "0", "1")


# -- the form --------------------------------------------------------------------------------------------------


def test_a_filed_result_had_a_matter_though_the_row_does_not_name_it(tmp_path: Path, capsys: Any) -> None:
    told = Told(tmp_path, capsys, lambda home: rows.lay(home / "matter", ""))
    assert told.line.verdict == "partial" and "matter=yes" in told.why and "FINDING" not in told.why


def test_a_reply_the_row_never_kept_is_a_gap(tmp_path: Path, capsys: Any) -> None:
    def change(home: Path) -> None:
        sent = home / "finish" / "record-sent.json"
        rows.lay(sent, {k: v for k, v in json.loads(sent.read_text()).items() if k != "message"})

    told = Told(tmp_path, capsys, change)
    assert told.line.verdict == "partial" and "reply_text=" in told.line.reason and "reply_text" in told.saved
    assert "reply=no" in told.why


def test_a_name_with_a_folder_in_it_is_told_and_not_said(tmp_path: Path, capsys: Any) -> None:
    told = Told(tmp_path, capsys, lambda home: _filed(home, name="Casey/Morgan"))
    rests, facts = told.finding("name_has_a_folder_or_no_type")
    assert (rests, facts["slash_in_name"], facts["type"]) == ("nothing_lacking", "yes", "docx")


# -- the pages -------------------------------------------------------------------------------------------------


def _exhibit(*pages: str) -> Callable[[Path], None]:
    def change(home: Path) -> None:
        import pymupdf  # pyright: ignore[reportMissingImports] - the jobs runner

        doc = pymupdf.open()
        for text in pages:
            doc.new_page().insert_text((72, 72), text)
        letter, pdf = next((home / "checked").glob("*/a.docx")).read_bytes(), doc.tobytes()
        rows.put(home / "exhibits" / "A" / "Exhibit A.pdf", pdf)
        rows.lay(home / "case-files" / "clients.json", [{"name": "Casey Morgan", "birth_date": "1980-01-02"}])
        message = f"{joined.MESSAGE} One exhibit, Exhibit A, goes with it."
        rows.finished(home, ("a.docx", letter, {}), ("Exhibit A.pdf", pdf, {}), message=message)

    return change


GATE = ("The gate and its lock, as they were seen that day.", "", "")


def test_a_page_nobody_read_is_a_failure(tmp_path: Path, capsys: Any) -> None:
    told = Told(tmp_path, capsys, _exhibit(*GATE))
    rests, facts = told.finding("page_with_no_words")
    assert told.line.verdict == "fail" and rests == "nothing_lacking"
    assert (facts["times"], facts["file"], facts["type"], facts["pages"]) == ("2", "2", "pdf", "3")
    assert (facts["pages_with_no_words"], facts["readings_kept"], facts["clients"]) == ("2", "0", "1")
    assert (facts["readings_in_prepared"], facts["readings_of_other_bytes"]) == ("0", "0")


def _read_under_other_bytes(home: Path) -> None:
    _exhibit(*GATE)(home)
    rows.lay(home / "pages" / f"filed-{'0' * 16}" / "2.txt", "=== Exhibit A.pdf | page 2 ===\nThe lock.")


def test_a_reading_kept_for_other_bytes_may_be_this_files(tmp_path: Path, capsys: Any) -> None:
    told = Told(tmp_path, capsys, _read_under_other_bytes)
    rests, facts = told.finding("page_with_no_words")
    assert (rests, facts["readings_of_other_bytes"]) == ("page_readings", "1") and "page_readings=" in told.line.reason


def test_a_page_the_prepared_matter_has_read_is_never_let_by(tmp_path: Path, capsys: Any) -> None:
    """The control looks for a filed PDF's readings under ``pages/`` alone. That is the control's, and must be seen."""

    def change(home: Path) -> None:
        _read_under_other_bytes(home)
        pdf = (home / "exhibits" / "A" / "Exhibit A.pdf").read_bytes()
        prepared = home / "prepared"
        index = json.loads((prepared / "index.json").read_text())
        one = {"name": "lock.pdf", "file_id": "f9", "sha256": joined.sha(pdf), "pages": 3, "text": "text/lock.pdf.txt"}
        rows.lay(prepared / "index.json", index | {"files": [*index["files"], one]})
        heads = [f"=== lock.pdf | page {n} ===\nThe lock.\n" for n in (1, 2, 3)]
        rows.lay(prepared / "text" / "lock.pdf.txt", "".join(heads))
        rows.lay(prepared / "READY", "")

    told = Told(tmp_path, capsys, change)
    rests, facts = told.finding("page_with_no_words")
    assert told.line.verdict == "fail" and (rests, facts["readings_in_prepared"]) == ("nothing_lacking", "3")


def test_a_page_labelled_as_another_person_is_a_failure_whatever_was_read(tmp_path: Path, capsys: Any) -> None:
    told = Told(tmp_path, capsys, _exhibit("Patient Name: Robin Quill\nDOB: 03/04/1975\nSeen for a cut hand."))
    assert told.line.verdict == "fail" and "page_readings=" not in told.line.reason
    assert told.finding("labelled_as_another_person")[0] == "nothing_lacking"


# -- the command -----------------------------------------------------------------------------------------------


def _two_of_one_name(home: Path) -> None:
    data = next((home / "checked").glob("*/a.docx")).read_bytes()
    rows.finished(home, ("a.docx", data, {}), ("a.docx", data, {}))


def _nothing_changed(home: Path) -> None:
    _revision(home)
    rows.put(home / "case-files" / "files" / "f2 a.docx", next((home / "checked").glob("*/a.docx")).read_bytes())


@pytest.mark.parametrize(
    ("change", "code"),
    [(_two_of_one_name, "two_files_of_one_name"), (_nothing_changed, "nothing_changed")],
)
def test_what_the_control_says_of_a_row_is_told_by_its_code(
    tmp_path: Path, capsys: Any, change: Callable[[Path], None], code: str
) -> None:
    assert Told(tmp_path, capsys, change).finding(code)[0] == "nothing_lacking"


def test_a_finding_it_does_not_know_is_told_without_its_words() -> None:
    assert why.said_code("The gate of Casey Morgan is open.") == "another_finding"


def test_a_case_with_nothing_wrong_is_one_line(tmp_path: Path, capsys: Any) -> None:
    told = Told(tmp_path, capsys, _same)
    assert not [x for x in told.why.splitlines() if "sends_back" in x]
    assert "recovery=no_sid_file" in told.why and "request=not_kept:no_sid_file" in told.saved


@pytest.mark.parametrize("case", ["no-such", "Casey Morgan", "../x"])
def test_what_cannot_be_opened_is_refused_by_a_code(tmp_path: Path, capsys: Any, case: str) -> None:
    assert why.main(["why", "--case", case, "--cases-dir", str(tmp_path)]) == 1
    assert capsys.readouterr().out == "REFUSED why no_such_case\n"
