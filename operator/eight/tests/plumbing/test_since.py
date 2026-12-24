"""Who has written since the work was made: what stops a reply, what lets it be written again, and when SMD is told."""

from __future__ import annotations

from typing import Any

import pytest

from eight.plumbing import REPLY, reply, save, since
from eight.tests.plumbing.fake_seat import AFTER, BEFORE, ROW, FakeSeat
from eight.tests.plumbing.test_reply import Case, case, during, quick, sound  # noqa: F401 - the fixtures are used by name

LATER, LATEST = "2026-01-05T10:30:00.000Z", "2026-01-05T10:45:00.000Z"


def mail(case: Case, at: str = LATER, mid: str = "m-2") -> None:
    case.seat.mail["conv-1"].append(FakeSeat.message(mid, "One more thing.", at))


def test_a_conversation_never_read_whole_stops_every_ending(case: Case) -> None:
    (case.new().home / since.MARK).unlink()
    before = len(case.seat.calls)
    assert case.finish() == "not_yet:thread_unread" == reply.end_quietly(case.seat, case.home, "nothing_asked")
    assert len(case.seat.calls) == before
    (case.home / "thread/after-claim.json").unlink()
    case.seat.fail(BEFORE, "mailbox_unread", "handover_mail")
    row = since.ours(case.seat, case.home)
    assert not since.lay(case.seat, case.home, row, lambda line: None, "lead 9")
    assert not (case.home / since.MARK).exists()


def test_an_email_before_saving_stops_everything(case: Case) -> None:
    mail(case.new())
    assert case.finish() == "new_email" and case.saves() == 0
    case.reads().new(("Better.txt", b"better"))
    assert case.finish() == "delivered" and [f["name"] for f in case.seat.files()] == ["Better.txt"]


def test_an_email_after_saving_lets_the_reply_alone_be_written_again_once(case: Case) -> None:
    during(case.new(), "send_file", lambda: mail(case))
    assert case.finish() == "new_email:saved" == case.finish()  # the same until the thread is read
    case.reads().new(("Other.txt", b"other"))  # other files handed back now are not saved
    case.hand_back("answer", "Report.txt is saved. On your last point, yes.")
    assert case.finish() == "delivered" and [f["name"] for f in case.seat.files()] == ["Report.txt"]
    assert case.seat.replies[0]["message"].endswith("yes.") and case.seat.replies[0]["form"] == "new_document"


def test_a_second_email_after_saving_goes_to_smd(case: Case) -> None:
    during(case.new(), "send_file", lambda: mail(case))
    assert case.finish() == "new_email:saved"
    mail(case.reads(), LATEST, "m-3")
    assert case.finish() == "for_smd:new_email_again:ended" and not case.seat.replies


def answer(case: Case, at: str = LATER) -> None:
    case.seat.sent.append({"graph_message_id": "s-1", "received_at": at, "ours": True})  # pyright: ignore


def test_somebody_who_answered_stops_the_reply_until_the_thread_is_read(case: Case) -> None:
    answer(case.new())
    assert case.finish() == "answered_meanwhile" == case.finish() and case.saves() == 0
    case.reads()
    assert case.finish() == "delivered"


@pytest.mark.parametrize("when", [BEFORE, AFTER])
def test_a_lost_reclaim_never_lets_the_old_reply_go(case: Case, when: str) -> None:
    answer(case.new())
    fault = case.seat.fail(when, "connection_reset_error", "handover_answered", at=len(case.seat.calls) + 2)
    assert case.finish().startswith("not_yet") and fault.struck
    assert case.finish() == "answered_meanwhile" and not case.seat.replies


def test_a_second_answer_goes_to_smd(case: Case) -> None:
    answer(case)
    assert case.finish() == "answered_meanwhile"
    answer(case, "2026-01-05T12:00:00.000Z")
    assert case.finish() == "for_smd:answered_twice:ended"


def test_a_person_holding_the_request_stops_it_before_the_save_and_before_the_reply(case: Case) -> None:
    hand = case.root / "inbox" / "task-hand.md"
    during(case.new(), "send_file", lambda: hand.write_text(ROW))
    assert case.finish() == "not_yet:held_by_person" == case.finish() and not case.seat.replies
    hand.unlink()
    assert case.finish() == "delivered"


def test_a_person_who_takes_it_while_the_mailbox_is_read_stops_it(case: Case) -> None:
    during(case.new(), "answer_thread", lambda: (case.root / "inbox" / "task-hand.md").write_text(ROW))
    assert case.finish() == "not_yet:held_by_person" and case.saves() == 0


