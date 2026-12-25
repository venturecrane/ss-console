"""The save and reply of the eight components' own, end to end: the Coordinator over it, stand-ins for the agents, one
fake seat. The route is reached here by asking for it: no request is sent to it yet. Every value is invented."""

from __future__ import annotations

import ast
import itertools
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from eight import coordinator, finish, finish_new, reply, save
from eight.plumbing import STAGED, take
from eight.tests.plumbing.fake_seat import AFTER, BEFORE, FOLDER, MATTER, ROW, SIGNER, FakeSeat
from eight.tests.plumbing.fake_seat import Killed, killed_everywhere, sha
from eight.tests.test_standalone import REPO, SUBPROCESS_RUN, Stand
from eight.tests.test_strip import word
from workrunner_adapters.tests import test_result_bar as bar

LATER, LOST = "2026-01-05T11:30:00.000Z", "connection_reset_error"
SENDS = ("make_folder", "send_file", "send_version")
#: An ``accept``: it prints the lines and leaves with the exit it is given, its question kept in a file.
JUDGE = (
    "import sys; open(sys.argv[1], 'a').write(sys.stdin.read() + '\\n'); print(sys.argv[3]); sys.exit(int(sys.argv[2]))"
)


@pytest.fixture(autouse=True)
def route(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(coordinator, "route_of", lambda _named: finish_new.Route)
    monkeypatch.setattr(save.time, "sleep", lambda _s: None)


class Own(Stand):
    """One request on the new route, its seat the fake one itself."""

    def __init__(self, root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        super().__init__(root, monkeypatch)
        monkeypatch.setattr(finish_new.Route, "open_seat", staticmethod(lambda _rec: self.seat))
        monkeypatch.setattr(subprocess, "run", SUBPROCESS_RUN)  # an `accept` is a program of its own
        self.settings["repo"] = str(REPO)

    def work(self, name: str = "Work.docx", words: str = "The work.") -> str:
        self.rec.work.mkdir(parents=True, exist_ok=True)
        path = self.rec.work / name
        path.write_bytes(word(words))
        return str(path)

    def makes(
        self, step: str = "worker", words: str = "The work.", folder: str = "Work", message: str = "It is there."
    ) -> None:
        self.does[step] = lambda: self.back(
            "new_document", message, {"path": self.work(words=words), "folder_name": folder}
        )

    def revises(self, step: str = "worker", fid: str = "", words: str = "Theirs and ours.") -> None:
        self.does[step] = lambda: (
            self.fetch(fid), self.back("revision", "It is changed.", {"path": self.work(words=words), "file_id": fid})
        )  # fmt: skip

    def judged(self, code: int, said: str) -> Path:
        asked = self.home / "asked"
        self.settings["ready_made"] = [
            {"name": "recipe", "describe": "An invented run.", "start": ["{python}"], "share_of_limit": 0.5,
             "work_waits": True, "accept": ["{python}", "-c", JUDGE, str(asked), str(code), said]}
        ]  # fmt: skip
        return asked

    def sent(self) -> list[str]:
        return [c.op for c in self.seat.calls if c.op in SENDS]

    def replies(self) -> list[str]:
        return [r["message"] for r in self.seat.replies]

    def steps(self) -> list[str]:
        return [step for step, _message in self.ran]

    def mail(self, text: str, at: str = LATER) -> None:
        self.seat.mail["conv-1"].append(self.seat.message(f"late-{at}", text, at))


@pytest.fixture
def own(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Own:
    return Own(tmp_path, monkeypatch)


def smds(stand: Own) -> str:
    """Why the request went to SMD, told once however often it is started again, and nothing said to the client."""
    how = stand.go()
    told = len(list((stand.home / "outbox").iterdir()))
    assert how.startswith("person:") and told and not stand.seat.replies
    assert stand.go() == how and len(list((stand.home / "outbox").iterdir())) == told
    return how.removeprefix("person:")


# -- the seven examples ------------------------------------------------------------------------------------------------


def test_a_new_document_is_one_file_in_the_named_folder_and_one_reply(own: Own) -> None:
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


def test_a_revision_is_a_new_version_of_that_file_and_one_reply(own: Own) -> None:
    fid = own.seat.add_file("Theirs v2.docx", word("Theirs."))
    own.revises(fid=fid)
    assert own.go() == "filed"
    (f,) = own.seat.files()
    assert f["id"] == fid and f["name"] == "Theirs v2.docx" and own.sent() == ["send_version"]
    assert own.seat.deliveries[ROW]["files"][0]["revises"] == fid and own.replies() == ["It is changed."]


def test_a_file_the_client_edited_is_fetched_again_once_and_the_second_try_saves(own: Own) -> None:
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


def test_a_file_edited_a_second_time_is_smds(own: Own) -> None:
    fid = own.seat.add_file("Theirs v2.docx", word("Theirs."))
    own.revises(fid=fid)
    own.revises("fix refused", fid)
    edits = itertools.count(2)

    def edit() -> None:
        n = next(edits)
        own.seat.matters[MATTER]["files"][fid].update(data=word(f"Theirs {n}."), version=n)

    own.does["checker"] = own.does["confirm refused"] = edit
    assert smds(own) == "client_changed_the_file" and not own.sent()


def test_a_program_that_stops_after_a_send_finds_the_file_and_sends_nothing_again(own: Own) -> None:
    own.makes()
    own.seat.fail(AFTER, LOST, "send_file")
    assert own.go() == "filed" and own.sent() == ["send_file"] and len(own.seat.replies) == 1


def test_an_email_before_anything_is_saved_goes_to_the_lead_once_and_one_reply_covers_both(own: Own) -> None:
    own.makes()
    own.does["checker"] = lambda: own.mail("And one thing more.")
    own.makes("worker again", "The work, and one thing more.", message="Both are there.")
    assert own.go() == "filed"
    assert own.steps() == ["lead", "worker", "checker", "lead again", "worker again", "checker again"]
    assert len(own.seat.files()) == 1 and own.replies() == ["Both are there."]


@pytest.mark.parametrize("op", ["send_file", "handover_deliver"])
def test_an_email_after_the_save_began_is_the_next_requests(own: Own, op: str) -> None:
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


def test_what_the_accept_gives_to_smd_is_never_saved(own: Own) -> None:
    own.makes()
    asked = own.judged(3, "WRONG: not saved, not_measured: no measured run.")
    assert smds(own) == "not_accepted_by_recipe" and not own.seat.writes()
    (given,) = [json.loads(line) for line in asked.read_text().splitlines()]
    assert given["row"]["id"] == ROW and given["result"]["form"] == "new_document"
    assert [(Path(f["path"]).read_bytes()[:2], f["name"], f["base"]) for f in given["files"]] == [
        (b"PK", "Work.docx", "")
    ]


def test_what_the_accept_sends_back_is_fixed_once_and_then_smds(own: Own) -> None:
    own.makes()
    asked = own.judged(1, "WRONG: keep every line.")
    assert smds(own) == "not_accepted_by_recipe" and len(asked.read_text().splitlines()) == 2
    assert "WRONG: keep every line." in next(m for s, m in own.ran if s == "fix refused") and not own.sent()


def test_what_the_accept_adds_is_in_the_record_of_a_reply_with_no_file_too(own: Own) -> None:
    own.does["worker"] = lambda: own.back("answer", "Four.")
    asked = own.judged(0, '{"added": {"n": 1}}')
    assert own.go() == "filed" and asked.is_file()
    assert json.loads((own.row_home / save.SENT).read_text())["added"] == {"n": 1}


@pytest.mark.parametrize(("ending", "told"), [("", ""), ("failed:step_in:help_work_failed", "not_accepted_by_recipe")])
def test_the_bars_own_program_holds_the_one_kind_it_measures(own: Own, ending: str, told: str) -> None:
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
        assert smds(own) == told and not own.seat.writes()
    else:
        assert own.go() == "filed" and len(own.seat.files()) == 1 and own.replies() == ["It is there."]


def test_no_judgment_is_asked_again_and_never_passes(own: Own) -> None:
    own.makes()
    asked = own.judged(9, "")
    assert own.go() == "stopped:seat_error_recipe_gave_no_judgment"
    assert len(asked.read_text().splitlines()) == coordinator.TRIES and not own.seat.writes()


def test_an_email_that_asks_for_nothing_closes_with_no_file_and_no_reply(
    own: Own, monkeypatch: pytest.MonkeyPatch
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

    def make() -> Own:
        stand = Own(tmp_path / str(next(homes)), monkeypatch)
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

    def check(stand: Own) -> None:
        done = (stand.row_home / "delivered.json").exists()
        ended.append(done)
        assert len(stand.seat.replies) == int(done)
        if done and kind == "both":
            assert len([f for f in stand.seat.files() if f["sha256"]]) == 2
        if not done:  # a send that left nothing to find: the Supervisor's, never said to the client
            assert stand.rec.state["stopped"] in (save.NOT_SHOWN, "seat_error_folder_not_seen"), stand.rec.state

    assert killed_everywhere(make, lambda stand: stand.go(), lambda stand: stand.seat, check) > 40
    assert ended.count(True) > ended.count(False)


def test_a_version_slow_to_show_is_waited_for_and_the_reply_goes_after_it(own: Own) -> None:
    fid = own.seat.add_file("Theirs v2.docx", word("Theirs."))
    own.revises(fid=fid)
    own.seat.late_versions = 4
    assert own.go() == "filed" and own.sent() == ["send_version"]
    ops = [c.op for c in own.seat.calls]
    assert ops[ops.index("send_version") : ops.index("handover_deliver")].count("read_sha") == 5


def test_a_reply_that_did_not_go_is_asked_for_again_with_the_same_words(own: Own) -> None:
    own.makes()
    own.seat.reply_outcomes = ["failed", "unknown"]
    assert own.go() == "filed" and own.replies() == ["It is there."] and own.sent() == ["send_file"]


def test_a_file_slower_to_show_than_one_try_waits_is_delivered_by_a_later_one(own: Own) -> None:
    own.makes()
    own.seat.late_files = 20
    assert own.go() == "filed" and own.sent() == ["send_file"] and own.replies() == ["It is there."]


def test_a_request_taken_by_a_person_after_the_save_gets_no_reply_from_us(own: Own) -> None:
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


def test_nothing_is_saved_while_the_operators_own_turn_on_the_email_runs(own: Own) -> None:
    own.makes()
    own.does["checker"] = lambda: own.seat.rows[ROW].update(seat_turn_open=True)
    assert own.go() == "stopped:seat_turn_open" and not own.seat.writes()
    own.seat.rows[ROW]["seat_turn_open"] = False
    assert own.go() == "filed" and len(own.seat.files()) == 1


def test_a_reply_the_seat_refuses_is_smds(own: Own) -> None:
    own.does["worker"] = lambda: own.back("answer", "Four.")
    own.seat.reply_outcomes = ["refused"]
    assert smds(own) == "the_reply_was_refused"


# -- what is smd's, or the worker's to fix -----------------------------------------------------------------------------


@pytest.mark.parametrize("how", ["receipts", "no route"])
def test_a_request_the_code_before_began_is_smds_and_never_saved_over(own: Own, how: str) -> None:
    own.makes()

    def begun() -> None:
        if how == "receipts":
            (own.row_home / "finish").mkdir()
        else:
            (take._record(own.row_home) / take.ROUTE).unlink()

    own.does["checker"] = begun
    assert smds(own) == "begun_by_the_code_before" and not own.sent()


def test_a_file_over_the_connectors_limit_is_smds(own: Own, monkeypatch: pytest.MonkeyPatch) -> None:
    own.makes()
    monkeypatch.setattr(save, "MOST_BYTES", 10)
    assert smds(own) == "file_too_large" and not own.sent()


def fixes(own: Own, handed: dict[str, Any]) -> str:
    """What the Worker was told of this hand-back, before it made a good one that was saved."""
    own.does["worker"] = lambda: (own.rec.work / "result.json").write_text(json.dumps(handed))
    own.makes("fix refused")
    assert own.go() == "filed" and len(own.seat.files()) == 1 and own.replies() == ["It is there."]
    return next(m for s, m in own.ran if s == "fix refused")


def test_a_hand_back_that_cannot_be_saved_goes_back_with_every_reason(own: Own, tmp_path: Path) -> None:
    (tmp_path / "other.docx").write_bytes(word("Another request's."))
    marked = {"path": own.work("n.docx", "Her number is 219-09-9999."), "folder_name": "Work"}
    files = [marked, {"path": str(tmp_path / "other.docx"), "folder_name": "Work"}, {"path": own.work("m.docx")},
             {"path": own.work("v.docx"), "file_id": "f-9"}]  # fmt: skip
    told = fixes(own, {"form": "new_document", "message": "It is 219-09-9999.", "files": files})
    for said in ("the reply holds a full Social", "n.docx holds a full Social", "no document at", "m.docx names no folder",
                 "v.docx is a new version of f-9: `fetch`"):  # fmt: skip
        assert said in told, said


def test_a_folder_two_places_share_goes_back_to_be_named_whole(own: Own) -> None:
    own.seat.matters[MATTER]["folders"] |= {
        "a": {"name": "Drafts", "parent": FOLDER}, "b": {"name": "Else", "parent": ""},
        "c": {"name": "Drafts", "parent": "b"},
    }  # fmt: skip
    told = fixes(
        own, {"form": "new_document", "message": "m", "files": [{"path": own.work(), "folder_name": "Drafts"}]}
    )
    assert "Else/Drafts, Work/Drafts" in told and own.sent() == ["send_file"]


def test_hidden_data_is_out_of_what_is_saved(own: Own) -> None:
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


def test_a_word_file_whose_ending_is_only_in_one_of_its_names_is_still_checked(own: Own) -> None:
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


def test_only_the_rows_matter_is_written_to_and_one_set_meanwhile_is_taken_as_it_is(own: Own) -> None:
    own.makes()
    own.seat.add_matter("matter-2", "1002", "Invented Two")
    own.seat.matters["matter-2"]["folders"]["w"] = {"name": "Work", "parent": ""}
    call = own.seat.call

    def sets(op: str, **args: Any) -> dict[str, Any]:
        if op == "handover_stage":
            own.seat.rows[ROW]["matter_id"] = "matter-2"
        return call(op, **args)

    own.seat.call = sets  # type: ignore[method-assign]
    assert own.go() == "filed" and not own.seat.files()
    assert {c.args["matter_id"] for c in own.seat.calls if c.op == "send_file"} == {"matter-2"}


# -- our own replies, and what the emails taught -----------------------------------------------------------------------


def test_a_reply_of_ours_the_lead_has_not_read_goes_to_it_and_one_it_has_read_is_no_bar(own: Own) -> None:
    own.makes()
    assert own.seat.sent is not None
    ours = own.seat.message("by-hand", "A word by hand.", LATER, ours=True)
    own.does["checker"] = lambda: own.seat.sent.append(ours) if ours not in own.seat.sent else None  # type: ignore[union-attr]
    own.makes("worker again")
    assert own.go() == "filed" and "lead again" in own.steps() and own.replies() == ["It is there."]


def test_a_reply_of_ours_from_before_the_last_email_the_lead_read_goes_to_it_when_it_was_never_shown(own: Own) -> None:
    """Sent Items could not be read as the Lead began, and an email came after that reply: nothing later shows it."""
    own.makes()
    own.mail("One thing more.", "2026-01-05T12:30:00.000Z")
    ours, own.seat.sent = own.seat.message("by-hand", "A word by hand.", LATER, ours=True), None
    own.does["checker"] = lambda: setattr(own.seat, "sent", [ours])
    own.makes("worker again")
    assert own.go() == "filed" and "lead again" in own.steps() and own.replies() == ["It is there."]


@pytest.mark.parametrize("error", [None, "a_refusal"])
def test_the_signers_own_lasting_words_are_kept_and_a_failure_undoes_nothing(own: Own, error: str | None) -> None:
    quote = "Please always put the date first."
    own.does["worker"] = lambda: (own.rec.work / "result.json").write_text(json.dumps(
        {"form": "answer", "message": "Four.", "files": [], "preferences": [{"quote": quote, "kind": "a_kind"}, {"quote": "Short"}]}
    ))  # fmt: skip
    if error:
        own.seat.fail(BEFORE, error, "firm_files")
    assert own.go() == "filed" and own.replies() == ["Four."]
    kept = [{"quote": quote, "kind": "a_kind", "signer": SIGNER, "about": "wording"}]
    assert own.seat.preferences == ([] if error else kept)


# -- on its own --------------------------------------------------------------------------------------------------------


def imports(path: Path) -> list[str]:
    """Every module and name a file imports, dotted."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names = [a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names]
    return names + [f"{n.module}.{a.name}" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) for a in n.names]


def test_the_new_code_asks_nothing_of_the_code_before_it() -> None:
    """FALSIFIER: import anything of today's save or reply."""
    for module in (save, reply, finish_new, finish_new.strip):
        names = imports(Path(str(module.__file__)))
        old = ("workrunner_adapters", "packs", "eight.finish.", "eight.standalone")
        assert names and not [n for n in names if f"{n}.".startswith(old)], module.__name__


def test_no_request_is_sent_to_the_new_code_and_its_codes_are_the_coordinators() -> None:
    """FALSIFIER: import it from the Coordinator, the Supervisor or the standalone route."""
    code = [p for p in Path(str(save.__file__)).parent.rglob("*.py") if "tests" not in p.parts]
    assert len(code) > 10 and not [p for p in code if "eight.finish_new" in imports(p)]
    assert finish_new.NEW_EMAIL == finish.NEW_EMAIL
    assert finish_new.ANSWERED == coordinator.handover_finish.ANSWERED
    again = ["reply_failed", "seat_error_connection_reset_error", "seat_error_x_gave_no_judgment", "mailbox_unread"]
    again += [save.NOT_SHOWN, "seat_error_folder_not_seen", "finish_held_by_person"]
    assert all(finish.not_yet(c) for c in [*again, "seat_error_version_refused", "seat_turn_open"])
    ends = ["begun_by_the_code_before", "file_too_large", "record_unreadable"]
    assert not [c for c in [*ends, "client_changed_the_file", "save_refused_no_folder"] if finish.not_yet(c)]


def test_a_seat_is_a_fake_one_in_every_test_here(own: Own) -> None:
    assert isinstance(coordinator.route_of("").open_seat(own.rec), FakeSeat)
