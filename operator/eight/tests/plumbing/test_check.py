"""Everything looked at before the first send: only what the Checker passed, made from the client's file as it is."""

from __future__ import annotations

import json
from typing import Any

import pytest

from eight.plumbing import CASE_FILES, check, files, save
from eight.tests.plumbing import fake_seat as fake
from eight.tests.plumbing.fake_seat import FOLDER, ROW
from eight.tests.plumbing.test_reply import Case, case, during, quick  # noqa: F401 - the fixtures are used by name


def edit(c: Case, **change: Any) -> None:
    """The first file handed back, changed."""
    given = json.loads(c.result.read_text())
    given["files"][0] |= change
    c.result.write_text(json.dumps(given))
    c.checked()


def nothing_saved(c: Case) -> None:
    assert c.saves() == 0 and not c.seat.replies and not save.touched(c.home)


# -- checked first -----------------------------------------------------------------------------------------------------


def test_a_new_document_goes_into_its_folder_and_the_reply_names_what_was_saved(case: Case) -> None:
    assert case.new().finish() == "delivered"
    (there,), (record,) = case.seat.files(), case.seat.deliveries.values()
    folders = case.seat.matters[fake.MATTER]["folders"]
    assert folders[there["folder"]] == {"name": "Sent", "parent": FOLDER}  # "Work" was there and is used
    named = {"file_id": there["id"], "name": "Report.txt", "bytes": 8, "sha256": there["sha256"]}
    assert record["files"] == [named] and record["form"] == "new_document"


def test_a_revision_is_a_new_version_of_the_same_file(case: Case) -> None:
    assert case.revises().finish() == "delivered"
    (there,), (record,) = case.seat.files(), case.seat.deliveries.values()
    assert there["version"] == 2 and there["sha256"] == fake.sha(b"new words")
    assert record["files"][0]["revises"] == there["id"]


BAD = {
    "file_missing_or_empty:1": {"path": "/nowhere/at/all"},
    "no_folder_named:1": {"folder_name": " "},
    "bad_name:1": {"name": "a/b.txt"},
    "form_does_not_fit_files": {"file_id": "file-9"},
}


@pytest.mark.parametrize(("code", "change"), BAD.items(), ids=BAD)
def test_a_file_that_cannot_be_saved_is_refused(case: Case, code: str, change: dict[str, Any]) -> None:
    edit(case.new(), **change)
    assert case.finish() == f"refused:{code}"
    nothing_saved(case)


def test_every_fault_is_told_at_once_and_one_bad_file_saves_none(case: Case) -> None:
    case.new(("A.txt", b"fine"), ("B.txt", b"123-45-6789"), ("C.docx", b"no zip"))
    assert case.finish() == "refused:ssn_in_file:2,file_unreadable:3"
    nothing_saved(case)


def test_a_hand_back_that_makes_no_sense_is_refused(case: Case) -> None:
    files = json.loads(case.new().result.read_text())["files"]
    for form, given, code in [
        ("other", files, "form_unknown"),
        ("answer", files, "answer_with_files"),
        ("new_document", [], "files_missing"),
        ("new_document", files * 2, "same_place_twice:2"),
    ]:
        case.hand_back(form, "Report.txt", *given)
        assert case.finish() == f"refused:{code}"
    case.result.write_text("{")
    assert case.finish() == "refused:result_unreadable"
    nothing_saved(case)


def test_no_matter_set_can_still_be_mended(case: Case) -> None:
    case.new().seat.rows[ROW]["matter_id"] = ""
    assert case.finish() == "refused:no_matter_set"
    assert not case.seat.rows[ROW]["staged_at"]  # staged, no matter could be set any more
    nothing_saved(case)


def test_a_set_of_revisions_is_never_half_saved(case: Case) -> None:
    fid = case.revises("A.txt", "B.txt").seat.files()[1]["id"]
    case.seat.matters[fake.MATTER]["files"][fid]["data"] = b"changed"
    assert case.finish() == "refused:base_not_live:2"
    nothing_saved(case)


def test_a_file_the_matter_holds_is_left_out(case: Case) -> None:
    case.seat.add_file("Under another name.txt", b"two")
    case.new(("One.txt", b"one"), ("Two.txt", b"two"))
    assert case.finish() == "delivered"
    assert sorted(f["name"] for f in case.seat.files()) == ["One.txt", "Under another name.txt"]


def test_only_files_the_matter_holds_is_refused(case: Case) -> None:
    case.seat.add_file("Same.txt", b"the work")
    assert case.new().finish() == "refused:already_on_matter"
    nothing_saved(case)


def test_two_folders_of_one_name_are_never_guessed_between(case: Case) -> None:
    folders = case.seat.matters[fake.MATTER]["folders"]
    folders |= {i: {"name": "Drafts", "parent": p} for i, p in (("d1", FOLDER), ("d2", "other"))}
    folders["other"] = {"name": "Other", "parent": ""}
    assert case.new(folder="Drafts").finish() == "refused:folder_name_ambiguous:1"
    nothing_saved(case)


# -- a revision is made from the client's file as it is ----------------------------------------------------------------


def client_edits(case: Case, data: bytes = b"the client's own change") -> str:
    fid = case.seat.files()[0]["id"]
    case.seat.matters[fake.MATTER]["files"][fid]["data"] = data
    return fid


def test_work_made_from_an_older_copy_is_refused_even_when_a_newer_one_was_fetched_since(case: Case) -> None:
    fid = client_edits(case.revises())
    case.fetch(fid)  # the copy here is the client's newest now, and the work was still made from the first
    assert case.finish() == "refused:base_not_live:1"
    nothing_saved(case)


