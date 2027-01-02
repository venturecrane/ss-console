"""Papers of the matter's file on the one reply: all of them with the words, or neither. Every value is invented."""

from __future__ import annotations

import itertools
import json
from pathlib import Path
from typing import Any

import pytest

from document_deliverables.delivery import reply, save
from document_deliverables.matter_file import files
from document_deliverables.coordinator import thread
from document_deliverables.tests.plumbing.fake_seat import AFTER, BEFORE, MATTER, ROW, Killed, killed_everywhere, sha
from document_deliverables.tests.stand import Stand
from document_deliverables.tests.stand import stand as own
from tasks import handed_attach

__all__ = ["own"]  # the fixture
WORDS = "Here is what you asked for."
PAPER = b"%PDF- an invented paper"


def sends(own: Stand, *papers: Any, step: str = "worker", words: str = WORDS) -> None:
    """The Worker fetches those papers and hands back an answer that carries them: an id, or an id and its pages."""
    named = [p if isinstance(p, tuple) else (p, "") for p in papers]

    def works() -> None:
        row = thread.still_ours(own.seat, own.row_home)
        assert not isinstance(row, str) and files.list_files(own.seat, own.row_home, row, lambda _line: None)
        for fid, _pages in named:
            own.fetch(fid)
        own.back("answer", words, attach=[{"file_id": f, "pages": p} if p else {"file_id": f} for f, p in named])

    own.does[step] = works


def carried(own: Stand) -> list[tuple[str, str]]:
    (reply,) = own.seat.replies
    return [(a["file_id"], a["pages"]) for a in reply.get("attach", [])]


def asked(own: Stand, op: str) -> int:
    return [c.op for c in own.seat.calls].count(op)


def told(own: Stand) -> str:
    """What the Worker was sent back for, once."""
    assert own.steps() == ["lead", "worker", "worker back", "checker"], "before the Checker reads it"
    return own.given("worker back")


def test_one_paper_goes_with_the_one_reply_at_the_bytes_that_were_read(own: Stand) -> None:
    fid = own.seat.add_file("Letter.pdf", PAPER)
    sends(own, fid)
    assert own.go() == "filed" and own.go() == "filed"
    assert own.seat.replies == [
        {"owed_id": ROW, "form": "answer", "message": WORDS,
         "attach": [{"file_id": fid, "pages": "", "sha256": sha(PAPER), "task": ""}]}
    ]  # fmt: skip
    assert not own.sent() and asked(own, "handover_attach") == 2 and own.steps() == ["lead", "worker", "checker"]


def test_pages_are_passed_on_as_the_worker_wrote_them(own: Stand) -> None:
    fid, other = own.seat.add_file("Long.pdf", PAPER), own.seat.add_file("Short.pdf", b"%PDF- another")
    sends(own, (fid, "3-11,15"), other)
    assert own.go() == "filed" and carried(own) == [(fid, "3-11,15"), (other, "")]


def test_a_document_saved_and_a_paper_sent_are_one_reply(own: Stand) -> None:
    fid = own.seat.add_file("Letter.pdf", PAPER)

    def works() -> None:
        own.fetch(fid)
        own.back("new_document", WORDS, {"path": own.work(), "folder_name": "Work"}, attach=[{"file_id": fid}])

    own.does["worker"] = works
    assert own.go() == "filed" and carried(own) == [(fid, "")] and own.sent() == ["send_file"]
    assert len(own.seat.deliveries[ROW]["files"]) == 1


def test_a_paper_the_seat_will_not_send_goes_back_once_with_its_reason_and_the_rest_go(own: Stand) -> None:
    good, bad = own.seat.add_file("Letter.pdf", PAPER), own.seat.add_file("Big.pdf", b"%PDF- big")
    own.seat.cannot_go[bad] = "it is an invented reason"
    sends(own, good, bad)
    sends(own, good, step="worker back", words="One is attached; Big.pdf is in Work.")
    assert own.go() == "filed" and carried(own) == [(good, "")]
    assert own.replies() == ["One is attached; Big.pdf is in Work."]
    (line,) = [x for x in told(own).splitlines() if x.startswith("WRONG")]
    assert line.startswith(f"WRONG: not saved: {bad} Big.pdf cannot be attached: it is an invented reason. ")
    assert line.endswith("say so in the reply and where it sits in the file.")


def test_a_set_still_refused_after_the_one_fix_is_smds_and_nothing_is_said(own: Stand) -> None:
    fid = own.seat.add_file("Letter.pdf", PAPER)
    own.seat.cannot_go[fid] = "it is an invented reason"
    sends(own, fid)
    assert own.smds() == "not_ready_to_save" and "it is an invented reason" in own.told()
    assert not asked(own, "handover_deliver")


