"""What the Coordinator does with every ending ``reply.finish`` can give: none is dropped, and one it has never heard of
is SMD's. The endings are given to it here in ``finish``'s place; everything after them is real."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from eight.plumbing import reply
from eight.tests.stand import NO_CHANGE, Stand

#: How an ending starts -> what is done with it; each is tested below.
DONE, FIX, WAIT, READ, ELSEWHERE, SMD = "done", "fix", "wait", "read", "elsewhere", "smd"
ACTIONS = {
    "delivered": DONE,
    "already_delivered": DONE,
    "refused": FIX,
    "not_yet": WAIT,
    "new_email": READ,
    "answered_meanwhile": READ,
    "elsewhere": ELSEWHERE,
    "for_smd": SMD,
}
CHECKED = ["lead", "worker", "checker"]


@pytest.fixture
def s(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Stand:
    return Stand(tmp_path, monkeypatch)


def ends(s: Stand, monkeypatch: pytest.MonkeyPatch, *codes: str) -> tuple[str, int]:
    """How the request ended when ``finish`` gave ``codes``, the last for good, and how often it was asked."""
    asked: list[str] = []

    def finish(*_a: object, **_k: object) -> str:
        asked.append(codes[min(len(asked), len(codes) - 1)])
        return asked[-1]

    monkeypatch.setattr(reply, "finish", finish)
    s.says["lead again"] = NO_CHANGE
    return s.go(), len(asked)


def test_no_ending_starts_with_a_word_that_is_not_listed_here() -> None:
    found: set[str] = set()
    for name in ("check", "reply", "save", "since"):
        text = (Path(reply.__file__).parent / f"{name}.py").read_text()
        found |= set(re.findall(r'(?:Stop\(f?|_again\(home, held, |return f?|": f?)"([a-z_]+)[:"]', text))
    #: What ``end`` answers its caller, not ``finish``; and the word for a wish that was not kept.
    others = {"ended", "not_a_signer"}
    assert found == set(ACTIONS) | others, "an ending of a new kind: say here what is done with it, and test it"


@pytest.mark.parametrize("code", ["delivered", "already_delivered"])
def test_done_is_filed(s: Stand, monkeypatch: pytest.MonkeyPatch, code: str) -> None:
    assert ends(s, monkeypatch, code) == ("filed", 1) and s.smd() == [] and s.place.open_rows() == []


def test_refused_is_the_workers_once(s: Stand, monkeypatch: pytest.MonkeyPatch) -> None:
    assert ends(s, monkeypatch, "refused:base_not_live:1", "delivered") == ("filed", 2)
    assert s.steps() == [*CHECKED, "fix refused", "confirm refused"] and s.smd() == []


def test_not_yet_is_asked_again_and_then_the_supervisors(s: Stand, monkeypatch: pytest.MonkeyPatch) -> None:
    assert ends(s, monkeypatch, "not_yet:anything", "delivered") == ("filed", 2)


def test_not_yet_for_ever_leaves_the_request_open_for_the_supervisor(s: Stand, monkeypatch) -> None:
    how, asked = ends(s, monkeypatch, "not_yet:anything")
    assert how == "stopped:anything" and asked > 10 and s.place.open_rows() and s.smd() == []


@pytest.mark.parametrize("code", ["new_email", "new_email:saved", "answered_meanwhile", "answered_meanwhile:saved"])
def test_what_was_written_since_is_the_leads(s: Stand, monkeypatch: pytest.MonkeyPatch, code: str) -> None:
    assert ends(s, monkeypatch, code, "delivered") == ("filed", 2)
    assert s.steps() == [*CHECKED, "lead again"] and s.smd() == []


def test_a_request_that_is_not_ours_any_more_is_left_alone(s: Stand, monkeypatch: pytest.MonkeyPatch) -> None:
    assert ends(s, monkeypatch, "elsewhere:not_here") == ("closed:elsewhere", 1)
    assert s.smd() == [] and s.place.open_rows() == []


@pytest.mark.parametrize(
    ("code", "told"),
    [
        ("for_smd:folder_gone:ended", "folder_gone"),
        ("elsewhere:begun_by_the_old_code", "begun_by_the_old_code"),  # nobody else has it
        ("refused:base_not_live:1", "refused:base_not_live:1"),  # again, after the one fix
        ("refused:never_heard_of", "refused:never_heard_of"),
        ("refused:base_not_live:1,never_heard_of", "refused:base_not_live:1,never_heard_of"),
        ("never_heard_of", "never_heard_of"),
        ("never_heard_of:saved", "never_heard_of:saved"),
        ("ended", "ended"),
        ("", "no_ending"),
    ],
)
def test_everything_else_is_smds_and_said_once(s: Stand, monkeypatch: pytest.MonkeyPatch, code: str, told: str) -> None:
    assert ends(s, monkeypatch, code)[0] == f"person:{told}"
    (said,) = s.smd()
    assert f"Ending: {told}\n" in said and s.place.open_rows() == []
    assert [c.op for c in s.seat.calls if c.landed].count("handover_end") == 1
