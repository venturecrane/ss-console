"""A lasting instruction about documents the Standards have no kind for, from the Worker's hand-back to the seat: asked
once the reply has gone, never lost when the finish is stopped, and SMD's when it is not kept. Every value is invented."""

from __future__ import annotations

import itertools
import json
from pathlib import Path
from typing import Any

import pytest

from eight import finish
from eight.tests.plumbing.fake_seat import FakeSeat, Killed, killed_everywhere
from eight.tests.stand import Stand
from eight.tests.stand import stand as own
from workrunner_adapters import result_preferences

__all__ = ["own"]  # the fixture
RULE, WHICH = "Open each one with a short summary of the boat.", "salvage claims and their amendments"
MEMO = {"quote": "No Latin.", "kind": "memo"}
real_prefer = FakeSeat._op_handover_prefer


@pytest.fixture(autouse=True)
def kept_once(monkeypatch: pytest.MonkeyPatch) -> None:
    """The seat keeps one rule however often it is asked for it (workspace_broker/preference_as_said.py)."""

    def prefer(self: FakeSeat, **asked: Any) -> dict[str, Any]:
        if any(all(kept[k] == v for k, v in asked.items() if k != "owed_id") for kept in self.preferences):
            return {"ok": True, "accepted": True, "already_recorded": True}
        return real_prefer(self, **asked)

    monkeypatch.setattr(FakeSeat, "_op_handover_prefer", prefer)


def prefers(own: Stand, *listed: dict[str, Any]) -> None:
    """A new document, and the rules listed with it, every one named right by the Checker."""
    listed = listed or ({"quote": RULE, "kind": WHICH},)
    file = {"folder_name": "Work"}
    own.does["worker"] = lambda: own.back(
        "new_document", "It is there.", {"path": own.work(), **file}, preferences=[*listed]
    )
    right = ", ".join(str(n + 1) for n in range(len(listed)))
    own.does["checker"] = lambda: f"PREFERENCES RIGHT: {right}\nVERDICT: RIGHT"


def lost(own: Stand) -> list[tuple[int, str]]:
    """The ones SMD is told of."""
    at = own.row_home / "preferences-dropped.json"
    return [(p["answer"], p["code"]) for p in json.loads(at.read_text())] if at.exists() else []


def test_a_rule_is_given_to_the_seat_in_the_words_for_which_once_the_reply_has_gone(own: Stand) -> None:
    prefers(own)
    assert own.go() == "filed" and [p["kind"] for p in own.seat.preferences] == [WHICH] and lost(own) == []
    ops = [c.op for c in own.seat.calls]
    assert ops.index("send_file") < ops.index("handover_deliver") < ops.index("handover_prefer")


def test_a_rule_for_this_matter_alone_is_never_given_to_the_seat(own: Stand) -> None:
    """One for a kind of the Standards is asked for as it always was, whatever else the entry says."""
    alone = {"quote": "Call it the vessel.", "kind": WHICH, "one_matter": True}
    prefers(own, {"quote": RULE, "kind": WHICH}, alone, {**MEMO, "one_matter": True})
    assert own.go() == "filed" and [p["quote"] for p in own.seat.preferences] == [RULE, MEMO["quote"]]
    assert lost(own) == [(2, "not_kept")]


@pytest.mark.parametrize("refused", [1, 2])
@pytest.mark.parametrize(
    "other", [{"quote": RULE, "kind": "every pleading"}, {"quote": RULE, "kind": WHICH, "about": "layout"}]
)
def test_one_sentence_listed_twice_tells_smd_of_the_one_refused(
    own: Stand, refused: int, other: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """For two sets of documents, or once for its wording and once for its layout. FALSIFIER: marked by its sentence
    and its documents, the layout refused was hidden behind the wording kept."""
    both = [{"quote": RULE, "kind": WHICH}, other]
    prefers(own, *both)
    no = {"about": "wording", **both[refused - 1]}

    def prefer(_seat: FakeSeat, **asked: Any) -> dict[str, Any]:
        return {"ok": True, "accepted": any(asked[k] != no[k] for k in no)}

    monkeypatch.setattr(FakeSeat, "_op_handover_prefer", prefer)
    assert own.go() == "filed" and lost(own) == [(refused, "not_kept")]
    assert len(result_preferences.listed(own.row_home.parent)) == 2, "the one line, and the line that ends the list"


@pytest.mark.parametrize("op", ["handover_prefer", "firm_files"])
def test_a_seat_that_never_answers_about_a_rule_delays_nothing_and_smd_hears(
    own: Stand, op: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    prefers(own)
    real, before = getattr(finish.ops, op), list[int]()

    def silent(seat: Any, **asked: Any) -> dict[str, Any]:
        if not own.replies():
            return real(seat, **asked)
        before.append(len(own.replies()))
        return {"ok": False, "error": "seat_unreachable"}

    monkeypatch.setattr(finish.ops, op, silent)
    assert own.go() == "filed" and own.replies() == ["It is there."] and own.sent() == ["send_file"]
    assert before == [1] and lost(own) == [(1, "not_kept")]


@pytest.mark.parametrize("given", [RULE, {"quote": RULE, "kind": WHICH}, [RULE, 7, {"kind": WHICH}, {"quote": RULE}]])
def test_an_entry_that_is_not_as_asked_for_never_holds_the_delivery(own: Stand, given: Any) -> None:
    prefers(own)
    file = {"folder_name": "Work"}
    own.does["worker"] = lambda: own.back(
        "new_document", "It is there.", {"path": own.work(), **file}, preferences=given
    )
    assert own.go() == "filed" and own.replies() == ["It is there."]
    assert len(own.seat.preferences) == isinstance(given, dict)


@pytest.mark.parametrize("op", ["firm_files", "handover_prefer"])
@pytest.mark.parametrize(
    "listed", [[{"quote": RULE, "kind": WHICH}], [{"quote": RULE, "kind": WHICH}, {"quote": "Sign last.", "kind": "x"}]]
)
def test_a_rule_the_stop_came_before_is_kept_by_the_next_start(
    own: Stand, op: str, listed: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    """FALSIFIER: stopped after the reply was marked and before the seat was asked, the next start called the request
    done, and the rule was on nobody's list."""
    prefers(own, *listed)
    real = getattr(finish.ops, op)

    def stopped(seat: Any, **asked: Any) -> dict[str, Any]:
        if (own.row_home / "delivered.json").exists():
            raise Killed
        return real(seat, **asked)

    with monkeypatch.context() as until:
        until.setattr(finish.ops, op, stopped)
        with pytest.raises(Killed):
            own.go()
    noted = [(n + 1, "seat_unanswered") for n in range(len(listed))]
    assert own.seat.preferences == [] and lost(own) == noted, "SMD hears of it if no start comes"
    assert own.go() == "filed" and own.replies() == ["It is there."]
    assert [p["quote"] for p in own.seat.preferences] == [p["quote"] for p in listed] and lost(own) == []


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
        assert not done or stand.seat.preferences or lost(stand), "kept, or on SMD's list"

    assert killed_everywhere(make, lambda stand: stand.go(), lambda stand: stand.seat, check) > 40


def test_a_start_after_a_whole_finish_asks_nothing_again(own: Stand) -> None:
    prefers(own, {"quote": RULE, "kind": WHICH, "one_matter": True}, MEMO)
    assert own.go() == "filed"
    calls = len(own.seat.calls)
    finish.Route(own.rec, own.seat).preferences()
    assert len(own.seat.calls) == calls and lost(own) == [(1, "not_kept")]
