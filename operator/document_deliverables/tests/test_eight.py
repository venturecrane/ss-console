"""The Coordinator, the Supervisor's look and the list of requests, with stand-ins for the agents over one fake seat: one
save and one reply, whatever stops them. Every value is invented."""

from __future__ import annotations

import fcntl
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest
import yaml

from document_deliverables.support.tests import test_result_bar as bar

from bin.lib import work_health_workspace_eight

from document_deliverables.delivery import save
from document_deliverables import supervisor
from document_deliverables.coordinator import coordinator, finish, ready_made, record, take, thread
from document_deliverables.coordinator.agents import page as page_of
from document_deliverables.seat import door as plumbing_seat
from document_deliverables.coordinator.record import Record
from document_deliverables.tests.plumbing.fake_seat import AFTER, HALF, ROW, Killed
from document_deliverables.tests.stand import APP, LATER, Stand, Wire, stand

__all__ = ["stand"]  # the fixture
OPERATOR = Path(__file__).resolve().parents[2]
STEPS = ["lead", "worker", "checker", "fix", "confirm"]
WRONG = "WRONG: the date.\nVERDICT: WRONG"
LATEST = "2026-01-05T12:30:00.000Z"
SSN = "219-09-9999"  # an invented number of the shape


def fixed_once(stand: Stand) -> None:
    """The Checker finds one thing wrong, and the Worker's fix puts it right."""
    stand.makes(words="The first draft.")
    stand.does["checker"] = lambda: WRONG
    stand.makes("fix", words="The mended draft.")


def dies_once(monkeypatch: pytest.MonkeyPatch, stand: Stand, when: Any) -> None:
    """The process gone at once, right after the first record for which ``when(what is written)`` is true."""
    save = Record.save

    def dies(self: Record, **now: Any) -> None:
        save(self, **now)
        if when(now):
            raise Killed

    with monkeypatch.context() as m, pytest.raises(Killed):
        m.setattr(Record, "save", dies)
        stand.go()


# -- one request, from the Lead to the reply ---------------------------------------------------------------------------


def test_a_request_is_planned_fixed_once_saved_once_answered_once(stand: Stand) -> None:
    fixed_once(stand)
    assert stand.go() == "filed" and stand.steps() == STEPS
    pages = [re.search(r"/(\w+)\.md and do", m) for _s, m in stand.ran]
    assert [m and m.group(1) for m in pages] == ["lead", "worker", "checker", "worker", "checker"]
    assert "WRONG: the date." in stand.given("fix") and "WRONG: the date." in stand.given("confirm")
    assert stand.sent().count("send_file") == 1 and stand.replies() == ["It is there."]
    (out,) = (stand.home / "outbox").iterdir()
    assert f"MONITOR {ROW} filed" in out.read_text() and stand.place.open_rows() == []
    assert not list((stand.home / "inbox").glob("pending-*"))


def test_an_answer_with_no_document_goes_out_once_through_the_real_door(
    stand: Stand, monkeypatch: pytest.MonkeyPatch
) -> None:
    wire = Wire(stand.seat)
    monkeypatch.setattr(subprocess, "run", wire.run)
    stand.door = finish.Route.open_seat(stand.rec)
    assert type(stand.door) is plumbing_seat.RealSeat
    laid = stand.row_home / "inputs" / "request"
    stand.does["lead"] = lambda: laid.stat() and None  # laid out by code before the Lead starts
    stand.does["worker"] = lambda: stand.back("answer", "The answer is four.")
    assert stand.go() == "filed" and stand.steps() == ["lead", "worker", "checker"]
    assert wire.verbs.count("deliver") == 1 and stand.replies() == ["The answer is four."] and not wire.placed


