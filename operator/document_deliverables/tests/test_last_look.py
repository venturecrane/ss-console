"""The reply is true of the matter as it goes: what came in while the work was checked and saved is read before it is sent,
once. Every value is invented."""

from __future__ import annotations

import json
from collections.abc import Callable
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from records_contract import first_copy

from document_deliverables.delivery import reply, save
from document_deliverables import tool
from document_deliverables.coordinator.finish import Route
from document_deliverables.matter_file import files
from document_deliverables.coordinator import agents, limit, ready_made, thread
from document_deliverables.plumbing import LISTING
from document_deliverables.tests.plumbing.fake_seat import AFTER, BEFORE, FOLDER, MATTER, ROW, Killed, killed_everywhere
from document_deliverables.tests.stand import LATER, Stand
from document_deliverables.tests.stand import stand as own
from document_deliverables.tests.test_strip import word

__all__ = ["own"]  # the fixture
STEPS = ["lead", "worker", "checker"]
LOOK = [*STEPS, "last look"]
FIRST, FIXED = "The answer has not come in.", "The answer has come in."


def lists(own: Stand) -> None:
    """The Worker's `list`, asked again where the seat did not answer."""
    for _ in range(3):
        row = thread.still_ours(own.seat, own.row_home)
        if not isinstance(row, str) and files.list_files(own.seat, own.row_home, row, lambda _line: None):
            return
    raise AssertionError("the matter was not listed")


def made(own: Stand, message: str = FIRST, **more: Any) -> None:
    """The Worker lists the matter, then makes one new document and the reply."""

    def works() -> None:
        lists(own)
        own.back("new_document", message, {"path": own.work(), "folder_name": "Work"}, **more)

    own.does["worker"] = works


def says(own: Stand, text: str, end: str = "REPLY: CORRECTED") -> None:
    own.does["last look"] = lambda: (own.rec.work / "corrected-reply.txt").write_text(text) and f"Read.\n{end}"


def adds(own: Stand, name: str, data: bytes) -> None:
    """Somebody adds a paper while the check goes on."""
    own.does["checker"] = lambda: (own.seat.add_file(name, data), None)[1]


def during(own: Stand, op: str, does: Callable[[], object], times: int = 1) -> None:
    """``does`` as the seat takes the next ``op``: somebody at the client, while our own call goes on."""
    call, left = own.seat.call, [times]

    def taken(asked: str, **args: Any) -> dict[str, Any]:
        got = call(asked, **args)
        if asked == op and left[0]:
            left[0] -= 1
            does()
        return got

    own.seat.call = taken  # type: ignore[method-assign]


def since_opened(own: Stand, seconds: float = 60) -> str:
    """The client's system's time for something done this long after the request was opened; less than 0: before."""
    at = datetime.fromtimestamp(own.rec.state["opened"], UTC) + timedelta(seconds=seconds)
    return f"{at:%Y-%m-%dT%H:%M:%S.%f}Z"


def listings(own: Stand) -> int:
    """How often the matter was listed after the last file went."""
    asked = [c.op for c in own.seat.calls]
    sends = [n for n, op in enumerate(asked) if op in ("send_file", "send_version")]
    return asked[sends[-1] if sends else 0 :].count("matter_listing")


def came(own: Stand) -> list[str]:
    return [f["name"] for f in json.loads((own.row_home / reply.SINCE).read_text())["files"]]


def test_with_nothing_new_the_reply_goes_as_written_after_one_more_listing(own: Stand) -> None:
    own.seat.add_file("Old.pdf", b"old")
    made(own)
    assert own.go() == "filed" and own.steps() == STEPS and own.replies() == [FIRST]
    assert listings(own) == 2  # the save's own look for its file, and this one
    assert not (own.row_home / reply.SINCE).exists() and not own.rec.state["last_look"]


def test_a_paper_that_came_in_while_we_saved_is_read_and_the_reply_put_right(own: Stand) -> None:
    """FALSIFIER: send the record as it was made (finish.py ``_saved``)."""
    tag = "[act A-1]"
    own.seat.rows[ROW]["envelope"] = {"seat_notes": [{"text": f"Not done: Move the date. {tag} Say go ahead."}]}
    made(own)
    during(own, "send_file", lambda: own.seat.add_file("Answer.pdf", b"answer"))
    says(own, FIXED)
    assert own.go() == "filed" and own.steps() == LOOK and came(own) == ["Answer"]
    assert own.replies() == [f"{FIXED}\n\n{tag} Say go ahead."] and own.sent() == ["send_file"]
    told = own.given("last look")
    assert "/worker/worker.md" in told and f"{own.row_home}/{reply.SINCE}" in told and FIRST in told and tag in told
    assert "Answer" in (own.row_home / LISTING).read_text()  # so `fetch` gives it its own name


def test_an_act_seen_done_is_not_put_back_under_a_corrected_reply(own: Stand) -> None:
    tag = "[act A-1]"
    own.seat.rows[ROW]["envelope"] = {"seat_notes": [{"text": f"Not done: Move the date. {tag} Say go ahead."}]}
    made(own, acts_done=[tag])
    during(own, "send_file", lambda: own.seat.add_file("Answer.pdf", b"answer"))
    says(own, FIXED)
    assert own.go() == "filed" and own.replies() == [FIXED]


