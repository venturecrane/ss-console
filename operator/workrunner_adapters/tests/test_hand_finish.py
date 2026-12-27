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

from eight import save as saves
from eight.plumbing import library
from eight.tests.plumbing.fake_seat import AFTER, HALF, MATTER, ROW, SIGNER, Killed
from eight.tests.stand import Stand, stand
from eight.tests.test_tasks import BRIEF, FAR, LIST, MEMO, ask, on, two
from packs.law_ca.tests import revise_support as docs
from workrunner_adapters import hand_finish, handover_from_worker, handover_staged, result_check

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
    """The Checker found it wrong twice, so the system told SMD and stopped."""
    for step in ("checker", "confirm"):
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
    assert save(back, bad) == handover_from_worker.CHECK_FAILED and nothing_went(back)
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
    if op == "handover_deliver" or when == AFTER:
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
    from eight.plumbing import thread

    (back.home / "inbox" / "task-hand-1.md").write_text(f"Finish {ROW} by hand.\n")
    assert thread.still_ours(back.seat, back.row_home) == "held_by_person"
    assert read(back) == "read" and thread.held_by_person(back.row_home)
    assert save(back, both(back)) == "delivered" and thread.held_by_person(back.row_home)


def test_a_part_of_the_check_that_had_nothing_to_read_is_said(back: Stand, capsys: pytest.CaptureFixture[str]) -> None:
    """The library as the system lays it out holds no record of whose papers were taken, nor of the voice."""
    row = hand_finish.thread.still_ours(back.seat, back.row_home)
    back.seat.library = [{"kind": "memo", "role": "examples", "name": "a", "data": doc("One."), "attorney": SIGNER}]
    assert not isinstance(row, str) and library.lay(back.seat, back.row_home, row, "memo", SIGNER, settings={})[0]
    assert save(back, both(back)) == "delivered"
    said = capsys.readouterr().out
    assert hand_finish.NOT_LOOKED in said and "NOT CHECKED: document_sweep" in said
    assert "THE FIRM'S ATTORNEYS WERE NOT READ" in said


def test_a_memo_goes_without_the_chronology_that_was_not_made(back: Stand) -> None:
    """FALSIFIER: drop which task a file is for, and the memo is held to the chronology's accuracy bar."""
    back.seat.rows[ROW]["envelope"] = {}
    back.seat.ask(ROW, MEMO, MATTER)
    back.seat.ask(ROW, BRIEF, MATTER, "medchron")
    assert read(back) == "read"
    given = result(paper(back, MEMO), message="01MEMO is there.", left="the chronology")
    assert save(back, given) == "delivered" and on(back) == {MATTER: ["01MEMO.docx"]}


# -- the older two commands --------------------------------------------------------------------------------------------


def staged(stand: Stand, given: dict[str, Any]) -> str:
    return handover_from_worker.stage_result(stand.seat, stand.row_home, ROW, given)


def test_the_older_command_refuses_a_request_of_several_tasks_before_anything_is_held(back: Stand) -> None:
    """FALSIFIER: hold it, and its finish files the list on the memo's matter, where the reply is then refused."""
    before = back.seat.writes()
    assert staged(back, both(back)) == handover_from_worker.SEVERAL
    assert not (back.row_home / handover_staged.OUT).exists() and back.seat.writes() == before
    assert not back.seat.rows[ROW]["staged_at"] and nothing_went(back)


@pytest.mark.parametrize("tasks", [(), (MEMO,)])
def test_the_older_command_still_takes_a_request_of_one_task(two: Stand, tasks: tuple[str, ...]) -> None:
    ask(two, *tasks)
    given_back(two)
    assert staged(two, result(paper(two, MEMO), message="01MEMO is there.")) == handover_staged.ENDING
    held = json.loads((two.row_home / handover_staged.OUT / "record.json").read_text())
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
