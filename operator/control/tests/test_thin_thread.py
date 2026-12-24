"""One request from its email to its close, and everything that may go wrong on the way. All of it is invented."""

from __future__ import annotations

import json
from hashlib import sha256
from pathlib import Path

import pytest

from bench.run import How, bench
from bench.slots import load
from control.coordinator import read
from control.ports import PortFailed
from control.tests.world import HOUR, MATTER, MIN, OTHER, REN, Killed, World


@pytest.fixture
def w(tmp_path: Path) -> World:
    return World(tmp_path)


def test_an_email_is_done_filed_answered_and_closed(w: World) -> None:
    r = w.email("m-1")
    taken = w.take(r)
    assert [e["graph_id"] for e in taken["emails"]] == ["m-1"]
    assert w.give(taken)["ok"]
    w.control.advance()
    assert w.practice.where() == [(MATTER, "Outgoing/Notes", "letter.txt")]
    assert [(s.in_reply_to, s.to, s.text) for s in w.mail.sent] == [
        ("m-1", ("pat@firm.example",), "The letter is in Outgoing/Notes.")
    ]
    assert read.history(w.store, r) == [
        "listed", "offered", "with_workspace", "returned", "filed", "replied", "closed"
    ]  # fmt: skip
    assert w.why(r) == "delivered"
    assert [f.sha256 for f in read.filings(w.store, r)] == [sha256(b"a letter").hexdigest()]
    assert [p.sent_id for p in read.replies(w.store, r)] == ["sent-1"]
    assert not (w.home / "spool" / r).exists()
    before = read.snapshot(w.store)
    w.wait(2 * HOUR)
    assert read.snapshot(w.store) == before and len(w.mail.sent) == 1


def test_two_emails_of_one_conversation_are_both_answered_or_nothing_is_taken_back(w: World) -> None:
    """2026-12-23: the first of two asks was answered and the second was counted as done with it."""
    r = w.email("m-1")
    assert w.email("m-2", "And the green one, as its own letter.") == r
    taken = w.take(r)
    one = {"m-1": "answered"}
    got = w.give(taken, verdicts=one)
    assert (got["error"], got["emails"]) == ("email_not_addressed", ["m-2"])
    w.wait(3 * HOUR, beat=(r, taken["token"]))
    assert w.state(r) == "with_workspace" and not w.mail.sent and not w.practice.where()
    assert w.give(taken, verdicts={**one, "m-2": "answered"})["ok"]
    w.control.advance()
    assert w.why(r) == "delivered" and [s.in_reply_to for s in w.mail.sent] == ["m-2"]


def test_a_follow_up_during_the_work_makes_the_result_stale(w: World) -> None:
    r = w.email("m-1")
    taken = w.take(r)
    assert w.email("m-2", "Use the June date.") == r
    for _ in range(4):  # however often it is offered back, it is never the work's failing
        got = w.give(taken)
        assert (got["error"], got["mail_seq"]) == ("new_mail", 2)
    now = w.control.sync(r, taken["token"])
    assert [e["graph_id"] for e in now["emails"]] == ["m-1", "m-2"] and w.state(r) == "with_workspace"
    assert w.give({**taken, "mail_seq": now["mail_seq"], "emails": now["emails"]})["ok"]
    w.control.advance()
    assert w.why(r) == "delivered" and len(w.mail.sent) == 1


def test_an_email_after_the_result_gets_its_own_record(w: World) -> None:
    r = w.email("m-1")
    w.give(w.take(r))
    second = w.email("m-2", "One more letter, to the other side.")
    w.control.advance()
    assert second != r and w.why(r) == "delivered"
    after = next(v for v in read.requests(w.store) if v.id == second)
    assert after.follows == r and after.state == "offered"