def test_a_request_taken_before_notes_were_laid_out_goes_on_without_them(
    stand: Stand, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its files were laid by the code before this: no ``person.txt``, and every page says "if there is one"."""
    fixed_once(stand)
    monkeypatch.setattr(thread, "person", lambda *_a: None)
    assert stand.go() == "filed" and stand.steps() == STEPS
    for page in ("lead", "worker", "checker"):
        text = " ".join(page_of(page).read_text().split())
        assert text.count("person.txt") == 1 and ("if there is one" in text or "If there is a `person.txt`" in text)


def test_every_agent_is_told_its_one_tool_and_the_worker_how_to_hand_back(stand: Stand) -> None:
    fixed_once(stand)
    assert stand.go() == "filed"
    given = {step: " ".join(m.split()) for step, m in stand.ran}
    assert len(given) == 5 and all(
        "Nobody resumes you." in g and "-m document_deliverables.tool <verb>" in g for g in given.values()
    )
    assert not any("row_tools" in g for g in given.values())
    form = page("worker").partition("## The hand-back")[2]
    assert "Nothing made at all is new_document with no files, never answer." in form
    assert '"rules": [{"how": "<stated or learned>", "message_id": "' in form and '"preferences"' not in form
    for step in ("worker", "fix"):
        assert "in the form your page ends with" in given[step]


# -- stopped, and started again ----------------------------------------------------------------------------------------


@pytest.mark.parametrize("step", STEPS)
def test_killed_after_any_step_it_goes_on_from_there(stand: Stand, step: str, monkeypatch: pytest.MonkeyPatch) -> None:
    fixed_once(stand)
    dies_once(monkeypatch, stand, lambda now: step in now.get("said", {}))
    assert stand.go() == "filed" and stand.steps() == STEPS
    assert stand.sent().count("send_file") == len(stand.replies()) == 1


def test_a_stopped_step_is_started_again_once_then_smds(stand: Stand, monkeypatch: pytest.MonkeyPatch) -> None:
    started: list[str] = []
    monkeypatch.setattr(supervisor, "start", lambda _place, row: started.append(row))
    monkeypatch.setattr(finish.Route, "open_seat", staticmethod(lambda _rec: stand.seat))
    stand.shim(("", 1), (f"RESTART {ROW}", 0.1), ("", 1), (f"SMD {ROW} It stopped twice at the plan.", 0.1))
    assert supervisor.look(stand.place)  # new: its Coordinator is started, and no agent is asked
    assert started == [ROW] and stand.asked() == []
    assert stand.go() == "stopped:agent_failed" and supervisor.look(stand.place)
    assert started == [ROW, ROW] and "stopped (agent_failed)" in stand.asked()[1][1]
    assert stand.go() == "stopped:agent_failed" and supervisor.look(stand.place)
    assert len(started) == 2 and "It stopped twice at the plan." in stand.told()
    assert stand.rec.state["ended"] == "person:supervisor" and stand.place.open_rows() == []
    assert stand.seat.rows[ROW]["taker"] == "workspace"  # still open on the seat, for SMD to finish


# -- the client writes again, or a reply goes out ----------------------------------------------------------------------


def writes_meanwhile(stand: Stand, step: str = "worker") -> None:
    """The client writes while the first work is made."""
    makes = stand.does.get(step)

    def works() -> None:
        if makes:
            makes()
        if len(stand.seat.mail["conv-1"]) == 1:
            stand.mail("And use the new date.")

    stand.does[step] = works


@pytest.mark.parametrize("killed", [False, True])
@pytest.mark.parametrize("changes", [False, True])
def test_a_new_email_before_saving_is_read_once_by_the_lead(
    stand: Stand, monkeypatch: pytest.MonkeyPatch, changes: bool, killed: bool
) -> None:
    stand.makes(message="The first.")
    writes_meanwhile(stand)
    stand.does["lead again"] = lambda: "2. Use the new date.\nLEAD: PLAN" if changes else "A thanks.\nLEAD: NO CHANGE"
    stand.makes("worker again", message="The second.")
    if killed:  # once as the second look is due, once after it
        dies_once(monkeypatch, stand, lambda now: "again" in now)
        dies_once(monkeypatch, stand, lambda now: "lead again" in now.get("said", {}))
    assert stand.go() == "filed" and "1. Do it." in stand.given("lead again")
    assert stand.steps() == ["lead", "worker", "checker", "lead again"] + ["worker again", "checker again"] * changes
    assert stand.replies() == ["The second." if changes else "The first."] and stand.sent().count("send_file") == 1


def test_a_second_new_email_before_saving_is_smds(stand: Stand) -> None:
    stand.makes()
    writes_meanwhile(stand)
    stand.does["lead again"] = lambda: stand.mail("And one more thing.", LATEST) or "A thanks.\nLEAD: NO CHANGE"
    assert stand.smds() == finish.NEW_EMAIL and not stand.seat.files()


@pytest.mark.parametrize("changes", [False, True])
def test_a_refusal_after_a_new_email_is_fixed_by_the_plan_that_stands(stand: Stand, changes: bool) -> None:
    """The Lead's NO CHANGE is no plan: the Worker is given the one it wrote before."""
    bad = f"It is there. The number is {SSN}."
    stand.makes(message="It is there." if changes else bad)
    writes_meanwhile(stand)
    stand.does["lead again"] = lambda: "2. Use the new date.\nLEAD: PLAN" if changes else "LEAD: NO CHANGE"
    stand.makes("worker again", message=bad)
    stand.makes("fix refused")
    assert stand.go() == "filed" and stand.replies() == ["It is there."]
    fix = stand.given("fix refused")
    assert ("2. Use the new date." in fix, "1. Do it." in fix, "NO CHANGE" in fix) == (changes, not changes, False)


# -- the endings that send nothing -------------------------------------------------------------------------------------


OURS = "ours-1"


@pytest.mark.parametrize("said", ["NOTHING ASKED", f"ALREADY ANSWERED {OURS}"])
@pytest.mark.parametrize("cut", ["", AFTER, HALF, "written"])
def test_nothing_to_do_closes_it_once_with_no_reply_whenever_it_is_cut(
    stand: Stand, monkeypatch: pytest.MonkeyPatch, said: str, cut: str
) -> None:
    answered = said != "NOTHING ASKED"
    stand.does["lead"] = lambda: f"Read it.\nLEAD: {said}"
    want = "closed:already_answered" if answered else "closed:nothing_asked"
    if cut == "written":
        dies_once(monkeypatch, stand, lambda now: "ended" in now)
    elif cut:
        stand.seat.fail(cut, op="handover_deliver")
        with pytest.raises(Killed):
            stand.go()
    assert stand.go() == want and stand.steps() == ["lead"]
    given = stand.seat.deliveries[ROW]
    assert given["form"] == want.removeprefix("closed:") and given.get("answered_by", "") == (OURS if answered else "")
    assert not stand.seat.replies and not stand.sent() and not list((stand.home / "inbox").glob("pending-*"))


def test_already_answered_by_no_named_message_is_smds(stand: Stand) -> None:
    """FALSIFIER: pass the empty id on, and the request closes as one that asked for nothing."""
    stand.does["lead"] = lambda: "LEAD: ALREADY ANSWERED"
    assert stand.smds() == "answered_by_missing" and ROW not in stand.seat.deliveries


def test_an_ending_the_seat_refuses_is_smds(stand: Stand) -> None:
    stand.does["lead"] = lambda: "LEAD: NOTHING ASKED"
    stand.seat.quiet_refusal = "still_owed"
    assert stand.smds() == "save_refused_still_owed"


def test_one_that_is_no_longer_ours_as_it_closes_is_left_alone(stand: Stand) -> None:
    """It went back to SMD between the Lead's words and the closing. FALSIFIER: name the code as the row's own look
    does, and SMD is told of a request it has already."""

    def leads() -> str:
        stand.seat.rows[ROW]["taker"] = "smd"
        return "LEAD: NOTHING ASKED"

    stand.does["lead"] = leads
    assert stand.go() == "closed:elsewhere" and stand.place.open_rows() == []
    assert not stand.seat.replies and not list((stand.home / "inbox").glob("pending-*"))


@pytest.mark.parametrize("now", [{"taker": "smd"}, {"closed": True}])
def test_one_closed_another_way_is_left_alone_at_the_next_step(stand: Stand, now: dict[str, Any]) -> None:
    stand.does["lead"] = lambda: stand.seat.rows[ROW].update(now)
    assert stand.go() == "closed:elsewhere" and stand.steps() == ["lead"]
    assert not stand.seat.replies and not list((stand.home / "inbox").glob("pending-*"))


@pytest.mark.parametrize("ending", [f"ALREADY ANSWERED {OURS}", "NO CHANGE"])
def test_a_reply_that_went_out_meanwhile_is_read_by_the_lead(stand: Stand, ending: str) -> None:
    stand.makes()
    works = stand.does["worker"]
    assert stand.seat.sent is not None
    ours = stand.seat.message(OURS, "A word by hand.", LATER, ours=True)
    stand.does["worker"] = lambda: works() or stand.seat.sent.append(ours)  # type: ignore[union-attr]
    stand.does["lead again"] = lambda: f"Read it.\nLEAD: {ending}"
    answered = ending != "NO CHANGE"
    assert stand.go() == ("closed:already_answered" if answered else "filed")
    assert len(stand.seat.replies) == stand.sent().count("send_file") == int(not answered)


# -- SMD's -------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("at", ["worker", "fix"])
def test_a_document_the_worker_could_not_make_is_smds_at_once(stand: Stand, at: str) -> None:
    """No Checker is asked about it, and nothing of it reaches the client."""
    fixed_once(stand)
    stand.does[at] = lambda: stand.back("new_document", "I could not make it.")
    assert stand.smds() == "not_made" and "could not make the document" in stand.told()
    assert stand.steps()[-1] == at and not stand.seat.files()


@pytest.mark.parametrize("again", ["", " refused"])
def test_a_slip_a_fix_brought_is_fixed_too_and_the_work_is_saved(stand: Stand, again: str) -> None:
    """FALSIFIER: end at the first confirm, and a finished document is lost over one wrong page number."""
    fixed_once(stand)
    if again:
        stand.makes(words=SSN)
        stand.does.pop("checker")
        stand.makes("fix refused", words="The mended draft, page 8.")
    slip = "WRONG: page 8 is page 9.\nVERDICT: WRONG"
    stand.does["confirm" + again] = lambda: slip
    stand.makes("fix 2" + again, words="The mended draft, page 9.")
    assert stand.go() == "filed" and len(stand.seat.files()) == len(stand.replies()) == 1
    assert stand.steps()[-4:] == [s + again for s in ("fix", "confirm", "fix 2", "confirm 2")]
    assert slip in stand.given("fix 2" + again) and slip in stand.given("confirm 2" + again)
    # The second check may only say "that was not fixed", so what was first found goes with it.
    first = stand.rec.state["refused"] if again else WRONG
    assert first in stand.given("fix 2" + again) and first in stand.given("confirm 2" + again)


def test_what_the_checker_still_finds_wrong_after_two_fixes_is_smds(stand: Stand) -> None:
    fixed_once(stand)
    stand.does["confirm"] = stand.does["confirm 2"] = lambda: WRONG
    assert stand.smds() == "still_wrong" and stand.steps() == [*STEPS, "fix 2", "confirm 2"] and not stand.seat.files()


@pytest.mark.parametrize("mended", [True, False])
@pytest.mark.parametrize("place", ["file", "reply"])
def test_a_social_security_number_goes_back_before_the_checker_then_is_smds(
    stand: Stand, place: str, mended: bool
) -> None:
    bad = {"words" if place == "file" else "message": f"The number is {SSN}."}
    stand.makes(**bad)
    stand.makes("worker back", **({} if mended else bad))
    code = f"{'Work.docx' if place == 'file' else 'the reply'} holds a full Social Security number"
    if mended:
        assert stand.go() == "filed" and stand.sent().count("send_file") == len(stand.replies()) == 1
    else:
        assert stand.smds() and not stand.seat.files()
        assert "The save refused:" in stand.told() and code in stand.told() and SSN not in stand.told()
    again = [] if mended else ["fix refused", "confirm refused"]
    assert stand.steps() == ["lead", "worker", "worker back", "checker", *again]
    assert code in stand.given("worker back") and SSN not in stand.given("worker back").split("This was sent back")[1]


def test_a_request_given_to_smd_can_still_be_answered_through_the_operator(stand: Stand) -> None:
    """FALSIFIER: end the request on the seat as SMD is told, and the seat refuses the reply a person has ready."""
    stand.does["lead"] = lambda: "LEAD: CANNOT TELL THE MATTER"
    assert stand.smds() == "matter_not_found"
    record = {"owed_id": ROW, "form": "answer", "files": [], "answer": [], "message": "By hand."}
    got = stand.seat.call("handover_deliver", record=record)
    assert got["ok"] and got["reply"] == "sent" and stand.replies() == ["By hand."]


def test_smd_is_told_which_staged_documents_have_been_sent(stand: Stand) -> None:
    """FALSIFIER: list the names alone, and whoever finishes by hand saves the first one a second time."""
    for name in ("1 First.docx", "2 Second.docx", "Third.docx"):
        save.keep(stand.row_home / "staged" / "filed" / name, b"x")
    save.keep(stand.row_home / "saves" / "receipt-file-0.json", {"file_id": ""})  # sent, and no answer yet
    stand.rec.tell_smd("invented", "Invented.")
    mark = " (already saved or sent: look on the matter before saving it again)"
    assert f"Staged documents: 1 First.docx{mark}; 2 Second.docx; Third.docx\n" in stand.told()


# -- the money ---------------------------------------------------------------------------------------------------------


def test_at_the_cost_limit_it_stops_and_tells_smd(stand: Stand, monkeypatch: pytest.MonkeyPatch) -> None:
    pages: list[str] = []
    monkeypatch.setattr(record, "page", pages.append)
    stand.shim(("1. Do it.\nLEAD: PLAN", 1), ("Written.", 48.8), ("Good.\nVERDICT: RIGHT", 1))
    works = Record.save

    def writes(self: Record, **now: Any) -> None:
        works(self, **now)
        if now.get("step") == "worker":
            stand.back("answer", "Four.")

    monkeypatch.setattr(Record, "save", writes)
    assert stand.go() == "person:cost_limit" and len(stand.asked()) == 2
    assert not stand.seat.replies and "cost limit" in stand.told() and pages == [f"monitor {ROW} cost_limit"]
    assert stand.seat.rows[ROW]["taker"] == "workspace"


# -- a ready-made run --------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("waits", [True, False])
def test_the_next_agent_waits_only_for_a_run_the_work_needs(
    stand: Stand, monkeypatch: pytest.MonkeyPatch, waits: bool
) -> None:
    stand.settings["ready_made"] = [{"name": "sorter", "describe": "x", "start": ["x"], "work_waits": waits}]
    going, slept = [True, True, False], list[float]()
    monkeypatch.setattr(ready_made, "running", lambda _home: going.pop(0) if going else False)
    monkeypatch.setattr(ready_made, "_begun", lambda _home: [{"name": "sorter"}])
    stand.does["worker"] = lambda: stand.back("answer", "Four.")
    rec = stand.rec
    assert rec.take()
    assert coordinator.Coordinator(rec, stand.seat, sleep=slept.append).run() == "filed" and len(slept) == 2 * waits
    rec.drop()


#: The run's stand-in: told it was given its money, as the firm's own program asks it, it leaves what a finished one does.
PROGRAM = """import json, os, shutil, sys
from pathlib import Path
from document_deliverables.support import side_run
home = Path(sys.argv[1]) / sys.argv[2]
assert side_run.given(home, "recipe")
shutil.copytree(sys.argv[3], home / "recipe")
run = os.environ["OPS_SIDE_RUN"].split()[1]
(home / "worker-runs" / (run + ".json")).write_text(json.dumps({"total_cost_usd": 1.0}))
print("done")
"""


@pytest.mark.parametrize("ran", [True, False])
def test_measured_work_is_saved_by_the_firms_own_settings_and_work_with_no_run_behind_it_is_not(
    stand: Stand, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ran: bool
) -> None:
    """The entry is the one in workspaces.json, ``accept`` and all; only what it starts is a stand-in. FALSIFIER: take
    ``accept`` from that entry, and the work nobody measured is saved."""
    spaces = json.loads((OPERATOR / "ops-machine" / "workspaces.json").read_text())["workspaces"].values()
    declared = [e for w in spaces for e in w.get("eight", {}).get("ready_made", [])]
    (entry,) = [e for e in declared if "document_deliverables.support.result_bar" in e.get("accept", [])]
    made = tmp_path / "made"
    covered = {"covered": {"covered": ["f-1"], "uncovered": []}, "read": [{"file_id": "f-1", "pages": [1]}]}
    bar.recipe(made, 1, "", bar.chronology(bar.MEASURED), record=covered)
    path = {**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)}  # what the workspace has installed
    monkeypatch.setattr(ready_made, "_there", lambda _settings, **more: {"env": path | more, "cwd": OPERATOR})
    start = ["{python}", "-c", PROGRAM, "{home_root}", "{row}", str(made / "recipe")]
    stand.settings["ready_made"] = [{**entry, "start": start}]
    stand.seat.rows[ROW]["document_class"] = "medical_chronology"

    def works() -> None:
        said = list[str]()
        if ran:
            assert ready_made.ready(stand.row_home, [entry["name"], "start"], stand.settings, said.append), said
            stop = time.monotonic() + 60
            while ready_made.running(stand.row_home) and time.monotonic() < stop:
                time.sleep(0.05)
        path = stand.rec.work / "Work.docx"
        path.write_bytes(bar.chronology(bar.MEASURED))
        stand.back("new_document", "It is there.", {"path": str(path), "folder_name": "Work"})

    stand.does |= {"worker": works, "fix refused": works}
    if ran:
        assert stand.go() == "filed" and stand.sent().count("send_file") == 1 and stand.steps()[-1] == "checker"
    else:
        assert stand.smds() and not stand.seat.files() and "chronology_not_measured" in stand.given("fix refused")


