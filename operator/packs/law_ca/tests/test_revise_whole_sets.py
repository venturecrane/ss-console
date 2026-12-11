"""A correction of whole filed sets (2026-12-08): an attorney asked to "correct all RFP, RFA and SROG to reflect
who was actually driving", and the request held as naming nothing code could read. Revising a filed paper to say
what the attorney asked is the normal case. Every item of each named set is a target the agent may change; it
changes those the correction touches, in the item's own words, and code admits only those, proves nothing else
moved and the numbering stayed, and confirms the driver's name from the matter file the change cites.

Every party, matter and file here is invented.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.documents.revise import changes as ch
from packs.law_ca.documents.revise import named, units
from packs.law_ca.tests.test_revise_flow import SPEC, Ctx, _all_met, _change, _filed, _same_except, _set_doc, _through
from workrunner.api import Done, NeedHelp

SROG = "Special Interrogatories Set One.docx"
RFP = "Requests for Production Set One.docx"
RFA = "Requests for Admission Set One.docx"
ASK = "Please correct all RFP, RFA and SROG to reflect who was actually driving."
QUOTE = "correct all RFP, RFA and SROG to reflect who was actually driving"
REPORT = "101 Police Report.txt"


def _sets() -> dict[str, bytes]:
    return {
        SROG: _set_doc("PLAINTIFF'S SPECIAL INTERROGATORIES, SET ONE", "SPECIAL INTERROGATORY", 3),
        RFP: _set_doc("PLAINTIFF'S REQUESTS FOR PRODUCTION, SET ONE", "REQUEST FOR PRODUCTION", 3),
        RFA: _set_doc("PLAINTIFF'S REQUESTS FOR ADMISSION, SET ONE", "REQUEST FOR ADMISSION", 3),
    }


def _ctx(tmp: Path, changes: list[dict[str, Any]], ask: str = ASK) -> Ctx:
    ctx = Ctx(tmp, ask, {"propose": {"changes": changes}, "check": _all_met}, _sets())
    (tmp / "matter" / REPORT).write_text("Driver of vehicle 1: Dana Roe. Passenger: Lee Park.\n")
    return ctx


def test_a_correction_of_whole_sets_pins_every_item_of_each_as_one_it_may_change() -> None:
    docs = {name: units.read(data) for name, data in _sets().items()}
    got = named.pin(ASK, docs)
    assert {(t.file, t.unit) for t in got} == {(f, f"item:{n}") for f in (SROG, RFP, RFA) for n in (1, 2, 3)}
    assert all(t.may_keep for t in got)
    # Only the sets it names: the special interrogatories alone.
    only = named.pin("Correct the special interrogatories to say Dana Roe was driving.", docs)
    assert {t.file for t in only} == {SROG}
    # Anything narrower is pinned as before, never widened to the whole set.
    narrow = named.pin("Correct SROG 2 to say Dana Roe was driving.", docs)
    assert [(t.file, t.unit, t.may_keep) for t in narrow] == [(SROG, "item:2", False)]


def test_the_items_the_correction_touches_are_rewritten_and_every_other_stays_as_filed(tmp_path: Path) -> None:
    changes = [
        _change(QUOTE, "item:2", "whole", "replace", "State all facts showing that Dana Roe was driving.", file=SROG,
                cites=[REPORT]),
        _change(QUOTE, "item:1", "whole", "replace", "Admit that Dana Roe was driving.", file=RFA, cites=[REPORT]),
    ]  # fmt: skip
    ctx = _ctx(tmp_path, changes)
    assert isinstance(_through(ctx, SPEC, "discovery_set"), Done), ctx.saved
    assert "Change only the items whose words the correction touches" in " ".join(ctx.briefs["propose"].split())
    filed = {p["name"]: p for p in ctx.effects}
    assert set(filed) == {SROG, RFA} and filed[SROG]["revises"] == SROG  # the RFP set was not touched
    srog = units.read(_filed(ctx, SROG))
    assert [u.id for u in srog.items()] == ["item:1", "item:2", "item:3"]  # the numbering stays
    assert srog.unit("item:2").parts["whole"].endswith("State all facts showing that Dana Roe was driving.")
    _same_except(_sets()[SROG], _filed(ctx, SROG), {"item:2"})
    _same_except(_sets()[RFA], _filed(ctx, RFA), {"item:1"})


@pytest.mark.parametrize(
    "change,why",
    [
        # A name no matter file the change cites states: the driver is never guessed.
        (
            _change(
                QUOTE,
                "item:2",
                "whole",
                "replace",
                "State all facts showing that Pat Vale was driving.",
                file=SROG,
                cites=[REPORT],
            ),
            "'Pat'",
        ),  # fmt: skip
        # A set the request did not name.
        (
            _change(
                "correct the special interrogatories",
                "item:1",
                "whole",
                "replace",
                "Admit that Dana Roe was driving.",
                file=RFA,
                cites=[REPORT],
            ),
            "not what its quote names",
        ),  # fmt: skip
    ],
)
def test_a_correction_that_states_what_no_cited_file_does_or_leaves_the_named_sets_is_held(
    tmp_path: Path, change: dict[str, Any], why: str
) -> None:
    ask = ASK if change["file"] == SROG else "Please correct the special interrogatories to say who was driving."
    ctx = Ctx(tmp_path, ask, {"propose": {"changes": [change]}, "check": _all_met, "repropose": {"changes": [change]},
                              "recheck": _all_met}, _sets())  # fmt: skip
    (tmp_path / "matter" / REPORT).write_text("Driver of vehicle 1: Dana Roe. Passenger: Lee Park.\n")
    held = _through(ctx, SPEC, "discovery_set")
    assert isinstance(held, NeedHelp) and held.stop_code in (ch.CHANGE_REFUSED, ch.CHECK_FAILED), held
    assert why in held.tried and ctx.effects == []


def test_a_reply_that_changes_no_item_holds(tmp_path: Path) -> None:
    ctx = _ctx(tmp_path, [])
    held = _through(ctx, SPEC, "discovery_set")
    assert isinstance(held, NeedHelp) and held.stop_code == ch.CHANGE_REFUSED and ctx.effects == []


def test_a_request_for_corrections_to_whole_sets_pins_them_as_a_correction_does() -> None:
    docs = {name: units.read(data) for name, data in _sets().items()}
    got = named.pin("Please make corrections to the special interrogatories: Dana Roe was driving.", docs)
    assert {t.file for t in got} == {SROG} and all(t.may_keep for t in got)


@pytest.mark.parametrize(
    "ask",
    [
        "Some are not double spaced where required and the headings are not underlined as required.",
        "Please fix the formatting of the requests for production.",
        "Correct SROG 2 to say Dana Roe was driving, and the line spacing is wrong throughout.",
    ],
)
def test_a_request_about_spacing_or_underlining_is_held_before_any_paid_run(ask: str) -> None:
    """A revision changes words in the firm's formatting and proves it did not move: it cannot make a change of
    formatting, so such a request is held for SMD before anything is paid, never dropped beside a words change."""
    docs = {name: units.read(data) for name, data in _sets().items()}
    with pytest.raises(named.Unpinned) as held:
        named.pin(ask, docs)
    assert held.value.code == named.NOT_PINNED and "formatting" in held.value.why