def test_a_take_asked_again_answers_as_it_did(w: World) -> None:
    r = w.email("m-1")
    first = w.take(r)
    assert w.control.take(r, 1, "worker-1") == first
    assert w.control.take(r, 1, "worker-2")["error"] == "taken"
    assert w.give(first)["ok"] and w.control.take(r, 1, "worker-1") == first
    before = read.snapshot(w.store)
    assert w.control.result(r, first["token"], {"another": "result"})["error"] == "result_already_accepted"
    assert read.snapshot(w.store) == before


def test_the_same_result_twice_is_one_result(w: World) -> None:
    r = w.email("m-1", "What day is it?")
    taken = w.take(r)
    first = w.give(taken, None)
    w.clock.advance(5)
    assert first["ok"] and w.give(taken, None) == first
    w.control.advance()
    assert w.give(taken, None) == first and len(w.mail.sent) == 1


@pytest.mark.parametrize(
    ("over", "code"),
    [
        ({"reply_text": "  "}, "empty_reply"),
        ({"reply_text": "It is 123-45-6789."}, "reply_has_ssn"),
        (
            {"items": [{"name": "x.txt", "sha256": "0" * 64, "bytes": 3, "folder": {"path": "Outgoing"}}]},
            "bytes_missing",
        ),
        (
            {"items": [{"name": "../x", "sha256": "0" * 64, "bytes": 3, "folder": {"path": "Outgoing"}}]},
            "malformed_result",
        ),
        ({"verdicts": {"m-1": "maybe"}}, "malformed_result"),
        ({"verdicts": {"m-1": "nothing_asked"}}, "email_not_addressed"),
        ({"mail_seq_seen": "1"}, "malformed_result"),
    ],
)
def test_what_a_result_may_not_be(w: World, over: dict, code: str) -> None:
    r = w.email("m-1")
    assert w.give(w.take(r), **over)["error"] == code
    assert w.state(r) == "with_workspace" and not w.practice.where() and not w.mail.sent


def test_a_folder_name_that_fits_two_places_is_refused(w: World) -> None:
    w.practice.make_folder(MATTER, "Drafts", "f-1")
    w.practice.make_folder(MATTER, "drafts", "f-2")
    taken = w.take(w.email("m-1"))
    got = w.give(taken, items=[w.item(taken, b"x", folder={"path": "Drafts"})])
    assert got["error"] == "folder_ambiguous"


def test_the_same_folder_as_an_earlier_file_makes_no_folder(w: World) -> None:
    w.practice.put(MATTER, "old", "f-2", "first.txt", b"first")
    r = w.email("m-1")
    taken = w.take(r)
    items = [w.item(taken, b"x", folder={"same_as": "old"}), w.item(taken, b"y", "two.txt", folder={"same_as": "old"})]
    assert w.give(taken, items=items)["ok"]
    w.control.advance()
    assert w.why(r) == "delivered" and w.practice.made == 0
    assert {folder for _m, folder, _n in w.practice.where()} == {"Outgoing/Notes"}


def test_the_same_folder_as_a_file_of_another_matter_is_refused(w: World) -> None:
    w.practice.put(OTHER, "old", "g-1", "first.txt", b"first")
    taken = w.take(w.email("m-1"))
    assert w.give(taken, items=[w.item(taken, b"x", folder={"same_as": "old"})])["error"] == "folder_not_found"


def test_two_files_for_one_new_folder_make_it_once(w: World) -> None:
    r = w.email("m-1")
    taken = w.take(r)
    where = {"path": "outgoing/Letters/June"}
    items = [w.item(taken, b"x", "a.txt", folder=where), w.item(taken, b"y", "b.txt", folder=where)]
    assert w.give(taken, items=items)["ok"]
    w.control.advance()
    assert w.practice.made == 2
    assert [folder for _m, folder, _n in w.practice.where()] == ["Outgoing/Letters/June"] * 2


