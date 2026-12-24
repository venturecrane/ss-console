"""Acts on the matter's own files, and its files sent with a reply: each done once. All invented."""

from __future__ import annotations

from hashlib import sha256
from pathlib import Path
from typing import Any

import pytest

from control.coordinator import read
from control.ports import FILES_REFUSED, OPERATOR_ANSWERED, PortFailed
from control.tests.world import MATTER, Killed, World

OLD = b"an old lamp list"
SHA = sha256(OLD).hexdigest()


@pytest.fixture
def held(tmp_path: Path) -> tuple[World, dict[str, Any], str]:
    """A request the workspace has, and a file that was on the matter before it."""
    w, file_id = World(tmp_path), "old-1"
    w.practice.put(MATTER, file_id, "f-1", "lamps.pdf", OLD)
    taken = w.take(w.email("m-1"))
    assert w.control.matter(taken["request_id"], taken["token"], MATTER)["ok"]
    return w, taken, file_id


def act(w: World, taken: dict[str, Any], **one: Any) -> dict[str, Any]:
    return w.control.act(taken["request_id"], taken["token"], one, [1])


def test_a_file_is_moved_once_however_often_it_is_asked(held: Any) -> None:
    w, taken, file_id = held
    move = {"do": "move_file", "file_id": file_id, "sha256": SHA, "to": "f-2"}
    assert [act(w, taken, **move)["target_id"] for _ in range(3)] == [file_id] * 3
    assert w.practice.moves == 1 and w.practice.read_back(file_id).folder_id == "f-2"


@pytest.mark.parametrize("where", ["move_file", "moved"])
def test_the_seat_going_down_in_a_move_moves_it_once(held: Any, where: str) -> None:
    w, taken, file_id = held
    move = {"do": "move_file", "file_id": file_id, "sha256": SHA, "to": "f-2"}
    w.practice.fail[where] = Killed()
    with pytest.raises(Killed):
        act(w, taken, **move)
    w.restart()
    assert act(w, taken, **move)["ok"]
    assert w.practice.moves == 1 and w.practice.read_back(file_id).folder_id == "f-2"


def test_a_folder_is_made_once_and_one_that_is_there_is_used(held: Any) -> None:
    w, taken, _file = held
    make = {"do": "make_folder", "parent_id": "f-1", "to": "Ledgers"}
    first = act(w, taken, **make)["target_id"]
    w.restart()
    assert act(w, taken, **make)["target_id"] == first
    assert act(w, taken, do="make_folder", parent_id="f-1", to="notes")["target_id"] == "f-2"
    assert [f.name for f in w.practice.folders(MATTER)].count("Ledgers") == 1


@pytest.mark.parametrize(
    ("over", "code"),
    [
        ({"sha256": "0" * 64}, "act_file_changed"),
        ({"file_id": "none"}, "act_file_gone"),
        ({"to": "none"}, "act_folder_gone"),
        ({"do": "rename_file"}, "rename_not_available"),
        ({"do": "burn"}, "act_unknown"),
        ({"to": 3}, "act_unknown"),
    ],
)
def test_what_cannot_be_done_is_said_by_its_code_and_nothing_is_touched(held: Any, over: Any, code: str) -> None:
    w, taken, file_id = held
    got = act(w, taken, **{"do": "move_file", "file_id": file_id, "sha256": SHA, "to": "f-2", **over})
    assert got["error"] == code and w.practice.moves == 0


def test_work_that_was_begun_on_the_firms_files_is_not_given_back_to_the_older_path(held: Any) -> None:
    w, taken, file_id = held
    act(w, taken, do="move_file", file_id=file_id, sha256=SHA, to="f-2")
    assert taken["request_id"] in w.control.release()["kept"]


def test_a_file_of_the_matters_goes_with_the_reply(held: Any) -> None:
    w, taken, file_id = held
    sends = [{"file_id": file_id, "sha256": SHA}]
    assert w.give(taken, None, reply_text="Here it is.", sends=sends)["ok"]
    w.control.advance()
    [reply] = w.mail.sent
    assert [(f.name, f.sha256) for f in reply.files] == [("lamps.pdf", SHA)]
    assert w.why(taken["request_id"]) == "delivered" and w.practice.uploads == 0


def test_a_file_that_changed_is_not_sent(held: Any) -> None:
    w, taken, file_id = held
    got = w.give(taken, None, reply_text="Here it is.", sends=[{"file_id": file_id, "sha256": "0" * 64}])
    assert got["error"] == "act_file_changed" and not w.mail.sent


def test_files_that_may_not_go_send_the_work_back_once_and_no_reply_goes(held: Any) -> None:
    w, taken, file_id = held
    assert w.give(taken, None, reply_text="Here it is.", sends=[{"file_id": file_id, "sha256": SHA}])["ok"]
    w.mail.fail = PortFailed(FILES_REFUSED)
    w.control.advance()
    w.mail.fail = None
    assert not w.mail.sent and w.state(taken["request_id"]) == "offered"
    again = w.take(taken["request_id"])
    assert FILES_REFUSED in again["refused_before"]
    assert w.give(again, None, reply_text="It is in Outgoing.")["ok"]
    w.control.advance()
    assert [r.text for r in w.mail.sent] == ["It is in Outgoing."]


def test_the_operators_own_answer_is_told_to_the_work_and_stops_the_reply_only_once(held: Any) -> None:
    w, taken, _file = held
    assert w.give(taken, None, reply_text="It is blue.")["ok"]
    w.mail.fail = PortFailed(OPERATOR_ANSWERED)
    w.control.advance()
    w.mail.fail = None
    assert not w.mail.sent and w.state(taken["request_id"]) == "offered"
    again = w.take(taken["request_id"])
    assert "answered_elsewhere" in again["refused_before"]
    assert w.give(again, None, reply_text="It is blue, and square.")["ok"]
    w.control.advance()
    assert [(r.text, r.also) for r in w.mail.sent] == [("It is blue, and square.", True)]
    assert [r.state for r in read.requests(w.store)] == ["closed"]