def test_a_paper_that_touches_nothing_leaves_the_reply_as_it_was(own: Stand) -> None:
    made(own)
    during(own, "send_file", lambda: own.seat.add_file("Bill.pdf", b"bill"))
    says(own, "Not to be sent.", "**REPLY: AS IT IS.**")
    assert own.go() == "filed" and own.steps() == LOOK and own.replies() == [FIRST]


def test_a_paper_that_came_in_before_the_save_is_read_too_whoever_put_it_there(own: Stand) -> None:
    """Our own saved work of another request among them: this one's reply was written without it."""
    made(own)
    adds(own, "Work of another request.docx", word("Other work."))
    says(own, FIXED)
    assert own.go() == "filed" and came(own) == ["Work of another request"] and own.replies() == [FIXED]


def test_our_new_version_is_no_news_and_a_new_version_of_a_paper_it_rests_on_is(own: Stand) -> None:
    """A variation the fix was not built from: nothing was added, one paper was replaced. FALSIFIER: go by ids alone."""
    ours, theirs = own.seat.add_file("Draft.docx", word("Theirs.")), own.seat.add_file("Record.pdf", b"one")

    def works() -> None:
        lists(own)
        own.fetch(ours)
        own.back("revision", FIRST, {"path": own.work(words="Theirs and ours."), "file_id": ours})

    own.does["worker"] = works
    newer = {"data": b"one and two", "version": 2, "modified": since_opened(own)}
    during(own, "send_version", lambda: own.seat.matters[MATTER]["files"][theirs].update(newer))
    says(own, FIXED)
    assert own.go() == "filed" and came(own) == ["Record"] and own.replies() == [FIXED]
    assert own.sent() == ["send_version"]


def test_an_answer_with_no_document_is_held_to_it_too(own: Stand) -> None:
    own.does["worker"] = lambda: (lists(own), own.back("answer", FIRST))
    adds(own, "Answer.pdf", b"answer")
    says(own, FIXED)
    assert own.go() == "filed" and own.steps() == LOOK and own.replies() == [FIXED] and not own.sent()


@pytest.mark.parametrize("form", ["answer", "new_document"])
def test_an_email_during_the_look_is_the_next_requests_and_the_corrected_reply_goes(own: Stand, form: str) -> None:
    """FALSIFIER: let an answer be readied again after the look: it goes back to the Lead, and what the look put right is
    lost or put on another reply."""
    made(own)
    if form == "answer":
        own.does["worker"] = lambda: (lists(own), own.back("answer", FIRST))
    adds(own, "Answer.pdf", b"answer")

    def look() -> str:
        own.mail("Another thing.", LATER)
        (own.rec.work / "corrected-reply.txt").write_text(FIXED)
        return "REPLY: CORRECTED"

    own.does["last look"] = look
    assert own.go() == "filed" and own.steps() == LOOK and own.replies() == [FIXED]


def test_a_paper_that_comes_in_during_the_look_starts_no_second_one(own: Stand) -> None:
    made(own)
    during(own, "send_file", lambda: own.seat.add_file("Answer.pdf", b"answer"))

    def look() -> str:
        own.seat.add_file("One more.pdf", b"more")
        (own.rec.work / "corrected-reply.txt").write_text(FIXED)
        return "REPLY: CORRECTED"

    own.does["last look"] = look
    assert own.go() == "filed" and own.steps() == LOOK and own.replies() == [FIXED]


@pytest.mark.parametrize(("when", "op"), [(BEFORE, "handover_deliver"), (AFTER, "handover_deliver")])
def test_a_program_stopped_at_the_reply_looks_and_asks_no_second_time(own: Stand, when: str, op: str) -> None:
    made(own)
    during(own, "send_file", lambda: own.seat.add_file("Answer.pdf", b"answer"))
    says(own, FIXED)
    own.seat.fail(when, None, op)
    with pytest.raises(Killed):
        own.go()
    before = listings(own)
    assert own.go() == "filed" and own.steps() == LOOK and listings(own) == before
    assert own.replies() == [FIXED] and own.sent() == ["send_file"]


@pytest.mark.parametrize("code", ["seat_unreachable", "timeout_expired", "a_refusal"])
def test_a_look_that_cannot_be_taken_never_holds_the_reply_and_is_on_the_record(own: Stand, code: str) -> None:
    """FALSIFIER: ask for the listing as every other answer is asked for (save.py ``asked``)."""
    made(own)
    seen = own.seat._op_read_sha

    def last(**args: Any) -> dict[str, Any]:  # the save has seen its file: the next listing is the look's
        own.seat.fail(BEFORE, code, "matter_listing", times=9)
        return seen(**args)

    own.seat._op_read_sha = last  # type: ignore[method-assign]
    assert own.go() == "filed" and own.steps() == STEPS and own.replies() == [FIRST]
    assert own.rec.state["last_look"] == f"not_taken:{code}"


