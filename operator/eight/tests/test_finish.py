"""A request's finish, end to end: saved once, replied to once, or SMD's. Every value is invented."""

from __future__ import annotations

import ast
import itertools
import json
import subprocess
import os
import sys
from pathlib import Path
from typing import Any

import pytest

from eight import coordinator, finish, save
from eight.plumbing import STAGED
from eight.tests.plumbing.fake_seat import AFTER, BEFORE, FOLDER, MATTER, ROW, SIGNER
from eight.tests.plumbing.fake_seat import Killed, killed_everywhere, sha
from eight.tests.stand import LATER, Stand
from eight.tests.stand import stand as own
from eight.tests.test_strip import word
from workrunner_adapters import result_preferences
from workrunner_adapters.tests import test_result_bar as bar

__all__ = ["own"]  # the fixture
LOST = "connection_reset_error"


# -- the seven examples ------------------------------------------------------------------------------------------------


def test_a_new_document_is_one_file_in_the_named_folder_and_one_reply(own: Stand) -> None:
    own.makes()
    assert own.go() == "filed" and own.go() == "filed"
    (f,) = own.seat.files()
    assert (f["name"], f["folder"]) == ("Work.docx", FOLDER) and own.steps() == ["lead", "worker", "checker"]
    assert own.replies() == ["It is there."] and own.sent() == ["send_file"]
    (named,) = own.seat.deliveries[ROW]["files"]
    assert (named["file_id"], named["sha256"], named["name"]) == (f["id"], f["sha256"], "Work.docx")
    marked = json.loads((own.row_home / "delivered.json").read_text())
    assert marked["owed_id"] == ROW and (own.row_home / ".DELIVERED").is_file()
    assert not (own.row_home / "inputs").exists() and own.row_home.name not in own.place.open_rows()


def test_a_revision_is_a_new_version_of_that_file_and_one_reply(own: Stand) -> None:
    fid = own.seat.add_file("Theirs v2.docx", word("Theirs."))
    own.revises(fid=fid)
    assert own.go() == "filed"
    (f,) = own.seat.files()
    assert f["id"] == fid and f["name"] == "Theirs v2.docx" and own.sent() == ["send_version"]
    assert own.seat.deliveries[ROW]["files"][0]["revises"] == fid and own.replies() == ["It is changed."]


def test_a_file_the_client_edited_is_fetched_again_once_and_the_second_try_saves(own: Stand) -> None:
    fid = own.seat.add_file("Theirs v2.docx", word("Theirs."))
    own.revises(fid=fid)
    newer = word("Theirs, edited.")
    own.does["checker"] = lambda: own.seat.matters[MATTER]["files"][fid].update(data=newer, version=2)

    def again() -> None:
        assert own.seat.files()[0]["sha256"] == sha(newer) and own.fetch(fid).read_bytes() == newer
        own.back("revision", "It is changed.", {"path": own.work(words="Edited, and ours."), "file_id": fid})

    own.does["fix refused"] = again
    assert own.go() == "filed" and own.sent() == ["send_version"] and own.replies() == ["It is changed."]
    assert own.steps()[-2:] == ["fix refused", "confirm refused"]
    assert save.FETCH_AGAIN in next(m for s, m in own.ran if s == "fix refused")


def test_a_file_edited_a_second_time_is_smds(own: Stand) -> None:
    fid = own.seat.add_file("Theirs v2.docx", word("Theirs."))
    own.revises(fid=fid)
    own.revises("fix refused", fid)
    edits = itertools.count(2)

    def edit() -> None:
        n = next(edits)
        own.seat.matters[MATTER]["files"][fid].update(data=word(f"Theirs {n}."), version=n)

    own.does["checker"] = own.does["confirm refused"] = edit
    assert own.smds() == "client_changed_the_file" and not own.sent()


def test_a_program_that_stops_after_a_send_finds_the_file_and_sends_nothing_again(own: Stand) -> None:
    own.makes()
    own.seat.fail(AFTER, LOST, "send_file")
    assert own.go() == "filed" and own.sent() == ["send_file"] and len(own.seat.replies) == 1


