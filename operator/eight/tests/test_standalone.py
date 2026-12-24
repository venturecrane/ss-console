"""The standalone route end to end: the Coordinator and all of the plumbing, with stand-ins for the agents and a fake
seat. Whatever happens on the way, a document is saved once, one reply goes, and no request is left with nobody."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from eight import coordinator
from eight.plumbing import check, ready_made, reply, save, since, thread
from eight.tests.plumbing.fake_seat import killed_everywhere
from eight.tests.stand import NO_CHANGE, PLAN, SSN, Stand

UNPROVEN = ("stopped:not_read_back", "stopped:folder_not_seen_yet")
ALL = ["lead", "worker", "checker"]


@pytest.fixture
def s(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Stand:
    return Stand(tmp_path, monkeypatch)


def for_smd(s: Stand, code: str) -> None:
    """SMD was told once, the row was given back on the seat, and the task is closed."""
    assert s.ended[-1] == f"person:{code}"
    (told,) = s.smd()
    assert f"Ending: {code}\n" in told
    assert [c.op for c in s.seat.calls if c.landed].count("handover_end") == 1
    assert s.place.open_rows() == [] and not s.replies()


# -- each kind of ending -----------------------------------------------------------------------------------------------


def test_a_reply_with_no_document(s: Stand) -> None:
    s.does["worker"] = s.answer
    assert s.go() == "filed" and s.steps() == ALL
    assert s.replies() == ["The answer is four."] and s.saved() == [] and s.smd() == []


def test_a_new_document_is_saved_once_answered_once_and_its_record_is_swept_with_it(s: Stand) -> None:
    assert s.go() == "filed" and s.steps() == ALL
    assert s.saved() == [b"the work"] and s.replies() == ["Paper.txt is saved."]
    assert (coordinator.Record(s.place, s.row_home.name).dir / reply.SWEEP).read_text() == (
        s.row_home / reply.SWEEP
    ).read_text()
    assert s.place.open_rows() == []


def test_a_revision_needs_nothing_but_the_file_id(s: Stand) -> None:
    fid = s.seat.add_file("Draft.txt", b"their words")
    s.does["worker"] = lambda: s.revise(fid)
    assert s.go() == "filed"
    assert s.saved() == [b"their words and ours"] and s.replies() == ["Draft.txt is changed."]


@pytest.mark.parametrize("mended", [True, False])
def test_what_the_save_refuses_goes_back_to_the_worker_once(s: Stand, mended: bool) -> None:
    s.does |= {"worker": lambda: s.new(f"Number {SSN}"), "fix refused": lambda: s.new("mended" if mended else SSN)}
    ending = s.go()
    assert s.steps() == [*ALL, "fix refused", "confirm refused"]
    assert "WRONG: not saved: file 1 has a full Social Security number in it" in s.told("fix refused")
    if mended:
        assert ending == "filed" and s.saved() == [b"mended"] and len(s.replies()) == 1
    else:
        for_smd(s, "refused:ssn_in_file:1")
        assert s.saved() == [] and SSN not in s.smd()[0]


def test_a_reply_with_a_social_security_number_is_refused_before_anything_is_saved(s: Stand) -> None:
    seen: list[int] = []
    s.does["worker"] = lambda: s.new(message=f"Paper.txt is saved. Number {SSN}")
    s.does["fix refused"] = lambda: (seen.append(len(s.saved())), s.new())[1]
    assert s.go() == "filed" and seen == [0]
    assert "the reply has a full Social Security number in it" in s.told("fix refused")
    assert s.replies() == ["Paper.txt is saved."] and s.saved() == [b"the work"]


def test_a_lasting_preference_is_kept_after_the_reply_as_its_writer_said_it(s: Stand) -> None:
    wish = {"quote": "From now on number the pages.", "kind": "invented"}
    s.does["worker"] = lambda: s.new(preferences=[wish])
    assert s.go() == "filed"
    assert [{k: p[k] for k in wish} for p in s.seat.preferences] == [wish]
    done = [c.op for c in s.seat.calls if c.landed]
    assert done.index("handover_prefer") > done.index("handover_deliver")


def test_work_that_could_not_be_made_is_smds_and_never_an_empty_reply(s: Stand) -> None:
    s.does["worker"] = lambda: s.back("new_document", "I could not.")
    s.go()
    for_smd(s, "not_made")
    assert s.steps() == ["lead", "worker"]


@pytest.mark.parametrize(("ending", "how"), [("NOTHING ASKED", "nothing_asked"), ("CANNOT TELL THE MATTER", "")])
def test_what_the_lead_can_end(s: Stand, ending: str, how: str) -> None:
    s.says["lead"] = f"Nothing.\nLEAD: {ending}"
    if how:
        assert s.go() == f"closed:{how}" and s.replies() == [] and s.smd() == [] and s.place.open_rows() == []
    else:
        s.go()
        for_smd(s, "matter_not_found")
    assert s.steps() == ["lead"]


def test_a_quiet_ending_the_seat_refuses_goes_back_to_the_lead_once(s: Stand) -> None:
    s.says["lead"] = "Answered.\nLEAD: ALREADY ANSWERED"  # by no message at all
    assert s.go() == "filed" and s.steps() == ["lead", "lead refused", "worker", "checker"]
    assert "did not take that ending" in s.told("lead refused") and len(s.replies()) == 1


def test_the_cost_limit_is_smds_and_the_row_goes_back(s: Stand) -> None:
    (s.row_home / "cap_usd").write_text("0.40")
    s.go()
    for_smd(s, "cost_limit")
    assert s.ran == []


# -- a new email -------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("changes", [True, False])
def test_a_new_email_during_the_work_is_read_by_the_lead_before_anything_is_saved(s: Stand, changes: bool) -> None:
    s.does["checker"] = s.writes
    s.says["lead again"] = "2. Use the new date.\nLEAD: PLAN" if changes else NO_CHANGE
    s.does["worker again"] = lambda: s.new("with the new date")
    assert s.go() == "filed"
    assert s.steps() == [*ALL, "lead again", *(["worker again", "checker again"] if changes else [])]
    assert s.saved() == [b"with the new date" if changes else b"the work"] and len(s.replies()) == 1
    if changes:
        assert "2. Use the new date." in s.told("worker again")


def after_saving(s: Stand, monkeypatch: pytest.MonkeyPatch, act: Callable[[], None]) -> None:
    real, left = save.save_all, [act]

    def saves(*a: object) -> object:
        out = real(*a)  # type: ignore[arg-type]
        if left:
            left.pop()()
        return out

    monkeypatch.setattr(save, "save_all", saves)


@pytest.mark.parametrize("changes", [True, False])
def test_a_new_email_after_saving_changes_the_reply_alone(s: Stand, monkeypatch: pytest.MonkeyPatch, changes) -> None:
    after_saving(s, monkeypatch, s.writes)
    s.says["lead again"] = PLAN if changes else NO_CHANGE
    s.does["worker again"] = lambda: s.new("other words", "Paper.txt is saved, and yes to the other thing.")
    assert s.go() == "filed" and s.saved() == [b"the work"]
    assert "stay as they are" in s.told("lead again") and "NOTHING ASKED" not in s.told("lead again")
    if changes:
        assert s.replies() == ["Paper.txt is saved, and yes to the other thing."]
        assert "make none" in s.told("worker again") and "look only at the reply" in s.told("checker again")
    else:
        assert s.replies() == ["Paper.txt is saved."] and s.steps() == [*ALL, "lead again"]


def test_a_second_new_email_after_saving_is_smds_who_is_told_what_is_saved(s: Stand, monkeypatch) -> None:
    after_saving(s, monkeypatch, s.writes)
    s.does["lead again"] = lambda: None
    s.does["checker again"] = s.writes
    s.go()
    for_smd(s, "new_email_again")
    assert s.saved() == [b"the work"] and "never save them again: Paper.txt." in s.smd()[0]


# -- the duties, each of which fails here when its call is taken out or moved ------------------------------------------


def test_what_a_worker_reads_is_never_what_the_plan_was_made_from(s: Stand) -> None:
    """Only a Lead's reading counts: any other's, and the email the Worker saw would pass for one planned for."""

    def reads_a_new_one() -> None:
        s.writes()
        row = thread.still_ours(s.seat, s.row_home)
        assert not isinstance(row, str) and since.lay(s.seat, s.row_home, row, lambda _line: None)
        s.new()

    s.does["worker"] = reads_a_new_one
    s.says["lead again"] = NO_CHANGE
    assert s.go() == "filed" and "lead again" in s.steps()


def test_a_lead_cut_off_as_it_ended_is_not_taken_to_have_read_what_came_since(s: Stand, monkeypatch) -> None:
    real, left = coordinator.Record.save, [1]

    def dies(rec: coordinator.Record, **k: object) -> None:
        if left and "lead" in str(k.get("said", "")):
            left.pop()
            s.writes()
            raise KeyboardInterrupt
        real(rec, **k)

    monkeypatch.setattr(coordinator.Record, "save", dies)
    with pytest.raises(KeyboardInterrupt):
        s.go()
    rec = coordinator.Record(s.place, s.row_home.name)
    rec.save(run={**rec.state["run"], "taken": False})  # its words are there, and nobody had taken them
    s.says["lead again"] = NO_CHANGE
    assert s.go() == "filed" and s.steps() == [*ALL, "lead again"]


def test_what_is_changed_after_the_checker_said_right_is_not_saved(s: Stand, monkeypatch) -> None:
    real, left = reply.finish, [1]

    def touched(*a: object, **k: object) -> str:
        if left:
            left.pop()
            (s.work / "Paper.txt").write_text("changed behind the Checker")
        return real(*a, **k)  # type: ignore[arg-type]

    monkeypatch.setattr(reply, "finish", touched)
    s.does["fix refused"] = lambda: s.new("seen again")
    assert s.go() == "filed" and s.saved() == [b"seen again"]
    assert "something changed after it was checked" in s.told("fix refused")


def test_what_changes_while_the_checker_looks_is_not_saved(s: Stand) -> None:
    s.does |= {"checker": lambda: s.new("changed meanwhile"), "fix refused": lambda: s.new("seen again")}
    assert s.go() == "filed" and s.saved() == [b"seen again"] and "fix refused" in s.steps()


def test_work_found_wrong_is_fixed_once_and_only_the_fix_is_marked_as_checked(s: Stand) -> None:
    marked: list[bool] = []
    s.says["checker"] = "WRONG: the date.\nVERDICT: WRONG"
    s.does["fix"] = lambda: (marked.append((s.row_home / check.PASSED).exists()), s.new("mended"))[1]
    assert s.go() == "filed" and marked == [False] and s.steps() == [*ALL, "fix", "confirm"]
    assert s.saved() == [b"mended"]


@pytest.mark.parametrize("step", ["lead", "worker", "checker"])
def test_a_death_as_a_steps_words_go_on_the_record_loses_nothing(s: Stand, monkeypatch, step: str) -> None:
    real, left = coordinator.Record.save, [1]

    def dies(rec: coordinator.Record, **k: object) -> None:
        real(rec, **k)
        if left and step in str(k.get("said", "")):
            left.pop()
            raise KeyboardInterrupt

    monkeypatch.setattr(coordinator.Record, "save", dies)
    with pytest.raises(KeyboardInterrupt):
        s.go()
    assert s.go() == "filed" and s.steps() == ALL and s.saved() == [b"the work"] and len(s.replies()) == 1


def test_a_ready_made_runs_judgement_is_asked_before_saving_and_never_after(s: Stand, monkeypatch) -> None:
    after_saving(s, monkeypatch, s.writes)
    s.says["lead again"] = NO_CHANGE
    asked: list[bool] = []

    def accept(home: Path, *_a: object) -> list[ready_made.Finding]:
        asked.append(save.began(home))
        return [ready_made.Finding("sorter", "The count is short.", True)] if len(asked) == 1 else []

    monkeypatch.setattr(ready_made, "accept", accept)
    assert s.go() == "filed" and asked == [False, False]
    assert "WRONG: not saved: The count is short." in s.told("fix refused")


@pytest.mark.parametrize("answers", [False, True])
def test_a_judgement_nobody_can_mend_or_give_is_smds(s: Stand, monkeypatch, answers: bool) -> None:
    def accept(*_a: object) -> list[ready_made.Finding]:
        if not answers:
            raise ready_made.Unanswered("sorter")
        return [ready_made.Finding("sorter", "Too far off.", False)]

    monkeypatch.setattr(ready_made, "accept", accept)
    s.go()
    for_smd(s, "work_not_accepted_for_good" if answers else "work_not_judged")
    assert s.saved() == [] and s.steps() == ALL and ("Too far off." in s.smd()[0]) == answers


def test_not_yet_is_asked_again(s: Stand) -> None:
    s.seat.fail(error="seat_draining", op="handover_deliver", times=3)
    assert s.go() == "filed" and len(s.replies()) == 1


def test_a_seat_out_of_reach_stops_the_step_for_the_supervisor(s: Stand) -> None:
    s.seat.unreachable(10_000)
    assert s.go().startswith("stopped:") and s.smd() == [] and s.place.open_rows()
    s.seat.faults.clear()
    assert s.go() == "filed"


def test_a_give_back_that_did_not_land_is_asked_again(s: Stand) -> None:
    s.does["worker"] = lambda: s.back("new_document", "I could not.")
    s.seat.lost_pages = 2
    s.go()
    assert s.ended == ["person:not_made"] and len(s.smd()) == 1
    assert [c.op for c in s.seat.calls if c.landed].count("handover_end") == 1


def test_every_refusal_the_plumbing_has_is_worded() -> None:
    """A refusal with no words would go to SMD where the Worker could have put it right."""
    import re

    from eight.finish import SAY

    found: set[str] = set()
    for name in ("check", "reply", "save"):
        text = (Path(check.__file__).parent / f"{name}.py").read_text()
        for call in re.findall(r"(?:refused\(\[|_Wrong\(|wrong = \[)([^\n]*)", text):
            found |= set(re.findall(r'"([a-z_]{6,})[":]', call))
    assert found >= {"not_checked", "base_not_live", "ssn_in_message"}
    assert found - set(SAY) == {"answer", "answered_by_missing", "files_already_saved"}  # a form's name; the Lead's own
    assert all(line.format(n=1).endswith((".", "list.")) for line in SAY.values())


# -- a death at any call -----------------------------------------------------------------------------------------------


@pytest.mark.parametrize("kind", ["new", "revision", "late", "smd"])
def test_a_death_at_every_seat_call_saves_and_answers_at_most_once(tmp_path: Path, kind: str) -> None:
    made = 0
    with pytest.MonkeyPatch.context() as mp:

        def make() -> Stand:
            nonlocal made
            made += 1
            s = Stand(tmp_path / str(made), mp)
            if kind == "revision":
                fid = s.seat.add_file("Draft.txt", b"their words")
                s.does["worker"] = lambda: s.revise(fid)
            if kind == "late":
                s.does["checker"] = lambda: None if len(s.seat.mail["conv-1"]) > 1 else s.writes()
            if kind == "smd":
                s.does["worker"] = lambda: s.back("new_document", "I could not.")
            return s

        def ended(s: Stand) -> None:
            assert len(s.replies()) <= 1 and len(s.saved()) <= 1 and len(s.smd()) <= 1, s.ended
            if kind == "smd":
                assert s.ended[-1] == "person:not_made" and not s.replies()
            elif s.ended[-1] in UNPROVEN:  # a send may have landed and nothing shows it: never sent again
                assert s.place.open_rows() and not s.replies()
            elif not s.smd():
                assert s.ended[-1] in ("filed", "closed:elsewhere") and len(s.replies()) == 1, s.ended

        def run(s: Stand) -> None:
            if s.place.open_rows():
                s.go()

        assert killed_everywhere(make, run, lambda s: s.seat, ended, again=3) > 20
