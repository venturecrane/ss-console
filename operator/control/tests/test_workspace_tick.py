"""The workspace's tick against the real Coordinator: every road a request takes, and every place a tick can die."""

from __future__ import annotations

from datetime import date
from hashlib import sha256
from pathlib import Path
from typing import Any

import pytest

from control.coordinator import read
from control.corrections import Line
from control.ports import FILES_REFUSED, OPERATOR_ANSWERED, PortFailed
from control.tests import parts as pt
from control.tests.workspace_world import KIND, NONE_TIME, Workspace, lay, ready
from control.tests.world import MATTER, MIN, Killed
from control.workspace import home as hm
from control.workspace import lead as ld
from control.workspace import limits


def test_a_request_is_done_checked_and_given_back(tmp_path: Path) -> None:
    w = Workspace(tmp_path, lay(), ready())
    one = w.firm.email("m-1")
    w.tick(8)
    assert w.firm.why(one) and w.firm.state(one) == "closed"
    assert w.firm.practice.where() == [(MATTER, "Outgoing/Notes", "letter.txt")]
    assert [r.text for r in w.firm.mail.sent] == ["The letter is in Notes."]
    assert w.calls.count("take") == 1 and len(w.lead.told) == 2 and len(w.lead.sessions) == 1
    assert w.lead.given == [10.0, 9.5]
    assert [x.says for x in w.profile.proposed] == ["Dates are in full"]
    assert w.at(one).step == hm.IDLE
    assert date.fromisoformat((w.at(one).home / ".DELIVERED").read_text().strip())  # the daily sweep counts from it


def test_what_the_check_finds_goes_back_to_the_lead(tmp_path: Path) -> None:
    w = Workspace(tmp_path, lay(), ready("grey"), ready("blue"))
    one = w.firm.email("m-1")
    w.tick(8)
    assert "is not so: It is so" in w.lead.told[2] and "words: grey" in w.lead.told[2]
    assert w.firm.state(one) == "closed" and w.firm.practice.uploads == 1


def test_mail_that_comes_mid_pass_is_told_and_answered(tmp_path: Path) -> None:
    w = Workspace(tmp_path, lay(), ready("blue"), ready("blue again", "m-1", "m-2"), answers=(pt.verdict(1),))
    one = w.firm.email("m-1")
    w.tick()  # taken, laid, and the Lead asked for its shelf
    w.lead.slow = True
    w.tick()
    w.firm.reader.says = [{"asks": "work", "act": "", "joins": 1, "relation": "same"}]
    assert w.firm.email("m-2", "Make it say that it is the blue one again.") == one
    w.tick()
    w.lead.slow = False
    w.tick(8)
    assert "m-2" in w.lead.told[-1]
    after = hm.read_json(w.root / "homes" / one / "thread" / "after-claim.json")
    assert [m["message_id"] for m in after["messages"]] == ["m-2"]
    assert w.firm.state(one) == "closed" and len(w.firm.mail.sent) == 1


def test_a_hold_spends_nothing_and_keeps_the_request(tmp_path: Path) -> None:
    w = Workspace(tmp_path, lay(), *[ready("grey")] * 9)
    one = w.firm.email("m-1")
    w.tick(12)
    p, runs = w.at(one), len(w.lead.told)
    assert p.step == hm.HELD and p["held"]["code"]
    w.tick(30)
    assert len(w.lead.told) == runs and w.firm.state(one) == "with_workspace" and not w.firm.mail.sent


def test_new_mail_moves_a_held_request(tmp_path: Path) -> None:
    w = Workspace(tmp_path, lay(), ready("grey"), ready("grey"), ready("blue", "m-1", "m-2"))
    one = w.firm.email("m-1")
    w.tick(8)
    assert w.at(one).step == hm.HELD
    w.firm.reader.says = [{"asks": "work", "act": "", "joins": 1, "relation": "same"}]
    assert w.firm.email("m-2", "Blue ink only.") == one
    w.tick(8)
    assert w.firm.state(one) == "closed"