def test_an_email_before_anything_is_saved_goes_to_the_lead_once_and_one_reply_covers_both(own: Stand) -> None:
    own.makes()
    own.does["checker"] = lambda: own.mail("And one thing more.")
    own.makes("worker again", "The work, and one thing more.", message="Both are there.")
    assert own.go() == "filed"
    assert own.steps() == ["lead", "worker", "checker", "lead again", "worker again", "checker again"]
    assert len(own.seat.files()) == 1 and own.replies() == ["Both are there."]


@pytest.mark.parametrize("op", ["send_file", "handover_deliver"])
def test_an_email_after_the_save_began_is_the_next_requests(own: Stand, op: str) -> None:
    own.makes()
    call = own.seat.call

    def writes(asked: str, **args: Any) -> dict[str, Any]:
        got = call(asked, **args)
        if asked == op and len(own.seat.mail["conv-1"]) == 1:
            own.mail("Another thing.")
            raise Killed  # and the program is started again
        return got

    own.seat.call = writes  # type: ignore[method-assign]
    with pytest.raises(Killed):
        own.go()
    assert own.go() == "filed" and "lead again" not in own.steps()
    assert own.sent() == ["send_file"] and own.replies() == ["It is there."]


def test_what_the_accept_gives_to_smd_is_never_saved(own: Stand) -> None:
    own.makes()
    asked = own.judged(3, "WRONG: not saved, not_measured: no measured run.")
    assert own.smds() == "not_accepted_by_recipe" and not own.seat.files()
    assert "The save refused:\nWRONG: not saved, not_measured" in own.told() and "fix refused" not in own.steps()
    (given,) = [json.loads(line) for line in asked.read_text().splitlines()]
    assert given["row"]["id"] == ROW and given["result"]["form"] == "new_document"
    assert [(Path(f["path"]).read_bytes()[:2], f["name"], f["base"]) for f in given["files"]] == [
        (b"PK", "Work.docx", "")
    ]


def test_what_the_accept_sends_back_is_fixed_once_and_then_smds(own: Stand) -> None:
    own.makes()
    asked = own.judged(1, "WRONG: keep every line.")
    assert own.smds() == "not_accepted_by_recipe" and len(asked.read_text().splitlines()) == 2
    assert "WRONG: keep every line." in next(m for s, m in own.ran if s == "fix refused") and not own.sent()


def test_what_the_accept_adds_is_in_the_record_of_a_reply_with_no_file_too(own: Stand) -> None:
    own.does["worker"] = lambda: own.back("answer", "Four.")
    asked = own.judged(0, '{"added": {"n": 1}}')
    assert own.go() == "filed" and asked.is_file()
    assert json.loads((own.row_home / save.SENT).read_text())["added"] == {"n": 1}


@pytest.mark.parametrize(("ending", "told"), [("", ""), ("failed:step_in:help_work_failed", "not_accepted_by_recipe")])
def test_the_bars_own_program_holds_the_one_kind_it_measures(own: Stand, ending: str, told: str) -> None:
    """The real one, as the settings will name it: with its run measured the work is saved, without one nothing is."""
    made = bar.chronology(bar.MEASURED)
    covered = {"covered": {"covered": ["f-1"], "uncovered": []}, "read": [{"file_id": "f-1", "pages": [1]}]}
    bar.recipe(own.row_home, 1, ending, None if ending else made, record=covered)
    own.seat.rows[ROW]["envelope"] = {"lane": "medchron"}
    own.judged(0, "")
    run = f"import runpy, sys; sys.path[:0] = {sys.path}; runpy.run_module('workrunner_adapters.result_bar', None, '__main__')"
    own.settings["ready_made"][0]["accept"] = ["{python}", "-c", run, "{home_root}/{row}"]

    def works() -> None:
        path = Path(own.work())
        path.write_bytes(made)
        own.back("new_document", "It is there.", {"path": str(path), "folder_name": "Work"})

    own.does["worker"] = works
    if told:
        assert own.smds() == told and not own.seat.files()
    else:
        assert own.go() == "filed" and len(own.seat.files()) == 1 and own.replies() == ["It is there."]


def test_no_judgment_is_asked_again_and_never_passes(own: Stand) -> None:
    own.makes()
    asked = own.judged(9, "")
    assert own.go() == "stopped:seat_error_recipe_gave_no_judgment"
    assert len(asked.read_text().splitlines()) == coordinator.TRIES and not own.seat.files()