@pytest.mark.parametrize("listed", [False, True])
def test_with_no_list_of_this_matter_there_is_nothing_to_tell_a_new_paper_by(own: Stand, listed: bool) -> None:
    """None was taken, or it is of the matter the request was on before: neither makes the whole file news."""
    own.seat.add_file("Old.pdf", b"old", MATTER)
    own.makes(message=FIRST)
    if listed:
        lists(own)
        (own.row_home / files.OF_MATTER).write_text("matter-before")
    assert own.go() == "filed" and own.steps() == STEPS and own.replies() == [FIRST] and listings(own) == 1


def answered(own: Stand) -> None:
    """The one paper most of these need: it comes in while we save."""
    made(own)
    during(own, "send_file", lambda: own.seat.add_file("Answer.pdf", b"answer"))


def went_as_written(own: Stand, why: str) -> None:
    """The client has the reply that was checked, once, and the record says why it was not looked over."""
    assert own.go() == "filed" and own.replies() == [FIRST] and own.sent() == ["send_file"]
    assert own.rec.state["last_look"] == f"not_taken:{why}" and own.rec.state["ended"] == "filed"


@pytest.mark.parametrize(
    ("text", "end", "why"),
    [
        ("His number is 123-45-6789.", "REPLY: CORRECTED", "ssn"),
        (" ", "REPLY: CORRECTED", "empty"),
        (FIXED, "It is put right.", "no_ending"),
        ("x" * (len(FIRST) + reply.MOST_ADDED + 1), "REPLY: CORRECTED", "too_long"),
    ],
)
def test_a_correction_that_cannot_go_is_dropped_and_the_reply_goes_as_written(
    own: Stand, text: str, end: str, why: str
) -> None:
    """FALSIFIER: make it SMD's, and the client has a saved document and no word of it."""
    answered(own)
    says(own, text, end)
    went_as_written(own, why)
    assert own.steps() == LOOK


def ends(own: Stand, said: dict[str, Any] | None, then: type[BaseException] | None = None) -> None:
    """The look's run leaves ``said`` as its result, None: nothing, and ``then`` its Coordinator dies."""
    launch = agents.launch

    def run(place: Any, message: str, usd: float, sid: str, out: Path, *more: Any) -> None:
        launch(place, message, usd, sid, out, *more)
        if own.rec.state["step"] == reply.LAST_LOOK:
            out.unlink() if said is None else out.write_text(json.dumps(said))
            if then:
                raise then

    own.patch.setattr(agents, "launch", run)


@pytest.mark.parametrize(
    ("said", "why"),
    [
        ({"subtype": "error_max_budget_usd", "is_error": True, "total_cost_usd": 1.0}, "cost_limit"),
        ({"subtype": "success", "is_error": True, "result": "It broke."}, "agent_failed"),
        ({"subtype": "success", "is_error": False, "result": " "}, "agent_failed"),
        (None, "agent_killed"),
    ],
)
def test_a_look_that_stops_costs_no_reply(own: Stand, said: dict[str, Any] | None, why: str) -> None:
    """FALSIFIER: run it as any other step, and the request is SMD's with the work saved and nothing said."""
    answered(own)
    says(own, FIXED)
    ends(own, said)
    went_as_written(own, why)
    assert own.steps() == LOOK and not list((own.home / "inbox").glob("pending-*"))


def test_with_too_little_left_no_look_is_started_and_the_reply_goes(own: Stand) -> None:
    made(own)

    def spent() -> None:
        own.seat.add_file("Answer.pdf", b"answer")
        (own.row_home / limit.LIMIT).write_text("0.10")

    during(own, "send_file", spent)
    went_as_written(own, "cost_limit")
    assert own.steps() == STEPS


@pytest.mark.parametrize("finished", [True, False])
def test_a_coordinator_killed_during_the_look_pays_for_no_second_one(own: Stand, finished: bool) -> None:
    """One that had finished is taken, with the correction it wrote; one that had not is let go. The step's own new
    start is there, whatever the steps before it used up."""
    answered(own)
    says(own, FIXED)
    own.rec.save(restarts=1)
    good = {"subtype": "success", "is_error": False, "result": "REPLY: CORRECTED", "total_cost_usd": 0.01}
    ends(own, good if finished else None, Killed)
    with pytest.raises(Killed):
        own.go()
    assert own.rec.state["restarts"] == 0
    assert own.go() == "filed" and own.steps() == LOOK and own.replies() == [FIXED if finished else FIRST]
    assert own.rec.state["last_look"] == ("" if finished else "not_taken:agent_killed")


def test_a_correction_file_from_before_the_look_is_never_what_goes(own: Stand) -> None:
    made(own)
    works = own.does["worker"]
    own.does["worker"] = lambda: ((own.rec.work / reply.CORRECTED).write_text("Not this."), works(), None)[2]
    during(own, "send_file", lambda: own.seat.add_file("Answer.pdf", b"answer"))
    own.does["last look"] = lambda: "REPLY: CORRECTED"
    went_as_written(own, "empty")


