"""A request the Document Deliverables System gave back, finished by a person (hand_finish.py): the real check and the
real finish over one fake seat. Every name, matter and document is invented."""

from __future__ import annotations

import hashlib
import io
import json
import zipfile
from pathlib import Path
from typing import Any

import pytest

from document_deliverables.delivery import reply
from document_deliverables.delivery import save as saves
from document_deliverables.matter_file import files
from document_deliverables.library import reading
from document_deliverables.coordinator import thread
from document_deliverables.tests.plumbing.fake_seat import AFTER, BEFORE, HALF, MATTER, ROW, SIGNER, Killed
from document_deliverables.tests.stand import Stand, stand
from document_deliverables.tests.test_tasks import BRIEF, FAR, LIST, MEMO, ask, on, two
from packs.law_ca.tests import revise_support as docs
from document_deliverables.support import (
    hand_finish,
    handed_finish,
    handed_from_worker,
    handed_staged,
    result_check,
)

__all__ = ["stand", "two"]  # the fixtures
GOOD = "Both are there: 01MEMO and 01LIST."
#: An ``accept`` as the list's own is: each file it is asked of is the run's, byte for byte, or it is not taken.
SAME = (
    "import sys, json, hashlib; r = json.load(sys.stdin)['result']; "
    "ok = all(hashlib.sha256(open(f['path'], 'rb').read()).hexdigest() == sys.argv[1] "
    "for f in r.get('files', []) if f.get('task') == sys.argv[2]); "
    "print(json.dumps({'built': [sys.argv[2]]}) if ok else 'WRONG: not as its run made it'); sys.exit(0 if ok else 1)"
)


def doc(*lines: str) -> bytes:
    return docs.docx("".join(docs.para(docs.run(x)) for x in lines))


def given_back(stand: Stand) -> Stand:
    """The Checker found it wrong, and still wrong after both fixes, so the system told SMD and stopped."""
    for step in ("checker", "confirm", "confirm 2"):
        stand.does[step] = lambda: "Not right.\nVERDICT: WRONG"
    assert stand.go() == "person:still_wrong" and stand.told()
    return stand


def paper(stand: Stand, task: str, data: bytes = b"", **over: Any) -> dict[str, Any]:
    stand.rec.work.mkdir(parents=True, exist_ok=True)
    path = stand.rec.work / f"{task or 'Work'}.docx"
    path.write_bytes(data or doc(f"The words of {task or 'the work'}."))
    return {"path": str(path), "folder_name": "Work", "task": task, **over}


def result(*files: dict[str, Any], message: str = GOOD, **more: Any) -> dict[str, Any]:
    return {"form": "new_document", "message": message, "files": list(files), **more}


def both(stand: Stand) -> dict[str, Any]:
    return result(paper(stand, MEMO), paper(stand, LIST))


def read(stand: Stand) -> str:
    return hand_finish.read(stand.rec, stand.door)


def save(stand: Stand, given: dict[str, Any] | None) -> str:
    return hand_finish.save(stand.rec, stand.door, given)


def nothing_went(stand: Stand) -> bool:
    return not stand.sent() and not stand.replies() and not stand.seat.rows[ROW]["closed"]


@pytest.fixture
def back(two: Stand) -> Stand:
    two.judged(0, json.dumps({"built": [LIST]}))
    return given_back(two)


def test_a_memo_and_a_list_are_each_saved_on_their_own_matter_with_one_reply(
    back: Stand, capsys: pytest.CaptureFixture[str]
) -> None:
    """FALSIFIER: save both on the request's matter, as the older tools did."""
    assert read(back) == "read"
    said = capsys.readouterr().out
    assert f"TASK {MEMO}: what the email asks, on matter {MATTER}" in said
    assert f"TASK {LIST}: listing, on matter {FAR}" in said
    assert save(back, both(back)) == "delivered"
    assert on(back) == {MATTER: ["01MEMO.docx"], FAR: ["01LIST.docx"]} and back.replies() == [GOOD]
    checked = json.loads((back.row_home / result_check.CHECK_JSON).read_text())["sha256"]
    assert checked == sorted(f["sha256"] for m in (MATTER, FAR) for f in back.seat.files(m))
    assert back.rec.state["ended"] == "filed" and not list((back.home / "inbox").glob("pending-*"))
    assert (back.row_home / ".DELIVERED").exists() and not (back.row_home / "inputs").exists()
    assert save(back, None) == hand_finish.NOT_GIVEN_BACK and len(back.replies()) == 1