# -- the Supervisor's look ---------------------------------------------------------------------------------------------


def test_one_request_of_a_conversation_runs_at_a_time(stand: Stand, monkeypatch: pytest.MonkeyPatch) -> None:
    started: list[str] = []
    monkeypatch.setattr(supervisor, "start", lambda _place, row: started.append(row))
    monkeypatch.setattr(supervisor, "running", lambda _rec: True)
    monkeypatch.setattr(supervisor, "orders", lambda _place, _lines: {})
    monkeypatch.setattr(finish.Route, "open_seat", staticmethod(lambda _rec: stand.seat))
    second = ROW[:-1] + "N"
    stand.seat.add_row(second)
    assert take.take(stand.seat, stand.row_home.with_name(second), stand.settings) == take.TAKEN
    (stand.home / "inbox" / f"task-monitor-20260105T110000-{second}.md").write_text("More.\n")
    assert supervisor.look(stand.place) and supervisor.look(stand.place)
    assert started == [ROW]
    stand.rec.close("filed")
    assert supervisor.look(stand.place) and started == [ROW, second]


def test_a_request_a_person_holds_is_not_looked_at(stand: Stand, monkeypatch: pytest.MonkeyPatch) -> None:
    started: list[str] = []
    monkeypatch.setattr(supervisor, "start", lambda _place, row: started.append(row))
    monkeypatch.setattr(supervisor.thread, "held_by_person", lambda home: home == stand.row_home)
    assert supervisor.look(stand.place) and started == []