@pytest.mark.parametrize("n", [reply.MOST_PAPERS, reply.MOST_PAPERS + 1])
def test_a_whole_set_filed_at_once_is_not_read_over_again(own: Stand, n: int) -> None:
    made(own)
    during(own, "send_file", lambda: [own.seat.add_file(f"Record {k}.pdf", b"page") for k in range(n)])
    says(own, FIXED)
    if n > reply.MOST_PAPERS:
        went_as_written(own, "too_many_papers")
        assert own.steps() == STEPS
    else:
        assert own.go() == "filed" and own.replies() == [FIXED] and len(came(own)) == n


TAG = "[act A-1]"
WANT = {"rule": "Use short lines.", "how": "stated"}


@pytest.mark.parametrize("older", [False, True])
def test_the_look_changes_nothing_of_what_was_checked_but_the_reply(own: Stand, older: bool) -> None:
    """It writes over the result: the act seen done and the rules stay as the Checker saw them.
    ``older``: a release before kept the plan without them, and a request it was finishing reads them where they were."""
    own.seat.rows[ROW]["envelope"] = {"seat_notes": [{"text": f"Not done: Move the date. {TAG} Say go ahead."}]}
    made(own, acts_done=[TAG], rules=[WANT])
    during(own, "send_file", lambda: own.seat.add_file("Answer.pdf", b"answer"))
    own.does["checker"] = lambda: "Good.\nVERDICT: RIGHT"
    kept: list[Any] = []
    own.patch.setattr(Route, "_teach", lambda self: kept.extend(reply.as_checked(self.rec, "rules")))

    def look() -> str:
        if older:
            plan = json.loads((own.row_home / save.PLAN).read_text())
            del plan["acts_done"], plan["rules"]
            (own.row_home / save.PLAN).write_text(json.dumps(plan))
        else:
            own.back("answer", "Another reply.", acts_done=[], rules=[{**WANT, "rule": "Theirs."}])
        (own.rec.work / reply.CORRECTED).write_text(FIXED)
        return "REPLY: CORRECTED"

    own.does["last look"] = look
    assert own.go() == "filed" and own.replies() == [FIXED] and kept == [WANT]


@pytest.mark.parametrize("form", ["new_document", "revision"])
@pytest.mark.parametrize("corrected", [True, False])
def test_a_colleague_who_works_on_our_saved_document_during_the_look_costs_no_reply(
    own: Stand, form: str, corrected: bool
) -> None:
    """FALSIFIER: name the bytes we saved (save.py ``as_they_are``): the seat ends the request with nothing said.
    What the colleague made of it stays, and is never written over."""
    answered(own)
    op = "send_file"
    if form == "revision":
        op, theirs = "send_version", own.seat.add_file("Draft.docx", word("Theirs."))

        def works() -> None:
            lists(own)
            own.fetch(theirs)
            own.back("revision", FIRST, {"path": own.work(words="Theirs and ours."), "file_id": theirs})

        own.does["worker"] = works
        during(own, op, lambda: own.seat.add_file("Answer.pdf", b"answer"))
    edited = word("Theirs, ours and a colleague's.")

    def look() -> str:
        ours = next(f for f in own.seat.matters[MATTER]["files"].values() if f["name"].endswith(".docx"))
        ours.update(data=edited, version=ours["version"] + 1)
        (own.rec.work / reply.CORRECTED).write_text(FIXED)
        return "REPLY: CORRECTED" if corrected else "REPLY: AS IT IS"

    own.does["last look"] = look
    assert own.go() == "filed" and own.replies() == [FIXED if corrected else FIRST] and own.sent() == [op]
    assert [f["data"] for f in own.seat.matters[MATTER]["files"].values() if f["name"].endswith(".docx")] == [edited]


def test_a_colleague_who_works_on_it_while_the_program_is_down_costs_no_reply_either(own: Stand) -> None:
    """A variation: no paper came and no look was had; the program died between the save and the reply."""
    theirs = own.seat.add_file("Draft.docx", word("Theirs."))
    edited = word("Theirs, ours and a colleague's.")

    def works() -> None:
        lists(own)
        own.fetch(theirs)
        own.back("revision", FIRST, {"path": own.work(words="Theirs and ours."), "file_id": theirs})

    own.does["worker"] = works
    during(own, "send_version", lambda: own.seat.fail(BEFORE, op="matter_listing"))
    with pytest.raises(Killed):
        own.go()
    own.seat.matters[MATTER]["files"][theirs].update(data=edited, version=3)
    assert own.go() == "filed" and own.replies() == [FIRST] and own.sent() == ["send_version"]
    assert own.seat.matters[MATTER]["files"][theirs]["data"] == edited


@pytest.mark.parametrize("form", ["new_document", "revision"])
def test_a_colleague_who_works_on_it_during_the_one_more_listing_costs_no_reply(own: Stand, form: str) -> None:
    """No paper came, so no look was had, and nothing was stopped. FALSIFIER: name the bytes the client has now only on a
    finish that was begun before."""
    op, edited = "send_file", word("Ours and a colleague's.")
    made(own)
    if form == "revision":
        op, theirs = "send_version", own.seat.add_file("Draft.docx", word("Theirs."))

        def works() -> None:
            lists(own)
            own.fetch(theirs)
            own.back("revision", FIRST, {"path": own.work(words="Theirs and ours."), "file_id": theirs})

        own.does["worker"] = works
    call, edits = own.seat.call, list[str]()

    def taken(asked: str, **args: Any) -> dict[str, Any]:
        got = call(asked, **args)
        if args.get("within"):  # the look's own listing, and no other
            (ours,) = own.seat.matters[MATTER]["files"].values()
            ours.update(data=edited, version=ours["version"] + 1)
            edits.append(ours["id"])
        return got

    own.seat.call = taken  # type: ignore[method-assign]
    assert own.go() == "filed" and own.steps() == STEPS and len(edits) == 1
    assert own.replies() == [FIRST] and own.sent() == [op]
    assert [f["data"] for f in own.seat.matters[MATTER]["files"].values()] == [edited]


