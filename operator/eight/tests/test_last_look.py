"""The reply is true of the matter as it goes: what came in while the work was checked and saved is read before it is sent,
once. Every value is invented."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from eight import reply, save
from eight.plumbing import LISTING, files, thread
from eight.tests.plumbing.fake_seat import AFTER, BEFORE, MATTER, ROW, Killed, killed_everywhere
from eight.tests.stand import LATER, Stand
from eight.tests.stand import stand as own
from eight.tests.test_strip import word

__all__ = ["own"]  # the fixture
STEPS = ["lead", "worker", "checker"]
LOOK = [*STEPS, "last look"]
FIRST, FIXED = "The answer has not come in.", "The answer has come in."


def lists(own: Stand) -> None:
    """The Worker's `list`, asked again where the seat did not answer."""
    for _ in range(3):
        row = thread.still_ours(own.seat, own.row_home)
        if not isinstance(row, str) and files.listing(own.seat, own.row_home, row, lambda _line: None):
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
    assert not (own.row_home / reply.SINCE).exists() and "last_look" not in own.rec.state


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
    assert "pages/worker.md" in told and f"{own.row_home}/{reply.SINCE}" in told and FIRST in told and tag in told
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
    newer = {"data": b"one and two", "version": 2}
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


@pytest.mark.parametrize(
    ("text", "end"),
    [("His number is 123-45-6789.", "REPLY: CORRECTED"), (" ", "REPLY: CORRECTED"), (FIXED, "It is put right.")],
)
def test_a_look_that_settles_nothing_is_smds_and_nothing_is_said_to_the_client(own: Stand, text: str, end: str) -> None:
    made(own)
    during(own, "send_file", lambda: own.seat.add_file("Answer.pdf", b"answer"))
    says(own, text, end)
    assert own.smds() == "last_look_not_settled" and own.steps() == LOOK and own.sent() == ["send_file"]
    assert "already saved or sent" in own.told()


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
        not_seen = (
            "last_look" in stand.rec.state
        )  # the one listing was the call that failed: it goes as written, and says so
        assert stand.replies() == [FIRST if not_seen else FIXED] * done and stand.steps().count("last look") <= 1
        assert done or stand.rec.state["stopped"] in (save.NOT_SHOWN, "seat_error_folder_not_seen"), stand.rec.state

    assert killed_everywhere(make, lambda stand: stand.go(), lambda stand: stand.seat, check) > 20


def test_the_step_is_one_the_hourly_check_can_read() -> None:
    from bin.lib import work_health_workspace_eight as hourly

    line = f"EIGHT {ROW} {reply.LAST_LOOK.replace(' ', '-')} 12 open -"
    got = hourly.parse(f"{line}\nEIGHTLISTED\n")
    assert got and got["requests"][0]["step"] == "last-look" and not got["refused"]