def test_a_look_that_hangs_is_killed_and_gives_no_orders(stand: Stand, monkeypatch: pytest.MonkeyPatch) -> None:
    stand.shim()
    (stand.root / "claude").write_text(f"#!/bin/sh\nsleep 3\ntouch {stand.root}/lived\n")
    monkeypatch.setattr(supervisor, "LOOK_S", 0.5)
    began = time.time()
    assert supervisor.orders(stand.place, ["x"]) == {} and time.time() - began < 2.5
    time.sleep(3)
    assert not (stand.root / "lived").exists()


def test_one_bad_request_holds_up_no_other(stand: Stand, monkeypatch: pytest.MonkeyPatch) -> None:
    started: list[str] = []
    monkeypatch.setattr(supervisor, "start", lambda _place, row: started.append(row))
    bad = ROW[:-1] + "A"
    (stand.home / "inbox" / f"task-monitor-20260105T090000-{bad}.md").write_text("Bad.\n")
    (stand.home / "state" / "monitor" / "eight" / bad).mkdir(parents=True)
    (stand.home / "state" / "monitor" / "eight" / bad / "state.json").write_text("{")
    assert supervisor.look(stand.place) is False and started == [ROW]


@pytest.mark.parametrize("value", [None, True, False, "true", "Standalone"])
def test_only_the_one_word_switches_them_on_and_those_taken_here_are_still_theirs(stand: Stand, value: object) -> None:
    """FALSIFIER: take any true value for on. FALSIFIER: leave a request taken here to the lead before them, which cannot
    read its receipts."""
    new = ROW[:-1] + "N"
    (stand.home / "inbox" / f"task-monitor-20260105T110000-{new}.md").write_text("New.\n")
    assert stand.place.switch() and stand.place.open_rows() == [ROW, new]
    stand.switch(**({} if value is None else {"eight": value}))
    assert not stand.place.switch() and stand.place.open_rows() == [ROW]