def test_the_checkers_list_is_never_the_one_the_work_was_made_from_when_the_worker_goes_again(own: Stand) -> None:
    """The client writes again, and the second time the Worker lists nothing. FALSIFIER: take the list on the disk after
    each of the Worker's steps."""
    made(own)

    def checks() -> None:
        own.seat.add_file("Answer.pdf", b"answer")
        lists(own)
        own.mail("One more thing.")

    own.does["checker"] = checks
    own.does["worker again"] = lambda: own.back("new_document", FIRST, {"path": own.work(), "folder_name": "Work"})
    says(own, FIXED)
    assert own.go() == "filed" and own.steps() == [*STEPS, "lead again", "worker again", "checker again", "last look"]
    assert came(own) == ["Answer"] and own.replies() == [FIXED]


def test_a_folder_given_another_name_is_no_news(own: Stand) -> None:
    """FALSIFIER: compare the listing's whole rows, and every paper in the folder is new."""
    own.seat.add_file("Old.pdf", b"old")
    made(own)
    during(own, "send_file", lambda: own.seat.matters[MATTER]["folders"][FOLDER].update(name="Work, closed"))
    assert own.go() == "filed" and own.steps() == STEPS and own.replies() == [FIRST]


def test_a_paper_the_checker_listed_is_still_news_to_the_worker(own: Stand) -> None:
    """FALSIFIER: go by the last list on the disk, which the Checker's own `list` has moved."""
    made(own)
    own.does["checker"] = lambda: (own.seat.add_file("Answer.pdf", b"answer"), lists(own), None)[2]
    says(own, FIXED)
    assert own.go() == "filed" and came(own) == ["Answer"] and own.replies() == [FIXED]


def test_the_one_more_listing_is_asked_once_and_told_how_long_it_may_take(own: Stand) -> None:
    made(own)
    assert own.go() == "filed"
    within = [c.args.get("within") for c in own.seat.calls if c.op == "matter_listing"]
    assert within[-1] == reply.LIST_S and not any(within[:-1])


def test_a_reply_sent_by_somebody_else_during_the_look_is_the_only_one(own: Stand) -> None:
    """FALSIFIER: go by the look at the thread before the save alone, and the client is answered twice."""
    answered(own)

    def look() -> str:
        own.seat.sent.append(own.seat.message("s-1", "I have told him.", LATER, ours=True))  # type: ignore[union-attr]
        (own.rec.work / reply.CORRECTED).write_text(FIXED)
        return "REPLY: CORRECTED"

    own.does["last look"] = look
    assert own.smds() == "answered_during_the_last_look" and own.steps() == LOOK and own.sent() == ["send_file"]


def test_stopped_at_any_call_with_a_paper_come_in_one_reply_goes_and_it_is_the_true_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    n = iter(range(10_000))

    def make() -> Stand:
        stand = Stand(tmp_path / str(next(n)), monkeypatch)
        made(stand)
        adds(stand, "Answer.pdf", b"answer")
        says(stand, FIXED)
        return stand

    def check(stand: Stand) -> None:
        done = (stand.row_home / "delivered.json").exists()
        not_seen = stand.rec.state.get("last_look")  # its one listing was what failed: it goes as written
        assert stand.replies() == [FIRST if not_seen else FIXED] * done and stand.steps().count("last look") <= 1
        assert done or stand.rec.state["stopped"] in (save.NOT_SHOWN, "seat_error_folder_not_seen"), stand.rec.state

    assert killed_everywhere(make, lambda stand: stand.go(), lambda stand: stand.seat, check) > 20


def test_the_step_is_one_the_hourly_check_can_read() -> None:
    from bin.lib import work_health_workspace_eight as hourly

    line = f"EIGHT {ROW} {reply.LAST_LOOK.replace(' ', '-')} 12 open -"
    got = hourly.parse(f"{line}\nEIGHTLISTED\n")
    assert got and got["requests"][0]["step"] == "last-look" and not got["refused"]


# -- a paper that was there before the work, and was listed late as it had been ---------------------------------------


EMAIL = "Request - email.eml"


#: From a paper's making to its last change, in the measured double save.
SAVED = 0.8