def test_a_new_version_replaces_only_what_the_work_read(w: World) -> None:
    w.practice.put(MATTER, "old", "f-2", "first.txt", b"first")
    r = w.email("m-1")
    taken = w.take(r)
    revised = {"revises": "old", "base_sha256": sha256(b"first").hexdigest()}
    assert w.give(taken, items=[w.item(taken, b"second", "first.txt", **revised)])["ok"]
    w.control.advance()
    assert w.practice.held["old"][2] == b"second" and len(w.practice.held) == 1 and w.why(r) == "delivered"


def test_a_file_the_firm_changed_meanwhile_is_never_overwritten(w: World) -> None:
    w.practice.put(MATTER, "old", "f-2", "first.txt", b"first")
    r = w.email("m-1")
    taken = w.take(r)
    revised = {"revises": "old", "base_sha256": sha256(b"first").hexdigest()}
    w.give(taken, items=[w.item(taken, b"second", "first.txt", **revised)])
    w.practice.put(MATTER, "old", "f-2", "first.txt", b"the firm's own", "v2")
    w.control.advance()
    assert w.practice.held["old"][2] == b"the firm's own"
    assert w.state(r) == "offered" and w.take(r)["pass_n"] == 2  # the workspace looks again


@pytest.mark.parametrize("where", ["add_file", "begun", "landed", "read_back"])
def test_the_seat_going_down_during_a_filing_never_files_twice(w: World, where: str) -> None:
    r = w.email("m-1")
    w.give(w.take(r))
    w.practice.fail[where] = Killed()
    with pytest.raises(Killed):
        w.control.advance()
    w.restart()
    w.wait(20 * MIN)
    assert w.practice.where() == [(MATTER, "Outgoing/Notes", "letter.txt")]
    assert w.practice.uploads == 1 and len(read.filings(w.store, r)) == 1
    assert w.why(r) == "delivered" and len(w.mail.sent) == 1


def test_a_file_that_reads_back_wrong_is_read_again_and_never_sent_again(w: World) -> None:
    r = w.email("m-1")
    w.give(w.take(r))
    w.practice.fail["landed"] = PortFailed("timed_out")
    w.control.advance()
    del w.practice.fail["landed"]
    matter, row, _content = w.practice.held["file-1"]
    w.practice.held["file-1"] = (matter, row, b"other bytes")
    w.wait(3 * HOUR)
    assert w.practice.uploads == 1 and w.state(r) == "returned" and "FILE_S" in w.flags(r)


def test_a_filing_that_fails_is_tried_until_it_is_done(w: World) -> None:
    r = w.email("m-1")
    w.give(w.take(r))
    w.practice.fail["folders"] = PortFailed("down")
    w.wait(30 * HOUR)
    assert w.state(r) == "returned" and set(w.flags(r)) == {"FILE_S", "REQUEST_MAX_S"}
    w.practice.fail.clear()
    w.wait(HOUR)
    assert w.why(r) == "delivered" and w.practice.uploads == 1


@pytest.mark.parametrize("went", [True, False])
@pytest.mark.parametrize("how", [PortFailed("timed_out"), Killed()])
def test_a_reply_that_did_not_say_it_was_sent_goes_out_once(w: World, went: bool, how: BaseException) -> None:
    r = w.email("m-1")
    w.give(w.take(r))
    w.mail.fail, w.mail.fail_after = how, went
    if isinstance(how, Killed):
        with pytest.raises(Killed):
            w.control.advance()
    else:
        w.control.advance()
    w.restart()
    w.wait(30 * MIN)
    assert len(w.mail.sent) == 1 and w.why(r) == "delivered"
    assert [p.sent_id for p in read.replies(w.store, r)] == ["sent-1"]


def test_two_asks_on_one_matter_and_the_second_lead_learns_of_the_first_reply(w: World) -> None:
    first, second = w.email("m-1"), w.email("m-2", "The green ledger letter.", conversation="c-2", subject="Green")
    one, two = w.take(first), None
    w.control.matter(first, one["token"], MATTER)
    assert next(v for v in read.requests(w.store) if v.id == second).related == (first,)
    assert w.control.take(second, 1, "worker-2")["error"] == "held_for"
    assert w.give(one)["ok"]
    w.control.advance()
    two = w.take(second)
    assert two["already_sent"] == [{"request_id": first, "sent_id": "sent-1"}]
    assert w.give(two, b"the green one")["ok"]
    w.control.advance()
    assert w.why(second) == "delivered" and len(w.mail.sent) == 2