def test_a_revision_refused_for_the_clients_change_can_be_made_again_from_it(case: Case) -> None:
    fid = client_edits(case.revises())
    assert case.finish() == "refused:base_not_live:1"
    assert case.finish() == "refused:base_not_fetched:1"  # the older copy was let go
    case.fetch(fid)
    assert case.finish() == "refused:base_not_live:1"  # that very work once more, made from no newer copy
    (case.work / "Draft.txt").write_bytes(b"new words on the client's own")
    case.checked()
    assert case.finish() == "delivered" and case.seat.files()[0]["sha256"] == fake.sha(b"new words on the client's own")


def test_a_file_changed_between_the_check_and_its_save_is_refused_the_same_way(case: Case) -> None:
    fid = case.revises().seat.files()[0]["id"]
    during(case, "handover_stage", lambda: client_edits(case))
    assert case.finish() == "refused:base_not_live:1"
    case.fetch(fid)
    assert case.finish() == "refused:base_not_live:1" and case.seat.files()[0]["version"] == 1
    (case.work / "Draft.txt").write_bytes(b"new words on the client's own")
    case.checked()
    assert case.finish() == "delivered"  # the older copy was let go, so the work could be made again


def test_a_revision_of_a_file_never_fetched_is_refused(case: Case) -> None:
    files.start_over(case.revises().home, case.seat.files()[0]["id"])
    assert case.finish() == "refused:base_not_fetched:1"
    nothing_saved(case)


def test_a_first_fetch_whose_record_cannot_be_read_stops_it(case: Case) -> None:
    (record,) = [p for p in (case.revises().home / files.FIRST).iterdir() if p.is_file()]
    record.write_text("")
    assert case.finish() == "for_smd:record_unreadable:ended"
    nothing_saved(case)


# -- what the Checker passed -------------------------------------------------------------------------------------------


def test_a_file_changed_after_the_checkers_pass_is_not_saved(case: Case) -> None:
    (case.new().work / "Report.txt").write_bytes(b"other work")
    assert case.finish() == "refused:not_checked:1"
    nothing_saved(case)


def test_a_reply_changed_after_the_checkers_pass_does_not_go(case: Case) -> None:
    case.result.write_text(case.result.read_text().replace("four", "five"))
    assert case.finish() == "refused:not_checked" and not case.seat.replies


def test_work_nobody_passed_is_not_saved(case: Case) -> None:
    (case.new().home / check.PASSED).unlink()
    assert case.finish() == "refused:not_checked"
    nothing_saved(case)


def test_work_changed_while_the_checker_reads_is_not_passed(case: Case) -> None:
    case.new().checked(lambda: (case.work / "Report.txt").write_bytes(b"other work"))
    assert case.finish() == "refused:not_checked"
    nothing_saved(case)


def test_work_changed_before_an_earlier_checkers_words_are_taken_is_not_passed(case: Case) -> None:
    """The Checker finished, we were killed before keeping its pass, and its words are taken when we start again."""
    with pytest.raises(KeyboardInterrupt):
        case.new().checked(lambda: (_ for _ in ()).throw(KeyboardInterrupt), step="check x")
    (case.work / "Report.txt").write_bytes(b"other work")
    case.checked(step="check x")
    assert case.finish() == "refused:not_checked"
    nothing_saved(case)
    case.checked()  # a check of its own sees it as it is
    assert case.finish() == "delivered"


def test_work_the_checker_found_wrong_is_not_passed_and_an_older_pass_is_gone(case: Case) -> None:
    case.new().checked(words="wrong")
    assert case.finish() == "refused:not_checked"
    nothing_saved(case)


def test_a_hand_back_that_cannot_be_read_is_checked_and_refused(case: Case) -> None:
    for broken in ("", "[]", '{"files": 3}'):
        case.new().result.write_text(broken)
        case.checked()
        assert case.finish().startswith("refused:")
    nothing_saved(case)


def test_a_checker_that_is_the_first_to_look_at_the_matter_may_pass_the_work(case: Case) -> None:
    def looks() -> None:
        (case.home / CASE_FILES).mkdir(parents=True, exist_ok=True)
        (case.home / files.OF_MATTER).write_text(fake.MATTER)

    case.new().checked(looks)
    assert case.finish() == "delivered"


# -- the matter --------------------------------------------------------------------------------------------------------


def other_matter(case: Case) -> None:
    case.seat.add_matter("matter-2", "1002", "Invented Two")
    case.seat.rows[ROW] |= {"matter_id": "matter-2", "matter_number": "1002"}


def test_work_made_on_another_matter_is_refused(case: Case) -> None:
    (case.home / CASE_FILES).mkdir(parents=True)
    (case.home / files.OF_MATTER).write_text(fake.MATTER)
    other_matter(case.new())
    assert case.finish() == "refused:made_on_another_matter"
    (case.home / files.OF_MATTER).write_text("matter-2")  # an agent's ``list`` since: the work is still the old one
    assert case.finish() == "refused:made_on_another_matter"
    nothing_saved(case)


def test_files_of_another_matter_looked_at_since_the_pass_stop_it(case: Case) -> None:
    (case.new().home / CASE_FILES).mkdir(parents=True, exist_ok=True)
    (case.home / files.OF_MATTER).write_text("matter-2")
    assert case.finish() == "refused:made_on_another_matter"
    nothing_saved(case)


def test_a_matter_changed_while_the_work_is_staged_saves_nothing(case: Case) -> None:
    during(case.new(), "handover_stage", lambda: other_matter(case))
    assert case.finish() == "for_smd:another_matter_since:ended"
    nothing_saved(case)