def test_an_email_that_asks_for_nothing_closes_with_no_file_and_no_reply(
    own: Stand, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(coordinator.agents, "run", lambda *_a: "LEAD: NOTHING ASKED")
    assert own.go() == "closed:nothing_asked"
    assert own.seat.deliveries[ROW]["form"] == "nothing_asked" and not own.seat.replies and not own.sent()


# -- stopped anywhere --------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("kind", ["both", "answer"])
def test_stopped_at_any_call_it_ends_with_one_save_and_one_reply_or_never_sends_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    homes = itertools.count()
    ended: list[bool] = []

    def make() -> Stand:
        stand = Stand(tmp_path / str(next(homes)), monkeypatch)
        if kind == "answer":
            stand.does["worker"] = lambda: stand.back("answer", "Four.")
            return stand
        fid = stand.seat.add_file("Theirs v2.docx", word("Theirs."))

        def works() -> None:
            stand.fetch(fid)
            new = {"path": stand.work(), "folder_name": "Work/New"}
            stand.back("revision", "Both.", {"path": stand.work("b.docx", "Theirs and ours."), "file_id": fid}, new)

        stand.does["worker"] = works
        return stand

    def check(stand: Stand) -> None:
        done = (stand.row_home / "delivered.json").exists()
        ended.append(done)
        assert len(stand.seat.replies) == int(done)
        if done and kind == "both":
            assert len([f for f in stand.seat.files() if f["sha256"]]) == 2
        if not done:  # a send that left nothing to find: the Supervisor's, never said to the client
            assert stand.rec.state["stopped"] in (save.NOT_SHOWN, "seat_error_folder_not_seen"), stand.rec.state

    assert killed_everywhere(make, lambda stand: stand.go(), lambda stand: stand.seat, check) > 40
    assert ended.count(True) > ended.count(False)


def test_a_version_slow_to_show_is_waited_for_and_the_reply_goes_after_it(own: Stand) -> None:
    fid = own.seat.add_file("Theirs v2.docx", word("Theirs."))
    own.revises(fid=fid)
    own.seat.late_versions = 4
    assert own.go() == "filed" and own.sent() == ["send_version"]
    ops = [c.op for c in own.seat.calls]
    assert ops[ops.index("send_version") : ops.index("handover_deliver")].count("read_sha") == 5


def test_a_reply_that_did_not_go_is_asked_for_again_with_the_same_words(own: Stand) -> None:
    own.makes()
    own.seat.reply_outcomes = ["failed", "unknown"]
    assert own.go() == "filed" and own.replies() == ["It is there."] and own.sent() == ["send_file"]


def test_a_file_slower_to_show_than_one_try_waits_is_delivered_by_a_later_one(own: Stand) -> None:
    own.makes()
    own.seat.late_files = 20
    assert own.go() == "filed" and own.sent() == ["send_file"] and own.replies() == ["It is there."]


def test_a_request_taken_by_a_person_after_the_save_gets_no_reply_from_us(own: Stand) -> None:
    own.makes()
    own.seat.fail(BEFORE, None, "handover_deliver")
    with pytest.raises(Killed):
        own.go()
    assert (own.row_home / save.SENT).is_file()
    held = own.home / "work" / "by-hand" / "seat" / ROW
    held.mkdir(parents=True)
    assert own.go() == "stopped:finish_held_by_person" and not own.seat.deliveries and not own.replies()
    held.rmdir()
    assert own.go() == "filed" and own.replies() == ["It is there."] and own.sent() == ["send_file"]


def test_nothing_is_saved_while_the_operators_own_turn_on_the_email_runs(own: Stand) -> None:
    own.makes()
    own.does["checker"] = lambda: own.seat.rows[ROW].update(seat_turn_open=True)
    assert own.go() == "stopped:seat_turn_open" and not own.seat.files()
    own.seat.rows[ROW]["seat_turn_open"] = False
    assert own.go() == "filed" and len(own.seat.files()) == 1


def test_a_reply_the_seat_refuses_is_smds(own: Stand) -> None:
    own.does["worker"] = lambda: own.back("answer", "Four.")
    own.seat.reply_outcomes = ["refused"]
    assert own.smds() == "the_reply_was_refused"


# -- what is smd's, or the worker's to fix -----------------------------------------------------------------------------


def fixes(own: Stand, handed: dict[str, Any]) -> str:
    """What the Worker was told of this hand-back, before it made a good one that was saved."""
    own.does["worker"] = lambda: (own.rec.work / "result.json").write_text(json.dumps(handed))
    own.makes("fix refused")
    assert own.go() == "filed" and len(own.seat.files()) == 1 and own.replies() == ["It is there."]
    return next(m for s, m in own.ran if s == "fix refused")


def test_a_hand_back_that_cannot_be_saved_goes_back_with_every_reason(own: Stand, tmp_path: Path) -> None:
    (tmp_path / "other.docx").write_bytes(word("Another request's."))
    marked = {"path": own.work("n.docx", "Her number is 219-09-9999."), "folder_name": "Work"}
    files = [marked, {"path": str(tmp_path / "other.docx"), "folder_name": "Work"}, {"path": own.work("m.docx")},
             {"path": own.work("v.docx"), "file_id": "f-9"}]  # fmt: skip
    told = fixes(own, {"form": "new_document", "message": "It is 219-09-9999.", "files": files})
    for said in ("the reply holds a full Social", "n.docx holds a full Social", "no document at", "m.docx names no folder",
                 "v.docx is a new version of f-9: `fetch`"):  # fmt: skip
        assert said in told, said


def test_a_folder_two_places_share_goes_back_to_be_named_whole(own: Stand) -> None:
    own.seat.matters[MATTER]["folders"] |= {
        "a": {"name": "Drafts", "parent": FOLDER}, "b": {"name": "Else", "parent": ""},
        "c": {"name": "Drafts", "parent": "b"},
    }  # fmt: skip
    told = fixes(
        own, {"form": "new_document", "message": "m", "files": [{"path": own.work(), "folder_name": "Drafts"}]}
    )
    assert "Else/Drafts, Work/Drafts" in told and own.sent() == ["send_file"]


def test_hidden_data_is_out_of_what_is_saved(own: Stand) -> None:
    core = "<cp:coreProperties><dc:creator>Claude</dc:creator></cp:coreProperties>"

    def works() -> None:
        path = Path(own.work())
        path.write_bytes(word("The work.", docProps__core=core))
        own.back("new_document", "It is there.", {"path": str(path), "folder_name": "Work"})

    own.does["worker"] = works
    assert own.go() == "filed"
    (f,) = own.seat.files()
    kept = next((own.row_home / STAGED / "filed").iterdir()).read_bytes()
    assert b"Claude" not in kept and f["sha256"] == sha(kept)


def test_a_word_file_whose_ending_is_only_in_one_of_its_names_is_still_checked(own: Stand) -> None:
    """Handed back without one and saved under one; or made with one, over a client's file that has none."""
    fid = own.seat.add_file("Theirs", word("Theirs."))
    number = "Her number is 219-09-9999."

    def works() -> None:
        own.fetch(fid)
        new = {"path": own.work("work", number), "name": "Work.docx", "folder_name": "Work"}
        own.back("revision", "Both.", {"path": own.work("b.docx", number), "file_id": fid}, new)

    own.does["worker"] = works
    own.makes("fix refused")
    assert own.go() == "filed"
    told = next(m for s, m in own.ran if s == "fix refused")
    assert "Work.docx holds a full Social" in told
    assert f"{fid} holds a full Social" in told  # never listed: named by its id


@pytest.mark.parametrize("tasks", [False, True])
@pytest.mark.parametrize("while_", ["checker", "handover_stage"])
def test_only_the_rows_matter_is_written_to_and_one_set_meanwhile_is_taken_as_it_is(
    own: Stand, while_: str, tasks: bool
) -> None:
    own.makes()
    own.seat.add_matter("matter-2", "1002", "Invented Two")
    own.seat.matters["matter-2"]["folders"]["w"] = {"name": "Work", "parent": ""}
    if tasks:
        own.seat.rows[ROW]["envelope"] = {}
        own.seat.ask(ROW, "01MEMO", MATTER)
    call = own.seat.call

    def sets() -> None:
        own.seat.rows[ROW]["matter_id"] = "matter-2"
        for t in own.seat.rows[ROW]["envelope"].get("tasks") or []:
            t["matter_id"] = "matter-2"

    def staged(op: str, **args: Any) -> dict[str, Any]:
        if op == while_:
            sets()
        return call(op, **args)

    own.seat.call = staged  # type: ignore[method-assign]
    own.does |= {"checker": sets} if while_ == "checker" else {}
    assert own.go() == "filed" and not own.seat.files()
    assert {c.args["matter_id"] for c in own.seat.calls if c.op == "send_file"} == {"matter-2"}


def test_a_long_wait_for_a_run_reads_the_request_every_ten_minutes(own: Stand, monkeypatch: pytest.MonkeyPatch) -> None:
    """The seat ends a request nobody has read for hours. FALSIFIER: wait without asking."""
    own.makes()
    waits, reads, asked = [0], list[int](), finish.Route.ours

    def busy(_self: finish.Route) -> bool:
        waits[0] += 1
        return waits[0] <= 35

    def ours(self: finish.Route) -> str:
        reads.append(waits[0])
        return asked(self)

    monkeypatch.setattr(finish.Route, "busy", busy)
    monkeypatch.setattr(finish.Route, "ours", ours)
    assert own.go() == "filed"
    assert [n for n in reads if n < 36] == [10, 20, 30]


# -- our own replies, and what the emails taught -----------------------------------------------------------------------


def test_a_reply_of_ours_the_lead_has_not_read_goes_to_it_and_one_it_has_read_is_no_bar(own: Stand) -> None:
    own.makes()
    assert own.seat.sent is not None
    ours = own.seat.message("by-hand", "A word by hand.", LATER, ours=True)
    own.does["checker"] = lambda: own.seat.sent.append(ours) if ours not in own.seat.sent else None  # type: ignore[union-attr]
    own.makes("worker again")
    assert own.go() == "filed" and "lead again" in own.steps() and own.replies() == ["It is there."]


def test_a_reply_of_ours_from_before_the_last_email_the_lead_read_goes_to_it_when_it_was_never_shown(
    own: Stand,
) -> None:
    """Sent Items could not be read as the Lead began, and an email came after that reply: nothing later shows it."""
    own.makes()
    own.mail("One thing more.", "2026-01-05T12:30:00.000Z")
    ours, own.seat.sent = own.seat.message("by-hand", "A word by hand.", LATER, ours=True), None
    own.does["checker"] = lambda: setattr(own.seat, "sent", [ours])
    own.makes("worker again")
    assert own.go() == "filed" and "lead again" in own.steps() and own.replies() == ["It is there."]


@pytest.mark.parametrize("error", [None, "a_refusal"])
def test_the_signers_own_lasting_words_are_kept_and_a_failure_undoes_nothing(own: Stand, error: str | None) -> None:
    """A short sentence is kept as a long one is. FALSIFIER: ask twenty characters of it."""
    quotes = ["Please always put the date first.", "No em dashes."]
    said = [*({"quote": q, "kind": "a_kind"} for q in [" ", "Always. " * 40, *quotes]), {"quote": "It names no kind."}]
    own.does["worker"] = lambda: (own.rec.work / "result.json").write_text(
        json.dumps({"form": "answer", "message": "Four.", "files": [], "preferences": said})
    )
    own.does["checker"] = lambda: "PREFERENCES RIGHT: 1, 2, 3, 4, 5\nVERDICT: RIGHT"
    if error:
        own.seat.fail(BEFORE, error, "firm_files")
    assert own.go() == "filed" and own.replies() == ["Four."]
    lost = json.loads((own.row_home / "preferences-dropped.json").read_text())
    assert [p["answer"] for p in lost if p["code"] != "kept"] == ([1, 2, 3, 4, 5] if error else [1, 2, 5])
    kept = [{"quote": q, "kind": "a_kind", "signer": SIGNER, "about": "wording"} for q in quotes]
    assert own.seat.preferences == ([] if error else kept)


RULE, WHICH = "Open each one with a short summary of the boat.", "salvage claims and their amendments"


def prefers(own: Stand, *more: dict[str, Any], step: str = "worker") -> None:
    """A new document, and the rules listed with it, every one named right by the Checker."""
    listed = [{"quote": RULE, "kind": WHICH}, *more]
    new = {"folder_name": "Work"}
    own.does[step] = lambda: own.back("new_document", "It is there.", {"path": own.work(), **new}, preferences=listed)
    own.does["checker" if step == "worker" else "confirm refused"] = lambda: (
        f"PREFERENCES RIGHT: {', '.join(str(n + 1) for n in range(len(listed)))}\nVERDICT: RIGHT"
    )


def lost(own: Stand) -> list[dict[str, Any]]:
    """The ones SMD is told of."""
    at = own.row_home / "preferences-dropped.json"
    return [p for p in json.loads(at.read_text()) if p["code"] != "kept"] if at.exists() else []


def test_a_rule_is_given_to_the_seat_in_the_words_for_which_once_the_reply_has_gone(own: Stand) -> None:
    """FALSIFIER: asked before the save, a seat that did not answer held the work and the reply back."""
    prefers(own)
    assert own.go() == "filed" and [p["kind"] for p in own.seat.preferences] == [WHICH] and not lost(own)
    ops = [c.op for c in own.seat.calls]
    assert ops.index("send_file") < ops.index("handover_deliver") < ops.index("handover_prefer")


def test_a_rule_the_seat_would_not_keep_is_told_to_smd_and_changes_nothing_else(own: Stand) -> None:
    """A seat of a release that takes only its own kinds. FALSIFIER: no record of the sentence was left."""
    prefers(own, {"quote": "No Latin.", "kind": "memo"})
    own.seat.old_kinds = ("memo",)
    assert own.go() == "filed" and own.replies() == ["It is there."] and own.sent() == ["send_file"]
    assert [p["quote"] for p in own.seat.preferences] == ["No Latin."]
    (only,) = lost(own)
    assert (only["answer"], only["code"]) == (1, "not_kept") and RULE not in json.dumps(only)


def test_a_rule_for_this_matter_alone_is_never_given_to_the_seat(own: Stand) -> None:
    prefers(own, {"quote": "Call it the vessel.", "kind": WHICH, "one_matter": True})
    assert own.go() == "filed" and [p["quote"] for p in own.seat.preferences] == [RULE]
    assert [p["answer"] for p in lost(own)] == [2]


def test_what_was_not_kept_before_stays_on_record_beside_what_is_kept_now(own: Stand) -> None:
    prefers(own)
    before = [
        {"answer": 1, "code": "not_kept", "quote": "a mark"},
        *({"answer": n, "code": "not_kept"} for n in (2, 3)),
    ]
    (own.row_home / "preferences-dropped.json").write_text(json.dumps(before))
    assert own.go() == "filed" and len(own.seat.preferences) == 1 and lost(own) == before


def test_a_record_that_cannot_be_read_stops_neither_the_rule_nor_the_reply(own: Stand) -> None:
    prefers(own)
    (own.row_home / "preferences-dropped.json").write_text("{cut")
    assert own.go() == "filed" and own.replies() == ["It is there."] and len(own.seat.preferences) == 1


@pytest.mark.parametrize("op", ["handover_prefer", "firm_files"])
def test_a_seat_that_never_answers_about_a_rule_delays_nothing_and_is_said_as_it_is(
    own: Stand, op: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The reply is out before the seat is asked. No answer is not "not kept": the seat may have kept it."""
    prefers(own)
    real, before = getattr(finish.ops, op), list[int]()

    def silent(seat: Any, **asked: Any) -> dict[str, Any]:
        if op == "firm_files" and not own.replies():
            return real(seat, **asked)
        before.append(len(own.replies()))
        return {"ok": False, "error": "seat_unreachable"}

    monkeypatch.setattr(finish.ops, op, silent)
    assert own.go() == "filed" and own.replies() == ["It is there."] and own.sent() == ["send_file"]
    assert before == [1] and [p["code"] for p in lost(own)] == ["seat_unanswered"]
    assert [ln.split()[3:] for ln in result_preferences.listed(own.row_home.parent)[:-1]] == [["seat_unanswered"]]


@pytest.mark.parametrize("away", ["firm_files", "handover_prefer"])
def test_a_rule_kept_stays_kept_when_the_finish_is_asked_again_with_the_seat_away(
    own: Stand, away: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FALSIFIER: stopped after the rule was kept, the next try could not read the roster and told SMD it was not."""
    prefers(own)
    assert own.go() == "filed" and len(own.seat.preferences) == 1
    monkeypatch.setattr(finish.ops, away, lambda *_a, **_k: {"ok": False, "error": "seat_unreachable"})
    route = finish.Route.__new__(finish.Route)
    route.rec, route.seat = own.rec, own.seat
    route._preferences([{"quote": RULE, "kind": WHICH}, {"quote": "No Latin.", "kind": "memo"}])
    assert [p["answer"] for p in lost(own)] == [2]


@pytest.mark.parametrize("kept_first", [True, False])
def test_one_sentence_for_two_sets_of_documents_tells_smd_of_the_one_refused(
    own: Stand, kept_first: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FALSIFIER: marked by its sentence alone, the one refused was hidden behind the one kept."""
    prefers(own, {"quote": RULE, "kind": "every pleading"})
    kept = WHICH if kept_first else "every pleading"
    monkeypatch.setattr(
        own.seat, "_op_handover_prefer", lambda **asked: {"ok": True, "accepted": asked["kind"] == kept}
    )
    assert own.go() == "filed" and [(p["answer"], p["code"]) for p in lost(own)] == [
        (2 if kept_first else 1, "not_kept")
    ]
    assert len(result_preferences.listed(own.row_home.parent)) == 2, "the one line, and the line that ends the list"


def test_a_quote_with_a_broken_character_stops_no_other(own: Stand) -> None:
    prefers(own, {"quote": "bad \ud83d", "kind": WHICH, "one_matter": True}, {"quote": "Third rule.", "kind": "memo"})
    assert own.go() == "filed" and [p["quote"] for p in own.seat.preferences] == [RULE, "Third rule."]
    assert [p["answer"] for p in lost(own)] == [2]


def test_stopped_at_any_call_a_rule_is_kept_once_and_the_reply_goes_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    homes = itertools.count()

    def make() -> Stand:
        stand = Stand(tmp_path / str(next(homes)), monkeypatch)
        prefers(stand)
        return stand

    def check(stand: Stand) -> None:
        done = (stand.row_home / "delivered.json").exists()
        assert len(stand.seat.replies) == int(done) and len(stand.seat.preferences) <= 1
        assert not stand.seat.preferences or done, "a rule is asked for only once the reply has gone"

    assert killed_everywhere(make, lambda stand: stand.go(), lambda stand: stand.seat, check) > 40


# -- on its own --------------------------------------------------------------------------------------------------------


def imports(path: Path) -> list[str]:
    """Every module and name a file imports, dotted."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names = [a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names]
    return names + [f"{n.module}.{a.name}" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) for a in n.names]


def test_nothing_here_asks_anything_of_the_code_before_it() -> None:
    """Nor of any trade's own pack. FALSIFIER: import anything of workrunner_adapters or packs, in any module, at the top
    or inside a function, or by way of what it imports."""
    root = Path(str(save.__file__)).parent
    code = [p for p in root.rglob("*.py") if root / "tests" not in p.parents]
    assert len(code) > 15
    old = ("workrunner_adapters.", "packs.")
    assert {str(p): bad for p in code if (bad := [n for n in imports(p) if f"{n}.".startswith(old)])} == {}
    tell = "import sys, eight.coordinator, eight.supervisor, eight.tool; print(*sys.modules)"
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)}
    run = subprocess.run([sys.executable, "-c", tell], capture_output=True, text=True, check=True, env=env)  # noqa: S603 - this python, on the line above
    assert [m for m in run.stdout.split() if f"{m}.".startswith(old)] == []
    ours = {n.partition(".")[0] for p in code for n in imports(p)} - set(sys.stdlib_module_names)
    assert ours == {
        "eight",
        "jobs",
        "records_contract",
        "httpx",
        "operator_connector_sdk",
        "pypdf",
    }


def test_the_codes_asked_again_and_the_ones_that_end_it() -> None:
    again = ["reply_failed", "reply_unknown", "seat_error_connection_reset_error", "seat_error_x_gave_no_judgment"]
    again += [save.NOT_SHOWN, "seat_error_folder_not_seen", "finish_held_by_person", "seat_turn_open", "mailbox_unread"]
    again += ["seat_error_version_refused", "timeout_expired", "seat_unreachable:no_answer", "record_not_placed"]
    assert [c for c in again if not finish.not_yet(c)] == []
    ends = [
        "ok",
        "delivered",
        "record_unreadable",
        "client_changed_the_file",
        "the_reply_was_refused",
    ]
    ends += ["save_refused_no_folder", "handover_row_no_such_row", finish.NEW_EMAIL, finish.ANSWERED]
    assert [c for c in ends if finish.not_yet(c)] == []