def late(
    own: Stand, name: str = EMAIL, fetch: bool = False, made_at: Any = -3600.0, after: Any = SAVED, **more: Any
) -> str:
    """A paper made ``made_at`` seconds from the opening and last changed ``after`` seconds from that (or each as given),
    which the Worker's list still shows as it was a moment before; by the end the list shows it as it is. ``fetch``: the
    Worker fetches it, ``read`` the bytes it is given; ``shown``: what more its late row holds."""
    fid = own.seat.add_file(name, word("As it is.") if name.endswith(".docx") else b"the paper, whole")
    file, read, shown = own.seat.matters[MATTER]["files"][fid], more.pop("read", None), more.pop("shown", {})
    made(own, **more)
    own.rec.save()  # opened now, and not again as the Coordinator starts
    works, start = own.does["worker"], made_at if isinstance(made_at, float) else -3600.0
    before = since_opened(own, start)
    file["created"] = before if isinstance(made_at, float) else made_at
    file["modified"] = since_opened(own, start + after) if isinstance(after, float) else after

    def lists_late() -> None:
        own.seat.listed_late[fid] = {"size": 9, "modified": before, **shown}
        works()
        own.seat.listed_late.clear()
        if fetch:
            whole = file["data"]
            file["data"] = whole if read is None else read
            assert asks_now(own, fid)
            file["data"] = whole

    own.does["worker"] = lists_late
    says(own, FIXED)
    return fid


def asks_now(own: Stand, *ids: str) -> bool:
    """The agents' own `fetch`, from its first line."""
    return tool.run("fetch", own.seat, own.row_home, list(ids), lambda _line: None)


def asks(own: Stand, *ids: str, does: Callable[[], object] | None = None) -> None:
    """After what the Worker does already, it fetches these, or ``does``."""
    works = own.does["worker"]
    own.does["worker"] = lambda: (works(), does() if does else asks_now(own, *ids), None)[-1]


def straight(own: Stand) -> None:
    """The whole request: saved once, replied to once, and no last look taken or noted."""
    assert own.go() == "filed" and own.steps() == STEPS and own.replies() == [FIRST] and own.sent() == ["send_file"]
    assert not (own.row_home / reply.SINCE).exists() and not own.rec.state["last_look"] and not own.seat.repeated()


def looked(own: Stand, *names: str) -> None:
    assert own.go() == "filed" and own.steps() == LOOK and own.replies() == [FIXED] and own.sent() == ["send_file"]
    assert sorted(came(own)) == sorted(Path(n).stem for n in names) and not own.seat.repeated()


def runs(own: Stand) -> None:
    """A ready-made run was made on the request."""
    run = {"name": "recipe", "words": [], "at": 1.0}
    own.does["checker"] = lambda: files.whole(own.row_home / ready_made.FOLDER / "recipe-1.run", json.dumps(run))


@pytest.mark.parametrize("ran", [False, True])
@pytest.mark.parametrize("fetch", [False, True])
@pytest.mark.parametrize("name", [EMAIL, "Notes of a call.docx", "Bill.pdf"])
def test_a_paper_from_before_the_work_listed_late_is_no_news(own: Stand, name: str, fetch: bool, ran: bool) -> None:
    """Two real ones were saved emails, fetched as they are now, one of them on a request with a ready-made run; a
    third nobody had asked for, after such a run too. FALSIFIER: go by the list's rows alone."""
    late(own, name, fetch)
    if ran:
        runs(own)
    straight(own)


def test_a_paper_listed_late_whose_old_bytes_were_read_is_news(own: Stand) -> None:
    """FALSIFIER: go by its row, its times and there being a copy."""
    late(own, fetch=True, read=b"the paper")
    looked(own, EMAIL)


@pytest.mark.parametrize("made_at", [0.0, 0.5, 600.0])
def test_a_paper_made_once_the_request_was_open_is_news(own: Stand, made_at: float) -> None:
    late(own, made_at=made_at)
    looked(own, EMAIL)


HOUR, MONTHS = 3600.0, 200 * 86400.0


@pytest.mark.parametrize("after", [HOUR, 5.5, 2 * HOUR, -0.5, -7 * HOUR, -8 * HOUR - 0.4, -MONTHS])
def test_a_paper_past_its_first_save_is_news_whatever_its_stamp(own: Stand, after: float) -> None:
    """A second version an hour on; one stamped in local time, hours before the paper was made; one with the sent file's
    own old date. All but one are "before the request". FALSIFIER: hold the last change to the opening."""
    late(own, after=after)
    looked(own, EMAIL)


@pytest.mark.parametrize("made_at", [-HOUR, -9 * HOUR, -MONTHS])
def test_a_paper_changed_during_the_work_and_stamped_early_is_news(own: Stand, made_at: float) -> None:
    """Changed a minute after the opening, by a clock eight hours slow: before the request by its stamp."""
    late(own, made_at=made_at, after=-made_at + 60 - 8 * HOUR)
    looked(own, EMAIL)


@pytest.mark.parametrize("after", [0.0, 0.9, 5.0])
def test_a_first_save_a_few_seconds_long_is_no_news(own: Stand, after: float) -> None:
    late(own, after=after, shown={"modified": None})
    straight(own)


def test_a_paper_of_another_size_whose_stamp_did_not_move_is_news(own: Stand) -> None:
    """Not the double save, which moves it: a change the client's system did not stamp."""
    late(own, after=0.0)
    looked(own, EMAIL)