def test_an_agent_that_lays_the_thread_out_again_never_hides_an_email_from_the_finish(case: Case) -> None:
    mail(case.new())
    case.lay()  # any agent may, and its reading is past the email that the work was made without
    assert case.finish() == "new_email" and case.saves() == 0
    case.lay()
    assert case.finish() == "new_email"


def test_what_a_lead_reads_later_in_its_own_step_counts_as_read(case: Case) -> None:
    mail(case.new())
    case.lay("lead 1")  # the note it was waiting for, say: ``thread`` tells it to run it again
    assert case.finish() == "delivered"


def test_leads_that_find_nothing_new_do_not_go_round_for_ever(case: Case, monkeypatch: pytest.MonkeyPatch) -> None:
    """An email that is seen after the work and never laid out: each new step's name is no new reading."""
    mail(case.new())
    monkeypatch.setattr(since.thread, "read_to", lambda home: "2026-01-05T10:00:00.000Z")
    ends = []
    for _ in range(since.MOST_TOLD + 1):
        ends.append(case.reads().finish())
    assert ends == ["new_email"] * since.MOST_TOLD + ["for_smd:new_email_again:ended"] and case.saves() == 0


def test_an_email_nobody_reads_goes_to_smd_and_not_round_for_ever(case: Case) -> None:
    during(case.new(), "send_file", lambda: mail(case))
    assert [case.finish() for _ in range(since.MOST_TOLD)] == ["new_email:saved"] * since.MOST_TOLD
    assert case.finish() == "for_smd:new_email_again:ended" and not case.seat.replies


def test_the_operators_own_later_note_stops_the_reply_until_it_is_read(case: Case) -> None:
    case.new().seat.rows[ROW]["envelope"]["seat_notes"] = [{"request_ref": "m-1", "text": "A task was made."}]
    assert case.finish() == "new_email"
    case.lay()
    assert case.finish() == "new_email"  # laid out by an agent, and still not what the work was made from
    assert case.reads().finish() == "delivered"


# -- a reply kept by an earlier try ------------------------------------------------------------------------------------


def kept(case: Case) -> Case:
    """The file saved and the reply's record kept, and the seat gone before it took it."""
    case.new().seat.fail(BEFORE, "seat_unreachable", "handover_deliver")
    assert case.finish() == "not_yet:seat_unreachable" and (case.home / REPLY).exists()
    return case


def test_a_kept_reply_waits_while_a_person_has_the_request(case: Case) -> None:
    hand = kept(case).root / "inbox" / "task-hand.md"
    hand.write_text(ROW)
    assert case.finish() == "not_yet:held_by_person" and not case.seat.replies
    hand.unlink()
    assert case.finish() == "delivered"


def test_a_person_who_takes_the_request_during_the_last_look_still_stops_the_reply(case: Case) -> None:
    during(kept(case), "handover_answered", lambda: (case.root / "inbox" / "task-hand.md").write_text(ROW))
    assert case.finish() == "not_yet:held_by_person" and not case.seat.replies


@pytest.mark.parametrize(("then", "code"), [(mail, "new_email:saved"), (answer, "answered_meanwhile:saved")])
def test_a_kept_reply_is_written_again_when_somebody_wrote_since(case: Case, then: Any, code: str) -> None:
    then(kept(case))
    assert case.finish() == code and not case.seat.replies and not (case.home / REPLY).exists()
    case.reads().hand_back("answer", "Report.txt is saved, and yes.")
    assert case.finish() == "delivered" and case.seat.replies[0]["message"].endswith("and yes.")
    sound(case)


def test_a_kept_reply_from_before_a_later_reading_never_goes(case: Case) -> None:
    old = save.load(kept(case).home / REPLY)
    mail(case)
    assert case.finish() == "new_email:saved"
    save.keep(case.home / REPLY, old)  # a death after it was told and before the old words were dropped
    case.reads().hand_back("answer", "Report.txt is saved, and yes.")
    assert case.finish() == "delivered" and case.seat.replies[0]["message"].endswith("and yes.")


def test_a_kept_reply_the_seat_has_taken_is_only_asked_for_again(case: Case) -> None:
    case.new().seat.fail(AFTER, "connection_reset_error", "handover_deliver")
    assert case.finish().startswith("not_yet")
    mail(case)  # after our reply: a request of its own
    assert case.finish() == "delivered" and len(case.seat.replies) == 1