def test_every_paper_over_what_one_reply_carries_is_named(own: Stand) -> None:
    from records_contract import batches

    most = batches.MAX_FILES_PER_REPLY
    fids = [own.seat.add_file(f"P{n}.pdf", f"%PDF- {n}".encode()) for n in range(most + 2)]
    sends(own, *fids)
    sends(own, *fids[:most], step="worker back")
    assert own.go() == "filed" and len(carried(own)) == most
    lines = [x for x in told(own).splitlines() if x.startswith("WRONG")]
    assert [f"P{most + n}.pdf cannot be attached: one reply carries at most" in x for n, x in enumerate(lines)] == [
        True, True,
    ]  # fmt: skip


def test_too_many_and_one_of_a_type_that_never_goes_are_told_at_once(own: Stand) -> None:
    """The Worker is sent back once a request: a reason kept for later would be the request's end."""
    names = ["Costs.xlsx", "A.pdf", "B.pdf", "C.pdf", "D.pdf"]
    fids = [own.seat.add_file(n, f"%PDF- {n}".encode()) for n in names]
    sends(own, *fids)
    sends(own, *fids[1:4], step="worker back")
    assert own.go() == "filed" and [f for f, _p in carried(own)] == fids[1:4]
    lines = [x for x in told(own).splitlines() if x.startswith("WRONG")]
    assert any("Costs.xlsx cannot be attached: it is not a PDF" in x for x in lines), lines
    assert any("D.pdf cannot be attached: one reply carries at most" in x for x in lines), lines


def test_the_worker_is_told_the_limits_the_seat_holds_it_to(own: Stand) -> None:
    from records_contract import batches, limits

    own.makes()
    own.go()
    said = own.given("worker")
    assert "types can go: msg, pdf." in said
    assert f"at most {batches.MAX_FILES_PER_REPLY} papers" in said
    assert f"{batches.MAX_BYTES_PER_REPLY // 1048576} MB in all" in said
    assert f"at most {limits.MAX_EXTRACT_PAGES} pages cut" in said


def test_a_seat_that_takes_no_papers_is_never_asked_and_the_worker_is_told(own: Stand) -> None:
    fid = own.seat.add_file("Letter.pdf", PAPER)
    own.seat.supports.remove("attach")
    sends(own, fid)
    own.does["worker back"] = lambda: own.back("answer", "Letter.pdf is in Work.")
    assert own.go() == "filed" and own.replies() == ["Letter.pdf is in Work."] and carried(own) == []
    assert told(own).count("the Operator cannot attach papers to this reply") == 1
    assert not asked(own, "handover_attach")


@pytest.mark.parametrize("given", ["f-9", [None], [["f-9"]], {"file_id": "f-9"}, [{"file_id": None}], [{"pages": "1"}]])
def test_a_paper_never_fetched_or_named_as_none_is_goes_back_and_breaks_nothing(own: Stand, given: Any) -> None:
    own.does["worker"] = lambda: own.back("answer", WORDS, attach=given)
    own.does["worker back"] = lambda: own.back("answer", "It is in Work.")
    assert own.go() == "filed" and "cannot be attached: `fetch` it first" in told(own)
    assert not asked(own, "handover_attach")


def test_what_is_wrong_with_the_papers_and_with_the_rest_is_told_together(own: Stand) -> None:
    """The Worker is sent back once a request, so nothing may wait for a second time."""
    fid = own.seat.add_file("Letter.pdf", PAPER)
    own.seat.cannot_go[fid] = "it is an invented reason"
    sends(own, fid, words="Her number is 219-09-9999.")
    own.does["worker back"] = lambda: own.back("answer", "It is in Work.")
    assert own.go() == "filed"
    assert "the reply holds a full Social" in told(own) and "it is an invented reason" in told(own)


def test_a_paper_the_client_changed_is_fetched_again(own: Stand) -> None:
    fid, newer = own.seat.add_file("Letter.pdf", PAPER), b"%PDF- edited"
    sends(own, fid)
    own.does["checker"] = lambda: own.seat.matters[MATTER]["files"][fid].update(data=newer, version=2)
    sends(own, fid, step="fix refused")
    own.does["last look"] = lambda: "REPLY: AS IT IS"  # the list the work was made from had the older one
    assert own.go() == "filed" and "it changed since it was fetched" in own.given("fix refused")
    assert own.steps() == ["lead", "worker", "checker", "fix refused", "confirm refused", "last look"]
    assert own.seat.replies[0]["attach"][0]["sha256"] == sha(newer)


