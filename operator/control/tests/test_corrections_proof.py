"""Whether a kept correction reached the next document, and what is flagged. Every id is invented."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from control.corrections import REPLACED, WITHDRAWN, Scope
from control.corrections import proof as p

TAKEN = datetime(2030, 5, 6, 12, 0, tzinfo=timezone.utc)
DOCUMENT = Scope("p-wren", "packet", "mt-9")


def kept(entry_id: str = "e-1", scope: Scope = Scope("p-wren", "packet"), **more: object) -> p.Kept:
    return p.Kept(**{"entry_id": entry_id, "scope": scope, "created_at": TAKEN - timedelta(minutes=1), **more})  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "scope",
    [
        Scope("p-wren", "packet"),
        Scope(None, "packet"),
        Scope("p-wren", None),
        Scope(None, None),
        Scope("p-wren", "packet", "mt-9"),
    ],
)
def test_an_entry_in_force_for_the_document_and_not_served_holds_it(scope: Scope) -> None:
    assert p.not_served([kept(scope=scope)], DOCUMENT, TAKEN, []) == (p.Hold(p.NOT_SERVED, ("e-1",)),)
    assert p.not_served([kept(scope=scope)], DOCUMENT, TAKEN, ["e-1"]) == ()


@pytest.mark.parametrize(
    "entry",
    [
        kept(scope=Scope("p-otter", "packet")),
        kept(scope=Scope("p-wren", "memo")),
        kept(scope=Scope(None, None, "mt-2")),
        kept(status=WITHDRAWN),
        kept(status=REPLACED),
        kept(created_at=TAKEN),
        kept(created_at=TAKEN + timedelta(seconds=1)),
    ],
)
def test_an_entry_that_was_not_in_force_for_it_does_not(entry: p.Kept) -> None:
    assert p.not_served([entry], DOCUMENT, TAKEN, []) == ()


def test_a_document_with_no_signer_or_kind_owes_only_what_is_for_everyone() -> None:
    entries = [kept("e-2"), kept("e-1", Scope(None, None)), kept("e-3", Scope(None, "packet"))]
    assert p.not_served(entries, Scope(None, None), TAKEN, []) == (p.Hold(p.NOT_SERVED, ("e-1",)),)


def test_every_missing_entry_is_named() -> None:
    (hold,) = p.not_served([kept("e-3"), kept("e-1"), kept("e-2")], DOCUMENT, TAKEN, ["e-2"])
    assert hold.entry_ids == ("e-1", "e-3")


def test_every_served_line_is_answered() -> None:
    answers = {"a": p.MET, "b": p.BROKEN, "c": p.DOES_NOT_APPLY, "d": p.NOT_VERIFIED, "e": "", "f": "yes"}
    assert p.not_answered("abcd", answers) == ()
    assert p.not_answered("agef", answers) == (p.Hold(p.NOT_ANSWERED, ("e", "f", "g")),)


def doc(**answers: str) -> p.Answered:
    return p.Answered(answers)


NO, YES = p.DOES_NOT_APPLY, p.MET


def test_a_line_that_never_applies_is_flagged_at_n_of_its_own_documents() -> None:
    # The second document was never given line a: outside its scope, so it neither counts nor breaks the run.
    documents = [doc(a=NO, b=NO), doc(b=YES), doc(a=NO, b=NO), doc(a=NO, b=NO)]
    assert p.never_applies(documents, 3) == (p.Flag(p.NEVER_APPLIES, ("a",)),)
    assert [f.entry_ids for f in p.never_applies(documents, 2)] == [("a",), ("b",)]
    assert p.never_applies(documents, 4) == ()


@pytest.mark.parametrize("other", [p.MET, p.BROKEN, p.NOT_VERIFIED])
def test_any_other_answer_ends_the_run(other: str) -> None:
    assert p.never_applies([doc(a=NO), doc(a=NO), doc(a=other)], 2) == ()
    assert p.never_applies([doc(a=other), doc(a=NO), doc(a=NO)], 2) == (p.Flag(p.NEVER_APPLIES, ("a",)),)


def test_n_is_at_least_one() -> None:
    with pytest.raises(ValueError):
        p.never_applies([], 0)


def test_two_lines_that_cannot_both_be_met_are_flagged_once() -> None:
    pairs = (("b", "a"), ("a", "b"), ("c", "b"), ("a", "a"), ("a", "not-served"))
    got = p.conflicts(p.Answered({"a": p.MET, "b": p.BROKEN, "c": p.MET}, pairs))
    assert got == (p.Flag(p.CONFLICT, ("a", "b")), p.Flag(p.CONFLICT, ("b", "c")))
    assert p.conflicts(doc(a=p.MET, b=p.BROKEN)) == ()


def test_a_revision_on_a_point_answered_met_is_flagged() -> None:
    delivered = doc(a=p.MET, b=p.BROKEN, c=p.NOT_VERIFIED, d=p.MET)
    assert p.met_yet_revised(delivered, ["c", "b", "a", "a", "z"]) == (p.Flag(p.MET_YET_REVISED, ("a",)),)
    assert p.met_yet_revised(delivered, []) == ()