def test_a_reply_is_stopped_once_when_the_same_person_was_answered_on_the_matter_since(w: World) -> None:
    """Two records whose matters were settled only as their results came back, so neither held the other."""
    first = w.email("m-1")
    w.reader.says = [None]
    second = w.email("m-2", "The green ledger letter.", conversation="c-2", subject="Green", sender=REN)
    w.wait(3 * MIN)
    one, two = w.take(first), w.take(second, "worker-2")
    w.email("m-3", "This too.", conversation="c-2", sender="pat@firm.example")
    two |= {k: w.control.sync(second, two["token"])[k] for k in ("mail_seq", "emails")}
    w.give(one)
    w.control.advance()
    stopped = w.give(two, b"green")
    assert (stopped["error"], stopped["replies"][0]["request_id"]) == ("answered_elsewhere", first)
    assert w.give(two, None, reply_text="", verdicts={}, already_answered="sent-1")["error"] == "email_not_addressed"
    assert w.give(two, b"green")["ok"]  # it knows now, and has something new to say
    w.control.advance()
    assert w.why(second) == "delivered" and len(w.mail.sent) == 2


def test_both_results_in_before_either_reply_still_sends_one_and_asks_the_other_again(w: World) -> None:
    first, second = w.email("m-1"), w.email("m-2", conversation="c-2", sender=REN)
    one, two = w.take(first), w.take(second, "worker-2")
    w.email("m-3", "Please send it to me too.", conversation="c-2")
    two |= {k: w.control.sync(second, two["token"])[k] for k in ("mail_seq", "emails")}
    assert w.give(one)["ok"] and w.give(two)["ok"]
    w.control.advance()
    assert len(w.mail.sent) == 1 and w.state(second) == "offered"
    again = w.take(second, "worker-3")
    assert again["already_sent"][0]["sent_id"] == "sent-1"


def test_already_answered_must_name_a_message_that_answered_it(w: World) -> None:
    r = w.email("m-1")
    taken = w.take(r)
    done = {"reply_text": "", "already_answered": "sent-9"}
    assert w.give(taken, None, **done)["error"] == "no_such_reply"
    w.clock.advance(60)
    w.mail.arrive("ours-1", "It is done.", sender="desk@seat.example")
    assert w.give(taken, None, **(done | {"already_answered": "ours-1"}))["ok"]
    w.control.advance()
    assert w.why(r) == "already_answered" and not w.mail.sent


def test_work_that_finds_nothing_asked_closes_without_a_word(w: World) -> None:
    r = w.email("m-1")
    assert w.give(w.take(r), None, reply_text="", verdicts={"m-1": "nothing_asked"})["ok"]
    w.control.advance()
    assert w.why(r) == "nothing_asked" and not w.mail.sent


def test_a_worker_that_speaks_another_protocol_changes_nothing(w: World) -> None:
    r = w.email("m-1")
    before = read.snapshot(w.store)
    assert w.control.take(r, 1, "worker-1", speaks=[2])["error"] == "protocol_mismatch"
    assert w.control.offers(speaks=[1, 2])["ok"] and read.snapshot(w.store) == before


def test_switching_off_gives_back_only_what_nothing_went_out_for(w: World) -> None:
    r, other = w.email("m-1"), w.email("m-9", conversation="c-9", sender=REN)
    w.give(w.take(r))
    got = w.control.release()
    assert (got["released"], got["kept"]) == ([other], [r]) and w.why(other) == "released"


# -- the same control through its one door, on the Proof Bench ---------------------------------------------------------