@pytest.mark.parametrize("op", ["handover_attach", "handover_deliver"])
@pytest.mark.parametrize("code", [handed_attach.LATER, handed_attach.NOT_SPOOLED])
def test_not_now_is_asked_again_and_the_worker_is_not_troubled(own: Stand, op: str, code: str) -> None:
    fid = own.seat.add_file("Letter.pdf", PAPER)
    sends(own, fid)
    own.seat.fail(BEFORE, code, op, times=3)
    assert own.go() == "filed" and carried(own) == [(fid, "")] and len(own.seat.replies) == 1
    assert own.steps() == ["lead", "worker", "checker"] and asked(own, op) == 4


@pytest.mark.parametrize("code", ["attach_refused", "asker_may_not_receive", "bad_attach"])
def test_refused_at_the_send_after_it_passed_is_smds_and_the_words_never_go_alone(own: Stand, code: str) -> None:
    sends(own, own.seat.add_file("Letter.pdf", PAPER))
    own.seat.fail(BEFORE, code, "handover_deliver", times=99)
    assert own.smds() == f"save_refused_{code}" and "fix refused" not in own.steps()
    assert asked(own, "handover_deliver") == 1 and not own.seat.deliveries


def test_a_refusal_with_no_reason_is_never_taken_for_a_yes(own: Stand) -> None:
    sends(own, own.seat.add_file("Letter.pdf", PAPER))
    own.seat.fail(BEFORE, "attach_refused", "handover_attach", times=99)
    assert own.smds() == "save_refused_attach_refused" and not asked(own, "handover_deliver")


def test_a_paper_changed_between_the_look_and_the_send_is_never_sent(own: Stand) -> None:
    fid = own.seat.add_file("Letter.pdf", PAPER)
    sends(own, fid)
    own.seat.fail(BEFORE, None, "handover_deliver")
    with pytest.raises(Killed):
        own.go()
    own.seat.matters[MATTER]["files"][fid].update(data=b"%PDF- edited", version=2)
    assert own.smds() == "save_refused_attach_refused" and not own.seat.deliveries


@pytest.mark.parametrize("code", [handed_attach.LATER, handed_attach.NOT_SPOOLED, "timeout_expired"])
def test_a_seat_put_back_to_older_code_is_never_given_the_kept_reply(own: Stand, code: str) -> None:
    """FALSIFIER: the older seat drops ``attach`` unsaid and answers "delivered"."""
    sends(own, own.seat.add_file("Letter.pdf", PAPER))
    own.seat.fail(BEFORE, code, "handover_deliver")
    held = own.seat.call

    def rolled_back(op: str, **args: Any) -> dict[str, Any]:
        got = held(op, **args)
        if op == "handover_deliver":
            own.seat.supports.remove("attach")
        return got

    own.patch.setattr(own.seat, "call", rolled_back)
    assert own.smds() == "the_seat_takes_no_papers" and "fix refused" not in own.steps()
    assert asked(own, "handover_deliver") == 1 and not own.seat.deliveries


def test_the_kept_reply_waits_for_a_seat_that_cannot_be_read_and_ends_when_it_was_delivered(own: Stand) -> None:
    fid = own.seat.add_file("Letter.pdf", PAPER)
    sends(own, fid)
    own.seat.fail(AFTER, "timeout_expired", "handover_deliver")  # it went, and nobody heard
    assert own.go() == "filed" and carried(own) == [(fid, "")] and asked(own, "handover_deliver") == 2
    record = json.loads((own.row_home / save.SENT).read_text())
    own.seat.fail(BEFORE, "seat_unreachable", "handover_row")
    with pytest.raises(save.Stop) as stopped:
        reply.deliver(own.row_home, own.seat, record)
    assert stopped.value.code == "seat_error_seat_unreachable" and asked(own, "handover_deliver") == 2


def test_stopped_at_any_call_the_papers_go_once_with_the_words(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    homes = itertools.count()

    def make() -> Stand:
        stand = Stand(tmp_path / str(next(homes)), monkeypatch)
        sends(stand, (stand.seat.add_file("Letter.pdf", PAPER), "2-3"))
        return stand

    def check(stand: Stand) -> None:
        assert (stand.row_home / "delivered.json").exists() and [p for _f, p in carried(stand)] == ["2-3"]

    assert killed_everywhere(make, lambda stand: stand.go(), lambda stand: stand.seat, check) > 20


@pytest.mark.parametrize("more", [{}, {"attach": []}, {"attach": None}])
def test_with_no_paper_the_record_is_as_it_was_to_the_byte(own: Stand, more: dict[str, Any]) -> None:
    own.does["worker"] = lambda: own.back("answer", "Four.", **more)
    assert own.go() == "filed" and not asked(own, "handover_attach")
    was = {"owed_id": ROW, "form": "answer", "files": [], "answer": [], "message": "Four."}
    assert (own.row_home / save.SENT).read_text() == json.dumps(was, indent=1)
    assert "attach" not in json.loads((own.row_home / save.PLAN).read_text())["accepted"]