def test_a_request_that_is_one_piece_of_work_is_finished_the_same_way(stand: Stand) -> None:
    given_back(stand)
    assert read(stand) == "read"
    file = paper(stand, "")
    del file["task"]
    assert save(stand, result(file, message="Work is there.")) == "delivered"
    assert [f["name"] for f in stand.seat.files()] == ["Work.docx"] and stand.replies() == ["Work is there."]


def test_a_list_goes_back_as_its_run_made_it_and_what_is_saved_is_what_was_checked(back: Stand) -> None:
    """The check takes our marks out of its copy. FALSIFIER: hand the finish that copy, and the list's own ``accept``, which
    looks for the run's bytes, refuses it for good."""
    data = _marked(doc("The words of the list."))
    accept = ["{python}", "-c", SAME, hashlib.sha256(data).hexdigest(), LIST]
    back.settings["ready_made"][0]["accept"] = accept
    assert save(back, result(paper(back, MEMO), paper(back, LIST, data))) == "delivered"
    (kept,) = back.seat.files(FAR)
    assert kept["sha256"] != hashlib.sha256(data).hexdigest()
    assert kept["sha256"] in json.loads((back.row_home / result_check.CHECK_JSON).read_text())["sha256"]


def _marked(data: bytes) -> bytes:
    core = (
        '<?xml version="1.0"?><cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/'
        'core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:creator>python-docx</dc:creator>'
        "<dc:description>generated by python-docx</dc:description></cp:coreProperties>"
    )
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as was, zipfile.ZipFile(out, "w") as now:
        for name in was.namelist():
            now.writestr(name, was.read(name))
        now.writestr("docProps/core.xml", core)
    return out.getvalue()


def test_a_file_changed_after_the_check_is_never_saved(back: Stand, monkeypatch: pytest.MonkeyPatch) -> None:
    """FALSIFIER: take the check's word for whatever lies there when it is saved."""
    given, run = both(back), result_check.run

    def then_changed(*a: Any, **kw: Any) -> Any:
        got = run(*a, **kw)
        Path(given["files"][0]["path"]).write_bytes(doc("Other words."))
        return got

    monkeypatch.setattr(result_check, "run", then_changed)
    assert save(back, given) == "finish_not_checked" and nothing_went(back)


def test_two_files_of_one_name_go_each_to_its_own_tasks_matter(back: Stand) -> None:
    """FALSIFIER: tell the files apart by their names."""
    one = paper(back, MEMO, name="Work.docx")
    other = paper(back, LIST, name="Work.docx")
    assert save(back, result(one, other, message="Each Work is there.")) == "delivered"
    assert on(back) == {MATTER: ["Work.docx"], FAR: ["Work.docx"]}
    assert {m: back.seat.files(m)[0]["sha256"] for m in (MATTER, FAR)} == {
        m: hashlib.sha256(Path(f["path"]).read_bytes()).hexdigest() for m, f in ((MATTER, one), (FAR, other))
    }