def test_what_the_workspaces_tick_runs_by_the_switch(stand: Stand, monkeypatch: pytest.MonkeyPatch) -> None:
    """bin/ops-supervisor itself: on, the Supervisor; off, nothing at all, said by exit 1 and one page while a request waits."""
    tmp = stand.root
    (stand.home / "state" / "monitor" / "eight" / ROW / take.ROUTE).unlink()
    lock = "import fcntl, sys\ntry:\n    fcntl.flock(int(sys.argv[2]), 6)\nexcept OSError:\n    sys.exit(1)\n"
    for name, text in (
        ("flock", f"#!{sys.executable}\n{lock}"),
        ("curl", f'#!/bin/sh\necho "$@" >> {tmp}/pages\n'),
        ("ops-job", '#!/bin/sh\nexec "$@"\n'),
        ("python", f'#!/bin/sh\necho "$2" >> {tmp}/ran\n'
                   f'[ "$2" != document_deliverables.supervisor ] || exit $(cat {tmp}/fails)\n'),
    ):  # fmt: skip
        (tmp / name).write_text(text)
        (tmp / name).chmod(0o755)
    (tmp / "lib.sh").write_text("checkout_to_main() { :; }\n")
    for name, value in (("OPS_REPO", str(stand.repo)), ("OPS_RUN", str(OPERATOR / "ops-machine/run")),
                        ("OPS_PY", f"{tmp}/python"),
                        ("OPS_CHECKOUT_LIB", f"{tmp}/lib.sh"), ("PATH", f"{tmp}:/usr/bin:/bin"),
                        ("OPS_JOB", f"{tmp}/ops-job"),
                        ("OPS_HC_URL", "https://hc.invalid/x")):  # fmt: skip
        monkeypatch.setenv(name, value)
    (stand.home / ".ops-secrets").write_text(f"export OPS_SEAT_APP={APP}\n")  # where the workspace has it

    def tick(fails: int = 0, **more: str) -> tuple[bool, int]:
        """Whether the Supervisor ran, and the tick's exit."""
        (tmp / "ran").unlink(missing_ok=True)
        (tmp / "fails").write_text(str(fails))
        stand.switch(model="model-x", **more)
        done = subprocess.run([str(OPERATOR / "ops-machine/bin/ops-supervisor")], check=False, timeout=30)  # noqa: S603 - no shell: this checkout's own bin/ops-supervisor
        ran = (tmp / "ran").read_text().split() if (tmp / "ran").exists() else []
        assert ran in ([], ["document_deliverables.supervisor"])  # nothing else is ever run
        return bool(ran), done.returncode

    def paged(code: str) -> int:
        return (tmp / "pages").read_text().count(code) if (tmp / "pages").exists() else 0

    assert tick(eight="standalone") == (True, 0) and not (tmp / "pages").exists()
    for fails, pages in ((1, 1), (1, 1), (0, 1), (1, 2)):  # a failed look is paged once, until one works
        assert tick(fails, eight="standalone") == (True, 0)
        assert paged("monitor_supervisor_failed") == pages
    for _ in range(2):  # off, with a request waiting
        assert tick() == (False, 1) and paged("monitor_switched_off") == 1