WORK = {"asks": "work", "act": "", "joins": 0, "relation": "different"}
NOTE = {
    "reply": "Done.",
    "matter_id": "matter-1",
    "files": [{"name": "note.txt", "folder": {"path": "Outgoing/Notes"}}],
}
FILED = [{"folder": "Outgoing/Notes", "name": "note.txt"}]


def _mail(message_id: str, at: str, text: str, **more: object) -> dict:
    return {"id": message_id, "sender": "pat@firm.example", "received_at": f"2031-03-04T{at}:00Z", "text": text, **more}


FIRST = _mail("m-1", "16:59", "Please write Ren Alder a note.")

SHAPES: dict[str, dict] = {
    "two-emails-minutes-apart": {
        "later": [_mail("m-2", "17:04", "And the July visit.")],
        "expect": {"filings": FILED, "closed": "delivered", "passes": 1},
    },
    "plain-question": {
        "intake": {**WORK, "asks": "question"},
        "operator": {"reply": "On Friday."},
        "expect": {"closed": "answered"},
    },
    "out-of-office": {"first": {**FIRST, "headers": {"Auto-Submitted": "auto-replied"}}, "expect": {}},
    "two-conversations-two-asks": {
        "later": [_mail("m-2", "17:04", "Who is the other driver?", conversation_id="c-2")],
        "lead": {"reply": "Here it is."},
        "expect": {"filings": [], "closed": "delivered"},
    },
    "a-wait-runs-out": {"lead_takes": 1e9, "expect": {}},
    "seat-down-then-back": {"down": "2031-03-04T17:05:00Z", "expect": {"filings": FILED, "closed": "delivered"}},
    "email-after-the-result": {
        "later": [_mail("m-2", "17:30", "Now one for Sol as well.")],
        "lead": {"reply": "Here it is."},
        "expect": {"filings": [], "closed": "delivered"},
    },
}


@pytest.mark.parametrize("slot", SHAPES)
def test_the_control_passes_the_bench_slot(tmp_path: Path, slot: str) -> None:
    """Each answer the case has not saved is named by the bench, saved, and the case run again, as an author would."""
    shape, held = SHAPES[slot], load()
    case = tmp_path / "a-case"
    (case / "stub").mkdir(parents=True)
    (case / "stub" / "note.txt").write_bytes(b"a note")
    folders = [{"id": "f-1", "name": "Outgoing"}, {"id": "f-2", "name": "Notes", "parent_id": "f-1"}]
    (case / "matter.json").write_text(json.dumps({"matters": [{"id": "matter-1", "folders": folders}]}))
    mail = {"mailbox": "desk@seat.example", "request": shape.get("first", FIRST), "later": shape.get("later", [])}
    (case / "mail.json").write_text(json.dumps(mail))
    raw: dict = {"case": "a-case", "slot": slot, "class": "control", "as_of": "2031-03-04T17:00:00Z", "key": None}
    raw["expect"] = {s.slot: s for s in held}[slot].expect | shape["expect"]
    if "down" in shape:
        raw["seat_down_from"] = shape["down"]
    saved: list[dict] = []
    says = {"intake": shape.get("intake", WORK), "operator": shape.get("operator"), "lead": shape.get("lead", NOTE)}
    for _ in range(9):
        files = [{"name": "note.txt", "sha256": sha256(b"a note").hexdigest()}]
        raw["stub"] = {"lead_result": None, "files": files, "verdicts": saved, "source": "invented"}
        (case / "case.json").write_text(json.dumps(raw))
        ((line,), _total) = bench(held, tmp_path, How(), only="a-case")
        if line.verdict != "void":
            break
        step, ask_id = line.reason.split(",")[0].split(":")[1:]
        takes = shape.get("lead_takes", 600) if step == "lead" else 5
        saved.append({"ask_id": ask_id, "status": "answered", "answers": [says[step]], "takes_s": takes})
    assert (line.verdict, line.reason) == ("pass", "")