@pytest.mark.parametrize("task", ["", "01OTHER"])
def test_a_file_that_names_no_task_of_the_request_saves_nothing(
    back: Stand, task: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """FALSIFIER: take it for the first task's."""
    stray = {**paper(back, LIST), "task": task}
    assert save(back, result(paper(back, MEMO), stray)) == "not_ready_to_save" and nothing_went(back)
    assert "01LIST.docx names no task of this request" in capsys.readouterr().out


def test_what_the_check_refuses_saves_nothing_and_says_why(back: Stand, capsys: pytest.CaptureFixture[str]) -> None:
    """FALSIFIER: finish without asking the check."""
    bad = result(paper(back, MEMO), message="It is there.")
    assert save(back, bad) == handed_from_worker.CHECK_FAILED and nothing_went(back)
    assert "reply_misses_file 01MEMO.docx" in capsys.readouterr().out
    kept = back.rec.work / "result.json"
    assert not kept.exists() or json.loads(kept.read_text()) != bad


def test_an_email_after_the_conversation_was_read_saves_nothing_until_it_is_read(back: Stand) -> None:
    assert read(back) == "read"
    back.mail("One more thing.")
    assert save(back, both(back)) == "new_email_from_the_client" and nothing_went(back)
    assert read(back) == "read" and save(back, both(back)) == "delivered" and len(back.replies()) == 1


def test_a_task_that_joined_after_the_conversation_was_read_saves_nothing(back: Stand) -> None:
    assert read(back) == "read"
    back.seat.ask(ROW, BRIEF, MATTER)
    assert save(back, both(back)) == "new_email_from_the_client" and nothing_went(back)


@pytest.mark.parametrize("when", [HALF, AFTER])
@pytest.mark.parametrize("op", ["send_file", "handover_deliver"])
def test_a_save_cut_short_is_gone_on_with_and_nothing_goes_twice(back: Stand, op: str, when: str) -> None:
    """FALSIFIER: check and save it all again, and what was saved is refused as a copy, or saved twice."""
    given = both(back)
    back.seat.fail(when, op=op)
    with pytest.raises(Killed):
        save(back, given)
    before = back.sent()
    assert save(back, given) == hand_finish.BEGUN and back.sent() == before
    code = save(back, None)
    assert not back.seat.repeated() and len(back.replies()) <= 1
    if op == "send_file" and when == HALF:  # half of it lies there: for good, and never sent again; the other is saved
        assert code == save(back, None) == saves.NOT_SHOWN and back.sent() == [*before, "send_file"]
        assert not back.replies() and on(back)[FAR] == ["01LIST.docx"]
        assert answered(back) == [ANSWER] and back.sent() == [*before, "send_file"]
        return
    assert code == "delivered" and back.replies() == [GOOD]
    assert on(back) == {MATTER: ["01MEMO.docx"], FAR: ["01LIST.docx"]}


def test_with_nothing_begun_the_systems_own_refused_work_is_never_saved(back: Stand) -> None:
    """FALSIFIER: run the finish on what lies there: the documents the Checker found wrong."""
    back.back("new_document", GOOD, paper(back, MEMO))
    assert save(back, None) == hand_finish.NOTHING_BEGUN and nothing_went(back)


@pytest.mark.parametrize("held", ["seat_paused", "seat_stop_unread"])
def test_a_paused_operator_saves_and_sends_nothing(back: Stand, held: str) -> None:
    back.seat.rows[ROW]["seat_paused"] = held
    assert save(back, both(back)) == held and nothing_went(back)


def test_a_request_the_system_still_works_on_or_never_gave_back_is_left_alone(two: Stand) -> None:
    """FALSIFIER: go by the record alone, or by the lock alone."""
    two.judged(0, json.dumps({"built": [LIST]}))
    assert save(two, both(two)) == read(two) == hand_finish.OPEN
    given_back(two)
    other = two.rec
    assert other.take()
    assert save(two, both(two)) == read(two) == hand_finish.WORKING
    other.drop()
    two.rec.save(ended="closed:nothing_asked")
    assert save(two, both(two)) == read(two) == hand_finish.NOT_GIVEN_BACK
    two.rec.save(ended="person:still_wrong")
    (two.home / "inbox" / f"task-monitor-20260106T100000-{ROW}.md").write_text("Open again.\n")
    assert save(two, both(two)) == read(two) == hand_finish.OPEN and nothing_went(two)


def test_the_persons_own_hold_does_not_stop_them_and_still_stops_everybody_else(back: Stand) -> None:
    """FALSIFIER: lift it where the system no longer looks, or leave it lifted."""
    from document_deliverables.coordinator import thread

    (back.home / "inbox" / "task-hand-1.md").write_text(f"Finish {ROW} by hand.\n")
    assert thread.still_ours(back.seat, back.row_home) == "held_by_person"
    assert read(back) == "read" and thread.held_by_person(back.row_home)
    assert save(back, both(back)) == "delivered" and thread.held_by_person(back.row_home)


def test_a_part_of_the_check_that_had_nothing_to_read_is_said(back: Stand, capsys: pytest.CaptureFixture[str]) -> None:
    """The library as the system lays it out holds no record of whose papers were taken, nor of the voice."""
    row = hand_finish.thread.still_ours(back.seat, back.row_home)
    back.seat.library = [{"kind": "memo", "role": "examples", "name": "a", "data": doc("One."), "attorney": SIGNER}]
    assert (
        not isinstance(row, str)
        and reading.lay("memo", SIGNER, row, seat=back.seat, home=back.row_home, settings={})[0]
    )
    assert save(back, both(back)) == "delivered"
    said = capsys.readouterr().out
    assert hand_finish.NOT_LOOKED in said and "NOT CHECKED: document_sweep" in said
    assert "THE FIRM'S ATTORNEYS WERE NOT READ" in said


@pytest.fixture
def chron(back: Stand) -> Stand:
    """A memo and a chronology, both on the request's matter."""
    back.seat.rows[ROW]["envelope"] = {}
    back.seat.ask(ROW, MEMO, MATTER)
    back.seat.ask(ROW, BRIEF, MATTER, "medchron")
    assert read(back) == "read"
    return back


UNBARRED = "NOT CHECKED: chronology_bar"


def test_a_memo_goes_without_the_chronology_only_when_what_was_left_out_is_said(
    chron: Stand, capsys: pytest.CaptureFixture[str]
) -> None:
    """FALSIFIER: drop which task a file is for, and the memo is held to the chronology's accuracy bar for good."""
    given = result(paper(chron, MEMO), message="01MEMO is there.")
    assert save(chron, given) == handed_from_worker.CHECK_FAILED and nothing_went(chron)
    said = capsys.readouterr().out
    assert "chronology_not_measured" in said and hand_finish.CHRONOLOGY_LEFT in said
    assert save(chron, {**given, "left": " "}) == handed_from_worker.CHECK_FAILED and nothing_went(chron)
    assert save(chron, {**given, "left": "the chronology"}) == "delivered" and on(chron) == {MATTER: ["01MEMO.docx"]}
    assert UNBARRED in capsys.readouterr().out


@pytest.mark.parametrize("kind", ["docx", "pdf"])
@pytest.mark.parametrize("task", [MEMO, BRIEF])
def test_a_chronology_written_by_hand_is_held_to_the_bar_whichever_task_it_names(
    chron: Stand, task: str, kind: str
) -> None:
    """FALSIFIER: go by the task the file names, and one that names the memo's is saved with not a word."""
    file = paper(chron, task, doc("Medical Chronology", "01/02/2025 seen at the clinic"), name=f"Chronology.{kind}")
    if kind == "pdf":
        file["path"] = str(Path(file["path"]).with_suffix(".pdf"))
        Path(file["path"]).write_bytes(b"%PDF-1.4\n%invented\n")
    assert save(chron, result(file, message="The Chronology is there.")) == handed_from_worker.CHECK_FAILED
    codes = [f["code"] for f in json.loads((chron.row_home / result_check.CHECK_JSON).read_text())["findings"]]
    assert "chronology_not_measured" in codes and nothing_went(chron)


@pytest.mark.parametrize("name", ["Memo", "Memo v1.2", "Memo.pdf"])
def test_a_new_file_is_checked_under_the_name_it_is_saved_under(back: Stand, name: str) -> None:
    """FALSIFIER: check it under the name as given, and no Word check looks at it."""
    file = paper(back, MEMO, doc("Plain xml:space words"), name=name)
    assert save(back, result(file, message=f"{name} is there.")) == handed_from_worker.CHECK_FAILED
    (found,) = json.loads((back.row_home / result_check.CHECK_JSON).read_text())["findings"]
    assert (found["code"], found["file"]) == ("markup_in_text", f"{name}.docx") and nothing_went(back)
    file = paper(back, MEMO, name=name)
    assert save(back, result(file, message=f"{name} is there.")) == "delivered"
    assert on(back) == {MATTER: [f"{name}.docx"]}


def test_the_same_bytes_twice_for_one_folder_are_refused(two: Stand, capsys: pytest.CaptureFixture[str]) -> None:
    """They are saved once, so the reply would name a document that is not there; however the folder is written."""
    ask(two, MEMO, BRIEF)
    given_back(two)
    same = doc("The same words.")
    files = [paper(two, MEMO, same), paper(two, BRIEF, same)]
    files[1]["folder_name"] = f" {files[0]['folder_name'].upper()} "
    given = result(*files, message="01MEMO and 01BRIEF are there.")
    assert save(two, given) == "same_document_twice" and not two.sent() and not two.replies()
    assert "01MEMO.docx, 01BRIEF.docx" in capsys.readouterr().out


@pytest.mark.parametrize("name", ["", "Other name.docx"])
def test_one_paper_for_several_folders_is_saved_to_each(back: Stand, name: str) -> None:
    files = [paper(back, MEMO, doc("The same words.")) for _ in range(3)]
    files[1]["folder_name"], files[2]["folder_name"] = "Fresh", "Fresh/Under it"
    files[1] |= {"name": name} if name else {}
    said = f"01MEMO is in all three folders. {name}"
    assert save(back, result(*files, message=said)) == "delivered" and len(back.replies()) == 1
    held = back.seat.files()
    assert len(held) == 3 == len({f["folder"] for f in held}) and len({f["sha256"] for f in held}) == 1


def test_a_new_version_and_a_copy_of_it_are_two_files(two: Stand) -> None:
    ask(two, MEMO, BRIEF)
    given_back(two)
    same, fid = doc("The same words."), two.seat.add_file("Theirs.docx", doc("Their words."), MATTER)
    files = [paper(two, MEMO, same), paper(two, BRIEF, same)]
    files[0]["file_id"] = fid
    said = f"{two.fetch(fid).name.partition(' ')[2]} and 01BRIEF are there."
    assert save(two, {**result(*files, message=said), "form": "revision"}) == "delivered"
    assert {f["sha256"] for f in two.seat.files()} == {hashlib.sha256(same).hexdigest()} and len(two.seat.files()) == 2


def test_a_list_already_on_its_own_matter_is_not_said_to_be_saved_there_again(
    back: Stand, capsys: pytest.CaptureFixture[str]
) -> None:
    """FALSIFIER: look for copies on the request's matter alone."""
    data = doc("The list.")
    back.seat.add_file("Old list.docx", data, FAR)
    given = result(paper(back, LIST, data), message="01LIST is there.")
    assert save(back, given) == handed_from_worker.CHECK_FAILED and nothing_went(back)
    assert "copy_of_matter_file 01LIST.docx" in (said := capsys.readouterr().out) and '"Old list' in said


@pytest.mark.parametrize("there", ["bytes", "folders"])
def test_what_lies_on_the_requests_matter_is_no_bar_to_another_matters_list(back: Stand, there: str) -> None:
    """And still is to the memo's. FALSIFIER: hold every file against the request's matter."""
    data = doc("The words.")
    if there == "bytes":
        back.seat.add_file("Old.docx", data, MATTER)
    else:
        back.seat.matters[MATTER]["folders"] = {
            "a": {"name": "Old", "parent": ""}, "b": {"name": "New", "parent": ""},
            "c": {"name": "Work", "parent": "a"}, "d": {"name": "Work", "parent": "b"},
        }  # fmt: skip
    memo = result(paper(back, MEMO, data), message="01MEMO is there.")
    assert save(back, memo) == handed_from_worker.CHECK_FAILED and nothing_went(back)
    assert save(back, result(paper(back, LIST, data), message="01LIST is there.")) == "delivered"
    assert [f["name"] for f in back.seat.files(FAR)] == ["01LIST.docx"]


def test_a_save_the_system_began_is_gone_on_with_and_said_to_be_unchecked(
    two: Stand, capsys: pytest.CaptureFixture[str]
) -> None:
    """FALSIFIER: say nothing, and its documents pass for checked. One the check passed says nothing of it."""
    two.judged(0, json.dumps({"built": [LIST]}))
    given = both(two)
    two.does["worker"] = lambda: two.back("new_document", GOOD, *given["files"])
    two.seat.fail(AFTER, op="send_file")
    with pytest.raises(Killed):
        two.go()
    two.rec.close("person:supervisor")
    assert saves.began(two.row_home) and save(two, None) == "delivered" and len(two.replies()) == 1
    said = capsys.readouterr().out
    assert hand_finish.NEVER_CHECKED.format(names="01MEMO.docx, 01LIST.docx") in said


def test_a_checked_save_gone_on_with_is_not_said_to_be_unchecked(
    back: Stand, capsys: pytest.CaptureFixture[str]
) -> None:
    given = both(back)
    back.seat.fail(AFTER, op="send_file")
    with pytest.raises(Killed):
        save(back, given)
    capsys.readouterr()
    assert save(back, None) == "delivered" and "NOT CHECKED" not in capsys.readouterr().out


def test_what_a_person_wrote_goes_as_they_wrote_it_whatever_came_in(stand: Stand) -> None:
    """FALSIFIER: look the matter over as the system does (document_deliverables/delivery/reply.py ``true_now``): no Worker is there to ask, and
    the work is saved with nothing said."""
    given_back(stand)
    assert read(stand) == "read"
    row = thread.still_ours(stand.seat, stand.row_home)
    assert not isinstance(row, str) and files.list_files(stand.seat, stand.row_home, row, lambda _line: None)
    file = paper(stand, "")
    del file["task"]
    stand.seat.add_file("Answer.pdf", b"answer")
    ran = stand.steps()
    assert save(stand, result(file, message="Work is there.")) == "delivered"
    assert stand.replies() == ["Work is there."] and stand.steps() == ran


@pytest.mark.parametrize("had", [False, True])
def test_a_person_goes_on_with_a_save_whose_reply_the_system_was_looking_over(stand: Stand, had: bool) -> None:
    """The look it had is used; one it had not is not waited for."""

    def works():
        return stand.back("new_document", "As it was.", {"path": stand.work(), "folder_name": "Work"})

    def listed() -> None:
        row = thread.still_ours(stand.seat, stand.row_home)
        assert not isinstance(row, str) and files.list_files(stand.seat, stand.row_home, row, lambda _line: None)
        works()

    def look() -> str:
        if not had:
            raise Killed
        (stand.rec.work / reply.CORRECTED).write_text("As it is now.")
        stand.seat.fail(BEFORE, op="handover_deliver")
        return "REPLY: CORRECTED"

    stand.does |= {"worker": listed, "last look": look}
    stand.does["checker"] = lambda: (stand.seat.add_file("Answer.pdf", b"answer"), None)[1]
    with pytest.raises(Killed):
        stand.go()
    stand.rec.close("person:supervisor")
    assert save(stand, None) == "delivered" and stand.replies() == ["As it is now." if had else "As it was."]


def test_a_persons_answer_goes_and_not_the_one_the_system_was_looking_over(stand: Stand) -> None:
    """FALSIFIER: keep ``saves/since.json`` beside a new result, and the finish goes on from the system's own plan."""

    def listed() -> None:
        row = thread.still_ours(stand.seat, stand.row_home)
        assert not isinstance(row, str) and files.list_files(stand.seat, stand.row_home, row, lambda _line: None)
        stand.back("answer", "As it was.")

    def look() -> str:
        raise Killed

    stand.does |= {"worker": listed, "last look": look}
    stand.does["checker"] = lambda: (stand.seat.add_file("Answer.pdf", b"answer"), None)[1]
    with pytest.raises(Killed):
        stand.go()
    stand.rec.close("person:supervisor")
    assert read(stand) == "read"
    assert save(stand, {"form": "answer", "message": "In my words.", "files": []}) == "delivered"
    assert stand.replies() == ["In my words."]


# -- the older two commands --------------------------------------------------------------------------------------------


def staged(stand: Stand, given: dict[str, Any]) -> str:
    return handed_from_worker.stage_result(stand.seat, stand.row_home, ROW, given)


def test_the_older_command_refuses_a_request_of_several_tasks_before_anything_is_held(back: Stand) -> None:
    """FALSIFIER: hold it, and its finish files the list on the memo's matter, where the reply is then refused."""
    before = back.seat.writes()
    assert staged(back, both(back)) == handed_from_worker.SEVERAL
    assert not (back.row_home / handed_staged.OUT).exists() and back.seat.writes() == before
    assert not back.seat.rows[ROW]["staged_at"] and nothing_went(back)


@pytest.mark.parametrize("tasks", [(), (MEMO,)])
def test_the_older_command_still_takes_a_request_of_one_task(two: Stand, tasks: tuple[str, ...]) -> None:
    ask(two, *tasks)
    given_back(two)
    assert staged(two, result(paper(two, MEMO), message="01MEMO is there.")) == handed_staged.ENDING
    held = json.loads((two.row_home / handed_staged.OUT / "record.json").read_text())
    assert [f["name"] for f in held["files"]] == ["01MEMO.docx"] and "task" not in held["files"][0]


def test_the_plan_that_is_gone_on_with_is_the_one_that_was_checked(back: Stand) -> None:
    given = both(back)
    back.seat.fail(AFTER, op="send_file")
    with pytest.raises(Killed):
        save(back, given)
    Path(given["files"][1]["path"]).write_bytes(doc("Other words."))
    plan = saves.load(back.row_home / saves.PLAN)
    assert save(back, None) == "delivered"
    assert [f["sha256"] for f in back.seat.files(FAR)] == [plan["files"][1]["sha256"]]


ANSWER = "01MEMO is on your matter. The list could not be saved."


def answered(stand: Stand) -> list[str]:
    """The way out: an answer, which files nothing, by the older two commands. The replies it left."""
    given = {"form": "answer", "message": ANSWER, "files": [], "left": "the list"}
    assert staged(stand, given) == handed_staged.ENDING
    out = stand.row_home / handed_staged.OUT
    end = handed_finish.finish_handed(ROW, out=out, home=stand.row_home, seat=stand.seat, claims=stand.home / "c")
    assert end == "delivered"
    return stand.replies()


def test_a_save_stopped_for_good_with_part_saved_is_answered_once(back: Stand) -> None:
    """The memo is saved, and the client's own file, which the list was to change, was changed since. FALSIFIER: refuse
    every request of several tasks by the older commands, and nothing can answer it."""
    fid = back.seat.add_file("Theirs.docx", doc("Their words."), MATTER)
    theirs = back.fetch(fid).name.partition(" ")[2]
    changed = {**paper(back, "Theirs", doc("Their words.", "Ours.")), "file_id": fid, "task": MEMO}
    given = result(paper(back, MEMO), changed, message=f"01MEMO and {theirs} are there.")
    given["form"] = "revision"
    real = back.seat._op_send_file

    def then_edited(**args: Any) -> Any:
        got = real(**args)
        back.seat.matters[MATTER]["files"][fid]["data"] = doc("The client's own edit.")
        return got

    back.seat._op_send_file = then_edited  # type: ignore[method-assign]
    stuck = "client_changed_a_file_after_part_was_saved"
    assert save(back, given) == save(back, None) == stuck and not back.replies()
    before, there = back.sent(), on(back)
    assert staged(back, given) == handed_from_worker.SEVERAL
    assert answered(back) == [ANSWER] and back.sent() == before and on(back) == there
    assert save(back, None) != "delivered" and back.replies() == [ANSWER]


def test_a_new_document_started_from_another_matters_paper_is_checked_as_it_is_saved(back: Stand) -> None:
    """FALSIFIER: empty what a new document hides at the save alone, and the check has passed other bytes than those."""
    first = paper(back, MEMO, _marked(doc("The words of the memo.")))
    assert save(back, result(first, paper(back, LIST))) == "delivered"
    (kept,) = back.seat.files(MATTER)
    assert kept["sha256"] in json.loads((back.row_home / result_check.CHECK_JSON).read_text())["sha256"]