@pytest.mark.parametrize("stamp", [None, "", "yesterday", "2026-01-05", "2026-01-05T09:00:01", 1767603601])
@pytest.mark.parametrize("of", ["made_at", "after", "both"])
def test_a_paper_with_no_time_to_go_by_is_news(own: Stand, stamp: Any, of: str) -> None:
    """A time that names no zone among them: it could be hours out."""
    late(own, **({"made_at": stamp, "after": stamp} if of == "both" else {of: stamp}))
    looked(own, EMAIL)


@pytest.mark.parametrize(
    "shown", [{"name": "Scan0001"}, {"ext": ".tif"}, {"folder": "Inbox"}, {"folderId": "f-9"}, {"of_later": "a"}]
)
def test_a_paper_the_list_showed_otherwise_is_news(own: Stand, shown: dict[str, Any]) -> None:
    """Renamed and saved just before the opening, and listed under its old name: the reply says that it is not there. So
    for its folder, and for a field that no row has yet. FALSIFIER: hold only its times and bytes to be the same."""
    late(own, "Bill of Dr. Quill.pdf", made_at=-5.0, shown=shown)
    looked(own, "Bill of Dr. Quill.pdf")


def refused(own: Stand, fid: str, patch: pytest.MonkeyPatch) -> None:
    patch.setattr(own.seat, "_op_pull_files", lambda **_a: {"ok": True, "sha256": {}, "created": {}, "failed": {fid: "not_held"}})  # fmt: skip


def no_answer(own: Stand, _fid: str, patch: pytest.MonkeyPatch) -> None:
    patch.setattr(own.seat, "_op_pull_files", lambda **_a: {"ok": False, "error": "seat_unreachable"})


def out_of_reach(own: Stand, _fid: str, patch: pytest.MonkeyPatch) -> None:
    patch.setattr(own.seat, "call", lambda _op, **_a: {"ok": False, "error": "seat_unreachable"})


def cut_short(own: Stand, _fid: str, patch: pytest.MonkeyPatch) -> None:
    def killed(**_a: Any) -> dict[str, Any]:
        raise KeyboardInterrupt

    patch.setattr(own.seat, "_op_pull_files", killed)


def disk_full(_own: Stand, _fid: str, patch: pytest.MonkeyPatch) -> None:
    def full(*_a: Any) -> Path:
        raise OSError(28, "full")

    patch.setattr(files, "_pages_of", full)


@pytest.mark.parametrize("words", ["{}", "{} Bill.pdf", "f-0,{}"])
@pytest.mark.parametrize("how", [refused, no_answer, out_of_reach, cut_short, disk_full])
def test_a_paper_whose_fetch_did_not_end_well_is_news(
    own: Stand, monkeypatch: pytest.MonkeyPatch, how: Any, words: str
) -> None:
    """The reply says that it could not be read, however its id was written. FALSIFIER: write down what a fetch brought
    or did not, once it is known."""
    fid = late(own, "Bill.pdf", made_at=-5.0)

    def worse() -> None:
        asks_now(own, "")  # an unset name in the shell, before it
        with monkeypatch.context() as patch:
            how(own, fid, patch)
            with suppress(KeyboardInterrupt, OSError):
                assert not asks_now(own, words.format(fid))

    asks(own, does=worse)
    looked(own, "Bill.pdf")


@pytest.mark.parametrize("how", [refused, no_answer, out_of_reach, cut_short, disk_full])
def test_a_paper_that_came_whole_at_the_second_try_is_no_news(
    own: Stand, monkeypatch: pytest.MonkeyPatch, how: Any
) -> None:
    fid = late(own, "Bill.pdf")

    def twice() -> None:
        with monkeypatch.context() as patch:
            how(own, fid, patch)
            with suppress(KeyboardInterrupt, OSError):
                asks_now(own, fid)
        assert asks_now(own, fid)

    asks(own, does=twice)
    straight(own)


@pytest.mark.parametrize("became", [None, b"changed here"])
def test_a_copy_that_is_gone_or_is_not_as_it_came_makes_it_news(own: Stand, became: bytes | None) -> None:
    fid = late(own, fetch=True)

    def changes() -> None:
        copy = files.fetched(own.row_home, fid)
        assert copy is not None
        copy.write_bytes(became) if became else copy.unlink()

    own.does["checker"] = changes
    looked(own, EMAIL)


@pytest.mark.parametrize("bad", ["", "x" * 300, "..", "no such file"])
def test_a_bad_id_beside_a_good_one_leaves_the_good_one_laid(own: Stand, bad: str) -> None:
    fid, pull = own.seat.add_file("Good.pdf", b"good"), own.seat._op_pull_files

    def pulled(files: dict[str, str], **a: Any) -> dict[str, Any]:
        got = pull(files={i: n for i, n in files.items() if i != bad}, **a)
        return got | {"failed": {**got["failed"], bad: "not_held"}}

    own.seat._op_pull_files = pulled  # type: ignore[method-assign]
    assert not asks_now(own, bad, fid)
    laid = files.fetched(own.row_home, fid)
    assert laid is not None and laid.read_bytes() == b"good" and first_copy.asked(own.row_home, fid)