def test_a_tick_may_die_anywhere(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Killed at each thing it does in turn, a write of pass.json among them: the request still ends once."""
    fuses: list[Any] = []
    save = hm.Pass.save

    def saved(self: hm.Pass, **now: Any) -> None:
        fuses[-1]() if fuses else None
        save(self, **now)
        fuses[-1]() if fuses else None

    monkeypatch.setattr(hm.Pass, "save", saved)
    probe = tmp_path / "probe"
    probe.mkdir()
    w = Workspace(probe, lay(), ready("grey"), ready("blue"))
    fuses.append(w.fuse)
    w.firm.email("m-1")
    w.tick(6)
    assert w.firm.mail.sent
    places = w.fuse.passed
    assert places > 40
    for n in range(places):
        folder = tmp_path / str(n)
        folder.mkdir()

        def again(home: Path, words: str) -> dict[str, Any]:
            """The Lead does what the folder calls for, whichever run this is."""
            laid = (home / "library" / KIND).is_dir()
            grey = not (home / "letter.txt").is_file()
            got = (ready("grey" if grey else "blue") if laid else lay())(home, words)
            assert got is not None
            return got

        w = Workspace(folder, *[again] * 12)
        fuses.append(w.fuse)
        one = w.firm.email("m-1")
        w.fuse.left = n
        try:
            w.tick(6)
        except Killed:
            pass
        w.tick(8)
        assert w.firm.state(one) == "closed", (n, w.said, w.at(one).kept)
        assert w.firm.practice.uploads == 1 and len(w.firm.mail.sent) == 1, n
        assert w.calls.count("take") <= 2 and len(w.lead.sessions) == 1, n
        assert len(w.lead.told) <= 5, n


def test_two_ticks_at_once_take_one_pass(tmp_path: Path) -> None:
    w = Workspace(tmp_path, lay(), ready())
    w.firm.email("m-1")
    inner = w.call

    def during(verb: str, args: dict[str, Any], body: Path | None = None) -> dict[str, Any]:
        if verb == "take" and not w.calls.count("take"):
            w.setup.seat._call = inner
            w.tick()  # another tick, whole, inside this one's take
            assert not w.calls.count("take") and not w.lead.told
        return inner(verb, args, body)

    w.setup.seat._call = during
    w.tick()
    assert w.calls.count("take") == 1 and len(w.lead.told) >= 1


def test_a_tick_that_finds_the_pass_busy_only_says_it_is_alive(tmp_path: Path) -> None:
    w = Workspace(tmp_path, lay(), ready())
    one = w.firm.email("m-1")
    w.lead.slow = True
    w.tick()
    w.calls.clear()
    with hm.locked(w.at(one).lock) as mine:
        assert mine
        w.tick()
    assert w.calls == ["sync", "offers"]


def test_a_seat_that_is_not_reached_costs_nothing(tmp_path: Path) -> None:
    w = Workspace(tmp_path, lay(), ready())
    one = w.firm.email("m-1")
    w.up = False
    w.tick(3)
    assert not w.lead.told
    w.up = True
    w.tick(8)
    assert w.firm.state(one) == "closed"


def test_a_lead_that_cannot_be_had_lets_the_request_go(tmp_path: Path) -> None:
    w = Workspace(tmp_path, lay(), ready())
    one = w.firm.email("m-1")
    w.lead.unreached = True
    w.tick(int(limits.STEP_S / MIN) + 2)
    assert w.at(one).step == hm.IDLE and w.lead.usd == 0
    w.lead.unreached = False
    w.tick(30)
    assert w.firm.state(one) == "closed" and len(w.firm.mail.sent) == 1


def test_a_lead_with_no_answer_is_asked_and_then_held(tmp_path: Path) -> None:
    w = Workspace(tmp_path)
    one = w.firm.email("m-1")
    w.tick(6)
    assert w.at(one)["held"]["code"] == "lead_gave_no_answer" and len(w.lead.told) == limits.SILENT_RUNS


def test_the_money_ends_the_leads_runs(tmp_path: Path) -> None:
    w = Workspace(tmp_path, *[lay()] * 20)
    w.lead.each = 4.0
    one = w.firm.email("m-1")
    w.tick(9)
    assert w.at(one)["held"]["code"] == "lead_over_spend" and w.lead.given == [10.0, 6.0, 2.0]


def test_a_check_that_keeps_dying_holds(tmp_path: Path) -> None:
    w = Workspace(tmp_path, lay(), ready())
    w.checks.dies = True
    one = w.firm.email("m-1")
    w.tick(9)
    assert w.at(one)["held"]["code"] == "check_lost" and w.checks.started == limits.LOST_RUNS


def test_an_email_that_asks_nothing_is_closed_with_no_reply(tmp_path: Path) -> None:
    none = {"say": "ready", "emails": {"m-1": "nothing_asked"}}
    w = Workspace(tmp_path, lambda _home, _words: none)
    one = w.firm.email("m-1")
    w.tick(5)
    assert w.firm.state(one) == "closed" and not w.firm.mail.sent and not w.checks.started


def test_a_line_nobody_answered_holds_the_work(tmp_path: Path) -> None:
    line = Line(1, "entry-1", "Dates are written in full.", "pat", NONE_TIME)
    w = Workspace(tmp_path, lay(), ready(), lines=[line])
    one = w.firm.email("m-1")
    w.tick(5)
    assert w.at(one).step == hm.HELD and w.at(one)["held"]["why"] == "entry-1" and not w.firm.mail.sent


def test_a_correction_reaches_the_profile_after_the_seat_took_the_work(tmp_path: Path) -> None:
    said = "I always want the date written in full."
    kept = [{"quote": said, "applies": "every_document", "about": "dates", "whose": "own"}]
    w = Workspace(tmp_path, lay(), ready(corrections=kept))
    w.profile.fail = True
    one = w.firm.email("m-1", f"Please draft the blue ledger letter.\n\n{said}")
    w.tick(8)
    assert w.firm.state(one) == "closed" and not w.profile.added
    w.profile.fail = False
    w.tick()
    assert [(e.text, e.scope.person) for e in w.profile.added.values()] == [(said, "pat")], w.at(one).kept
    w.tick(3)
    assert len(w.profile.proposed) == 1


def test_work_that_changes_after_it_was_ready_is_not_given(tmp_path: Path) -> None:
    w = Workspace(tmp_path, lay(), ready())
    one = w.firm.email("m-1")
    run = w.setup.checks.start

    def then_changed(at: Path, home: Path, attempt: str, wall_s: float) -> None:
        run(at, home, attempt, wall_s)
        (home / "letter.txt").write_text("another", encoding="utf-8")

    w.checks.start = then_changed  # type: ignore[method-assign]
    w.tick(5)
    assert w.at(one)["held"]["code"] == "not_what_was_ready" and "blob" not in w.calls


LIST = b"a lamp list"
OF_LIST = {"file_id": "old-1", "sha256": sha256(LIST).hexdigest()}
FOLDER = {"do": "make_folder", "parent_id": "f-1", "to": "Ledgers"}


def _asked_of_files(tmp_path: Path, *acts: dict[str, str], **over: Any) -> tuple[Workspace, str]:
    w = Workspace(
        tmp_path, lay(kinds=[]), ready(files=[], acts=list(acts), **over), ready(files=[], reply="It is there.")
    )
    w.firm.practice.put(MATTER, "old-1", "f-1", "list.pdf", LIST)
    return w, w.firm.email("m-1")


def test_acts_are_done_before_the_reply_and_a_file_goes_with_it(tmp_path: Path) -> None:
    w, one = _asked_of_files(
        tmp_path, FOLDER, {"do": "move_file", **OF_LIST, "to": "f-2"}, {"do": "send_file", **OF_LIST}
    )
    w.tick(8)
    assert w.firm.why(one) == "delivered", w.at(one)["held"]
    assert w.firm.practice.held["old-1"][1].folder_id == "f-2" and w.firm.practice.moves == 1
    assert "Ledgers" in [f.name for f in w.firm.practice.folders(MATTER)]
    [reply] = w.firm.mail.sent
    assert [f.name for f in reply.files] == ["list.pdf"] and w.calls.count("act") == 2


def test_a_list_with_a_new_name_in_it_is_held_whole_by_its_own_code(tmp_path: Path) -> None:
    w, one = _asked_of_files(tmp_path, FOLDER, {"do": "rename_file", **OF_LIST, "to": "Lamps.pdf"})
    w.tick(6)
    assert w.at(one).step == hm.HELD and w.at(one)["held"]["code"] == "rename_not_available"
    assert not w.firm.mail.sent and "act" not in w.calls


def test_files_the_mailbox_will_not_carry_are_told_to_the_lead(tmp_path: Path) -> None:
    w, one = _asked_of_files(tmp_path, {"do": "send_file", **OF_LIST})
    w.firm.mail.fail = PortFailed(FILES_REFUSED)
    w.tick(4)
    w.firm.mail.fail = None
    w.tick(8)
    assert ld.REFUSED[FILES_REFUSED] in "".join(w.lead.told)
    assert w.firm.why(one) == "delivered" and [r.files for r in w.firm.mail.sent] == [()]


def test_the_operators_own_reply_is_laid_where_the_lead_is_told_to_read_it(tmp_path: Path) -> None:
    w, one = _asked_of_files(tmp_path)
    w.firm.mail.fail = PortFailed(OPERATOR_ANSWERED)
    w.tick(4)
    w.firm.mail.fail = None
    w.firm.mail.arrive("own-1", "It is a blue one.", sender="desk@seat.example")
    w.tick(8)
    assert ld.REFUSED[ld.ELSEWHERE] in "".join(w.lead.told)
    laid = hm.read_json(w.root / "homes" / one / hm.SENT)["messages"]
    assert [m["text"] for m in laid] == ["It is a blue one."]
    assert w.firm.why(one) == "delivered" and len(w.firm.mail.sent) == 1


def _fix(home: Path, _words: str) -> dict[str, Any]:
    (home / "right.txt").write_text("blue, in June", encoding="utf-8")
    (before,) = hm.read_json(home / "row.json")["delivered"]
    of = {"revises": before["file_id"], "base_sha256": before["sha256"]}
    return {"say": "ready", "emails": {}, "files": [{"path": "right.txt", "name": before["name"], **of}]}


def test_a_correction_of_smds_makes_a_new_version_and_says_nothing(tmp_path: Path) -> None:
    w = Workspace(tmp_path, lay(), ready(), lay(), _fix)
    one = w.firm.email("m-1")
    w.tick(8)
    two = w.firm.control.correct(one, "The visit is in June, not in May.")["request_id"]
    w.tick(8)
    assert w.firm.why(two) == "corrected" and len(w.firm.mail.sent) == 1
    assert w.firm.practice.held["file-1"][2] == b"blue, in June"
    assert "SMD correction" in w.lead.told[2] and "The visit is in June" in w.lead.told[2]
    assert str(w.at(one).home) in w.lead.told[2]


def test_a_correction_may_be_shown_to_be_mistaken_with_words_that_are_there(tmp_path: Path) -> None:
    def refute(quote: str) -> Any:
        because = {"file": "inputs/request/request.txt", "place": "", "quote": quote}
        return lambda _h, _w: {
            "say": "ready",
            "emails": {},
            "kept": [{"finding": "smd_correction", "because": because}],
        }

    w = Workspace(tmp_path, lay(), ready(), refute("the red ledger"), refute("the blue ledger letter"))
    one = w.firm.email("m-1")
    w.tick(8)
    two = w.firm.control.correct(one, "It should be the red one.")["request_id"]
    w.tick(8)
    assert "neither made in a file nor answered" in w.lead.told[3]
    assert w.firm.state(two) == "closed" and w.firm.practice.uploads == 1 and len(w.firm.mail.sent) == 1


def test_a_correction_joins_work_still_in_hand(tmp_path: Path) -> None:
    w = Workspace(tmp_path, lay(), ready(), ready())
    one = w.firm.email("m-1")
    w.tick()
    w.lead.slow = True
    w.tick()
    assert w.firm.control.correct(one, "The visit is in June, not in May.")["ok"]
    w.lead.slow = False
    w.tick(8)
    assert "The visit is in June" in w.lead.told[-1] and w.firm.state(one) == "closed"


def test_a_matter_or_a_signer_that_is_not_there_is_the_leads_to_settle(tmp_path: Path) -> None:
    w = Workspace(tmp_path, lay(matter_id="matter-9"), lay(signer="Nobody"), lay(), ready())
    one = w.firm.email("m-1")
    w.tick(9)
    assert "the matter could not be found" in w.lead.told[1] and "who signs could not be found" in w.lead.told[2]
    assert w.firm.state(one) == "closed"


def test_a_hold_is_said_to_the_seat_and_raised_once(tmp_path: Path) -> None:
    w = Workspace(tmp_path, lay(), *[ready("grey")] * 9)
    one = w.firm.email("m-1")
    w.tick(12)
    code = w.at(one)["held"]["code"]
    (view,) = read.requests(w.firm.store)
    assert view.flags == (code,) and view.state == "with_workspace"


def test_a_code_of_a_hold_is_always_one_the_seat_takes(tmp_path: Path) -> None:
    w = Workspace(tmp_path, lay())
    one = w.firm.email("m-1")
    w.tick()
    w.at(one).save(step=hm.HELD, held={"code": "Not read: page 4", "why": "Pat Quill's own words"})
    w.tick()
    (view,) = read.requests(w.firm.store)
    assert view.flags == ("not_read:_page_4",)


def test_what_the_seat_says_was_delivered_is_kept_as_it_changes(tmp_path: Path) -> None:
    w = Workspace(tmp_path, lay(), ready(), lay())
    one = w.firm.email("m-1")
    w.tick(8)
    two = w.firm.control.correct(one, "The visit is in June, not in May.")["request_id"]
    w.tick()
    p = w.at(two)
    assert p["origin"] == "correction" and [f["file_id"] for f in p["delivered"]] == ["file-1"]
    p.save(delivered=[])
    w.tick()
    assert [f["file_id"] for f in w.at(two)["delivered"]] == ["file-1"]


def test_a_result_given_while_an_email_is_being_sorted_is_given_again(tmp_path: Path) -> None:
    w = Workspace(tmp_path, lay(), ready())
    one, call, given = w.firm.email("m-1"), w.setup.seat._call, []

    def sorting(verb: str, args: dict[str, Any], body: Path | None = None) -> dict[str, Any]:
        if verb != "result":
            return call(verb, args, body)
        given.append(args["manifest"])
        if len(given) <= limits.STEP_S // MIN + 2:
            return {"ok": False, "error": "mail_being_sorted", "protocol": 1}
        return call(verb, args, body)

    w.setup.seat._call = sorting
    w.tick(int(limits.STEP_S // MIN) + 10)
    assert w.firm.state(one) == "closed" and len(w.lead.told) == 2 and w.calls.count("take") == 1
    assert all(m == given[0] for m in given)


def test_a_question_to_the_firm_goes_alone(tmp_path: Path) -> None:
    ask = {"reply": "Which visit is meant?", "asks_firm": True}
    w = Workspace(tmp_path, lay(), ready(**ask), ready(files=[], **ask))
    w.lead.each = 3.4  # the last of the three runs passes what the request may cost
    one = w.firm.email("m-1")
    w.tick(8)
    assert "the question in `reply` and nothing else" in w.lead.told[2]
    assert w.firm.why(one) == "asked_firm" and w.firm.practice.uploads == 0
    assert [r.text for r in w.firm.mail.sent] == ["Which visit is meant?"]


def test_nothing_is_asked_of_the_firm_while_there_is_money_to_go_on_with(tmp_path: Path) -> None:
    asked = ready(files=[], reply="Which visit is meant?", asks_firm=True)
    w = Workspace(tmp_path, lay(), asked, ready())
    one = w.firm.email("m-1")
    w.tick(8)
    assert ld.TOO_SOON in w.lead.told[2] and w.firm.why(one) != "asked_firm"
    assert [r.text for r in w.firm.mail.sent] == ["The letter is in Notes."]


def test_a_correction_is_never_a_message(tmp_path: Path) -> None:
    said = {"say": "already_answered", "message_id": "sent-1"}
    asked = {"say": "ready", "emails": {}, "reply": "Which visit?", "asks_firm": True}
    w = Workspace(tmp_path, lay(), ready(), lay(), lambda _h, _w: said, lambda _h, _w: asked, _fix)
    one = w.firm.email("m-1")
    w.tick(8)
    two = w.firm.control.correct(one, "The visit is in June, not in May.")["request_id"]
    w.tick(9)
    assert "no message answers it" in w.lead.told[4] and w.firm.why(two) == "corrected"
    assert len(w.firm.mail.sent) == 1