# -- the list of requests ----------------------------------------------------------------------------------------------


def lines(stand: Stand) -> dict[str, list[str]]:
    said = [x.split() for x in record.listed(stand.place)]
    assert said[-1] == ["EIGHTLISTED"] and all(len(x) == 6 and x[0] == "EIGHT" for x in said[:-1])
    return {x[1]: x[2:] for x in said[:-1]}


def test_the_list_says_where_every_request_stands_and_nothing_of_the_client(stand: Stand) -> None:
    """FALSIFIER: end on the first record that cannot be read, and the requests after it are never said."""
    bad = ROW[:-1] + "0"
    at = stand.home / "state" / "monitor" / "eight"
    (at / bad).mkdir()
    (at / bad / "state.json").write_text("{")
    step, _since, how, run = lines(stand)[ROW]
    assert (step, how, run) == ("-", "open", "-") and lines(stand)[bad][0] == "unreadable"
    stand.makes()
    writes_meanwhile(stand)
    seen: list[list[str]] = []

    def leads() -> None:
        rec = stand.rec
        rec.state["at"] = time.time() - 7300
        (rec.dir / "state.json").write_text(json.dumps(rec.state))
        (stand.row_home / ready_made.LOCK).parent.mkdir(parents=True, exist_ok=True)
        with (stand.row_home / ready_made.LOCK).open("w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            seen.append(lines(stand)[ROW])
        seen.append(lines(stand)[ROW])

    stand.does["lead again"] = leads
    assert stand.go() == "filed"
    assert [(s, how, run) for s, _n, how, run in seen] == [("lead-again", "open", "run"), ("lead-again", "open", "-")]
    assert all(7300 <= int(n) < 7400 for _s, n, _h, _r in seen)
    assert lines(stand)[ROW][0] == "finish" and lines(stand)[ROW][2:] == ["filed", "-"]


@pytest.mark.parametrize("on", [True, False])
def test_a_request_no_tick_has_claimed_is_open_and_the_hourly_check_says_so(stand: Stand, on: bool) -> None:
    """FALSIFIER: go by the claimed tasks alone, and a request nobody touched for nine hours reads as closed."""
    (task,) = (stand.home / "inbox").glob("task-monitor-*.md")
    task.rename(task.with_name(task.name.removeprefix("task-")))
    stand.switch(eight="standalone" if on else "off")
    route = stand.home / "state" / "monitor" / "eight" / ROW / take.ROUTE
    for hours, found in ((9, [work_health_workspace_eight.STALLED_KIND]), (1, [])):
        os.utime(route, (time.time() - hours * 3600 - 60,) * 2)
        assert lines(stand)[ROW][2:] == ["open", "-"]
        reading = {"eight": work_health_workspace_eight.parse("\n".join(record.listed(stand.place)))}
        ws = {"app": "ops-one", "seat": "one", "slug": "one"}
        items = work_health_workspace_eight.items(ws, reading, datetime.now(timezone.utc))
        assert [i.kind for i in items] == found and all(ROW in i.what for i in items)
    assert stand.place.tasks() == [] and stand.place.open_rows() == []  # the Supervisor starts nothing from it


def test_claimed_and_unclaimed_tasks_with_and_without_a_record_are_all_listed(stand: Stand) -> None:
    """Not the shape the fix was built from: the switch off, three requests at once, two of them with no route."""
    unclaimed, claimed = ROW[:-1] + "7", ROW[:-1] + "8"
    for name in (f"monitor-20260105T100000-{unclaimed}.md", f"task-monitor-20260105T100000-{claimed}.md",
                 f"closed-monitor-20260105T100000-{ROW[:-1]}9.md", "monitor-note.md"):  # fmt: skip
        at = stand.home / "inbox" / name
        at.write_text("")
        os.utime(at, (time.time() - 7300,) * 2)
    stand.switch(eight="off")
    said = lines(stand)
    assert {row: how for row, (_step, _n, how, _run) in said.items()} == dict.fromkeys(
        (ROW, unclaimed, claimed), "open"
    )
    assert all(7300 <= int(said[row][1]) < 7400 for row in (unclaimed, claimed))


def test_a_task_claimed_as_the_list_is_read_hides_no_other(stand: Stand, monkeypatch: pytest.MonkeyPatch) -> None:
    gone = ROW[:-1] + "7"
    at = stand.home / "inbox" / f"monitor-20260105T100000-{gone}.md"
    at.write_text("")
    monkeypatch.setattr(record.Record, "_read", lambda self: at.unlink(missing_ok=True) or {"step": ""})
    assert lines(stand)[gone][1:3] == ["0", "open"] and ROW in lines(stand)


def test_the_list_as_a_command(stand: Stand, capsys: pytest.CaptureFixture[str]) -> None:
    stand.does["lead"] = lambda: "LEAD: CANNOT TELL THE MATTER"
    stand.go()
    capsys.readouterr()
    assert record.main(["--seat-app", APP, "--repo", str(stand.repo)]) == 0
    first, last = capsys.readouterr().out.splitlines()
    assert re.fullmatch(rf"EIGHT {ROW} lead \d+ person:matter_not_found -", first) and last == "EIGHTLISTED"


def test_the_hourly_check_runs_it_by_the_name_it_says(stand: Stand) -> None:
    """Our own machine may be a release behind this tree (bin/tests pins the name in its command). FALSIFIER: take away document_deliverables/record.py."""
    stand.does["lead"] = lambda: "LEAD: CANNOT TELL THE MATTER"
    stand.go()
    env = {"HOME": str(stand.home), "PATH": os.environ["PATH"], "PYTHONPATH": os.pathsep.join(sys.path)}
    for program in ("document_deliverables.record", "document_deliverables.coordinator.record"):
        argv = [sys.executable, "-m", program, "--seat-app", APP, "--repo", str(stand.repo)]
        ran = subprocess.run(argv, env=env, capture_output=True, text=True, check=False)  # noqa: S603 - this python, on this tree's own module
        assert ran.returncode == 0 and f" {ROW} lead " in ran.stdout and len(ran.stdout.splitlines()) == 2, ran.stderr


# -- the pages ---------------------------------------------------------------------------------------------------------


def test_no_kind_of_document_is_named_in_the_pages_or_the_code() -> None:
    """The names are the registry's own; one the finish itself uses as a form of result is a word, not a kind."""
    kinds = yaml.safe_load((OPERATOR / "contracts" / "document-kinds.yaml").read_text())["kinds"]
    names = {k["key"] for k in kinds} - set(finish.FORMS)
    assert len(names) > 10
    named = re.compile(r"\b(" + "|".join(n.replace("_", "[_ -]") for n in sorted(names)) + r")s?\b", re.I)
    # What a request is worked with, where a kind has its own code, and how each kind reads a page of a file.
    other = (
        "tests/",
        "runs/",
        "support/",
        "pickup/",
        "library/by_hand/",
        "library/keeper/",
        "matter_file/paid/",
        "matter_file/papers/",
        "matter_file/stages/",
        "seat/calls/",
        "seat/wire/",
        "worker/",
        "coordinator/seat_task.py",
    )
    system = Path(finish.__file__).resolve().parents[1]
    code = [p for p in system.rglob("*.py") if not p.relative_to(system).as_posix().startswith(other)]
    for path in [*map(page_of, AGENTS), *system.rglob("README.md"), *code]:
        assert not named.search(path.read_text()), path.name


AGENTS = ("lead", "worker", "checker", "supervisor")


def page(name: str) -> str:
    return " ".join(page_of(name).read_text().split())


def test_smds_notes_are_read_below_the_clients_own_words_and_prove_nothing() -> None:
    worker, checker = page("worker"), page("checker")
    assert "smd-notes.txt, read it." in worker and "It is never proof for a finding." in checker
    assert "Never quote them, mention them to the client or call them the client's rule." in worker
    assert "beginning NOTE DISAGREES, above the VERDICT line." in checker


def test_the_worker_keeps_what_a_paper_stated_and_never_weakens_a_denial() -> None:
    worker = page("worker")
    assert (
        "every fact it stated, unless the request undoes one, leaves it out or asks for a cut that takes it." in worker
    )
    assert "One the file does not show stays, and the reply says so." in worker
    assert "A denial, a defense or a point pleaded on information and belief is not such a sentence." in worker
    assert "filed or sent to the other side names it is the signer's to decide." in worker


def test_a_reply_adds_nothing_and_still_says_what_was_assumed_missing_or_not_made() -> None:
    worker = page("worker")
    assert "Beyond the answer and what this page tells you to say, add nothing" in worker
    assert "Every condition and deadline on what you do say stays." in worker
    assert "what you assumed, what you could not find, and what the reader must know or do" in worker
    assert "say plainly in the reply what was not made" in worker


def test_another_persons_paper_never_lends_its_signer_to_the_work() -> None:
    assert (
        "from another person's paper, name that person in the plan, and say that the caption, signature block and "
        "personal details are the signer's." in page("lead")
    )
    checker = page("checker")
    assert "name, bar number or contact details left in the work from the paper it started from is WRONG." in checker


def test_a_rule_that_points_to_other_rules_is_held_to_all_of_them_on_the_printed_page() -> None:
    lead, worker, checker = page("lead"), page("worker"), page("checker")
    assert "A rule with no such line was not checked." in checker
    for text in (worker, checker):  # "with line 1" is that line: a name just above it was passed as spacing, 2026-12-30
        assert "level with that number" in text.replace("level with that\n  number", "level with that number")
    assert "brings in every requirement they set" in worker and "brings in every requirement they set" in checker
    assert "one they said to leave or are holding, and one filed, served or sent" in lead
    assert "change no earlier paper they did not ask for" in lead
    for text in (lead, checker):  # the plan and the check allow the same changes, or no version of a paper passes both
        assert "that rule, and the rules it points to, plainly set" in text.replace(
            "that rule and the rules it points to", "that rule, and the rules it points to,"
        )


def test_the_checker_tells_an_amended_paper_from_a_later_draft_and_reads_where_it_goes() -> None:
    checker = page("checker")
    assert "An amended or supplemental paper is a new paper, and a later draft of one on the matter" in checker
    assert "Read the reply and any notes" in checker and "the folder named for it" in checker