def test_a_fetch_that_cannot_be_written_down_is_not_made(own: Stand) -> None:
    fid = own.seat.add_file("Good.pdf", b"good")
    (own.row_home / first_copy.ASKED).mkdir(parents=True)
    before = len(own.seat.calls)
    with pytest.raises(OSError):
        asks_now(own, fid)
    assert len(own.seat.calls) == before and files.fetched(own.row_home, fid) is None


def test_a_line_cut_short_hides_no_later_one(own: Stand) -> None:
    files.whole(own.row_home / first_copy.ASKED, "\nfile-9\nfil")
    first_copy.ask(own.row_home, ["file-1", "file-2"])
    assert [first_copy.asked(own.row_home, f"file-{n}") for n in (9, 1, 2, 3)] == [True, True, True, False]


@pytest.mark.parametrize(("many", "fetched", "reads"), [(10, True, 10), (11, True, 0), (40, True, 0), (40, False, 0)])
def test_the_reply_waits_for_ten_reads_at_most(own: Stand, many: int, fetched: bool, reads: int) -> None:
    """With more in doubt it goes as written, as it always did. FALSIFIER: read each before they are counted."""
    ids = [own.seat.add_file(f"Paper {i}.pdf", b"paper %d" % i) for i in range(many)]
    made(own)
    own.rec.save()
    works, before = own.does["worker"], since_opened(own, -HOUR)
    for i in ids:
        own.seat.matters[MATTER]["files"][i].update(created=before, modified=since_opened(own, SAVED - HOUR))

    def worker() -> None:
        own.seat.listed_late.update({i: {"size": 1, "modified": before} for i in ids})
        works()
        own.seat.listed_late.clear()
        assert not fetched or asks_now(own, *ids)

    own.does["worker"] = worker
    assert own.go() == "filed" and own.steps() == STEPS and own.replies() == [FIRST] and own.sent() == ["send_file"]
    assert own.rec.state["last_look"] == ("not_taken:too_many_papers" if fetched and not reads else "")
    assert len([c for c in own.seat.calls if c.op == "read_sha" and c.args["file_id"] in ids]) == reads


def test_a_listing_with_no_made_time_at_all_is_news(own: Stand) -> None:
    late(own)
    lists = own.seat._op_matter_listing

    def without(**a: Any) -> dict[str, Any]:
        got = lists(**a)
        return got | {"files": [{k: v for k, v in f.items() if k != "created"} for f in got["files"]]}

    own.seat._op_matter_listing = without  # type: ignore[method-assign]
    looked(own, EMAIL)


@pytest.mark.parametrize("opened", [None, "2026-01-05", float("inf")])
def test_with_no_opening_to_go_by_a_changed_paper_is_news(own: Stand, opened: Any) -> None:
    late(own, made_at="2026-01-05T09:00:00.305Z", after="2026-01-05T09:00:01.107Z")
    own.rec.save(opened=opened)
    looked(own, EMAIL)


@pytest.mark.parametrize("made_at", [-HOUR, -2.0])
def test_a_paper_the_workers_list_did_not_have_is_news_however_old_it_looks(own: Stand, made_at: float) -> None:
    """One indexed late, and one that came during the work, by a clock behind ours: the reply may say that it is not
    there. FALSIFIER: go by its times alone."""
    made(own)

    def comes() -> None:
        file = own.seat.matters[MATTER]["files"][own.seat.add_file("Old.pdf", b"old")]
        file.update(created=since_opened(own, made_at), modified=since_opened(own, made_at + SAVED))

    during(own, "send_file", comes)
    says(own, FIXED)
    looked(own, "Old.pdf")


def test_of_a_late_one_and_a_new_one_only_the_new_one_is_given_to_be_read(own: Stand) -> None:
    late(own)
    during(own, "send_file", lambda: own.seat.add_file("Answer.pdf", b"answer"))
    looked(own, "Answer.pdf")


@pytest.mark.parametrize("record", ["f" * 64, first_copy.AGAIN, "half a"])
def test_a_copy_that_is_not_the_first_on_record_makes_it_news(own: Stand, record: str) -> None:
    fid = late(own, fetch=True)
    own.does["checker"] = lambda: files.whole(first_copy.path(own.row_home, fid), record)
    looked(own, EMAIL)


def test_a_copy_from_before_there_was_a_record_of_asking_is_held_to_what_is_there_now(own: Stand) -> None:
    late(own, fetch=True, read=b"the paper")
    own.does["checker"] = lambda: (own.row_home / first_copy.ASKED).unlink()
    looked(own, EMAIL)


@pytest.mark.parametrize("code", ["not_readable", "seat_unreachable"])
def test_a_copy_that_cannot_be_held_to_what_is_there_now_makes_it_news(own: Stand, code: str) -> None:
    fid, seen = late(own, fetch=True), own.seat._op_read_sha
    refused = {"ok": False, "error": code}
    own.seat._op_read_sha = lambda **a: refused if a["file_id"] == fid else seen(**a)  # type: ignore[method-assign]
    looked(own, EMAIL)


def test_a_record_that_cannot_be_read_makes_a_late_paper_news(own: Stand) -> None:
    late(own)
    own.does["checker"] = lambda: files.whole(own.row_home / first_copy.ASKED, b"\xff\xfe")
    looked(own, EMAIL)
