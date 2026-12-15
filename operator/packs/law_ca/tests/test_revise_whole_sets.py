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
from packs.law_ca.tests import revise_support as rs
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
        _change(QUOTE, "item:3", "whole", "replace", "Produce all documents showing that Dana Roe was driving.",
                file=RFP, cites=[REPORT]),
    ]  # fmt: skip
    ctx = _ctx(tmp_path, changes)
    assert isinstance(_through(ctx, SPEC, "discovery_set"), Done), ctx.saved
    assert "Change only the items whose words the correction touches" in " ".join(ctx.briefs["propose"].split())
    filed = {p["name"]: p for p in ctx.effects}
    assert set(filed) >= {SROG, RFA, RFP} and filed[SROG]["revises"] == SROG
    # Within each set only the items the correction touches move (every named set has one: coverage.py).
    _same_except(_sets()[RFP], _filed(ctx, RFP), {"item:3"})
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
    # The other two named sets get a sound change each, so the change under test is what is held.
    others = [] if change["file"] != SROG else [
        _change(QUOTE, "item:1", "whole", "replace", "Admit that Dana Roe was driving.", file=RFA, cites=[REPORT]),
        _change(QUOTE, "item:1", "whole", "replace", "Produce the report naming Dana Roe as the driver.", file=RFP,
                cites=[REPORT]),
    ]  # fmt: skip
    ctx = Ctx(tmp_path, ask, {"propose": {"changes": [change, *others]}, "check": _all_met,
                              "repropose": {"changes": [change]}, "recheck": _all_met}, _sets())  # fmt: skip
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


# ---- a party named with the set, every paper, and the paragraphs before item 1 (second design pass, (E)) ----

_DEFS = "DEFINITIONS: YOU and YOUR mean the responding party."
_PARTIES = ("DANA ROE", "ROE HAULING INC")
_KINDS = (
    ("SPECIAL INTERROGATORIES", "SPECIAL INTERROGATORY"),
    ("REQUESTS FOR PRODUCTION", "REQUEST FOR PRODUCTION"),
    ("REQUESTS FOR ADMISSION", "REQUEST FOR ADMISSION"),
)


def _six(*, party_in_name: bool = True) -> dict[str, Any]:
    """Three sets to each of two defendants. The party is in the caption title, and in the file name unless
    ``party_in_name`` is False (the title alone then tells the papers apart)."""
    out: dict[str, Any] = {}
    for i, party in enumerate(_PARTIES):
        for title, label in _KINDS:
            name = f"{title.title()} to {party.title()}, Set One.docx" if party_in_name else f"{title.title()} {i}.docx"
            extra = rs.para(rs.run(_DEFS))
            out[name] = units.read(
                _set_doc(f"PLAINTIFF'S {title} TO DEFENDANT {party}, SET ONE", label, 2, extra=extra)
            )
    return out


def _files(targets: list[Any]) -> set[str]:
    return {t.file for t in targets}


@pytest.mark.parametrize("party_in_name", [True, False])
@pytest.mark.parametrize(
    "ask,party",
    [
        ("Correct the special interrogatories to Dana Roe: he was the owner.", "DANA ROE"),
        ("Please fix the SROGs directed to Roe Hauling so they say it was the employer.", "ROE HAULING INC"),
        ("Revise the special rogs for Dana Roe to reflect that he owned the truck.", "DANA ROE"),
    ],
)
def test_a_party_named_with_the_set_narrows_it_to_that_partys_papers(ask: str, party: str, party_in_name: bool) -> None:
    """Before: both defendants' special interrogatories were pinned. FALSIFIER: drop _for_party."""
    docs = _six(party_in_name=party_in_name)
    (only,) = _files(named.pin(ask, docs))
    title = named._text_of_parts(docs[only].caption("title"))
    assert party in title and "SPECIAL INTERROGATORIES" in title


def test_words_after_the_set_that_name_no_party_narrow_nothing() -> None:
    got = named.pin("Correct the special interrogatories to reflect who was actually driving.", _six())
    assert len(_files(got)) == 2  # both defendants' special interrogatories


@pytest.mark.parametrize(
    "ask",
    [
        "Roe Hauling was the employer, not the owner. Please correct all six papers.",
        "Please correct all of the documents to say Dana Roe owned the truck.",
        "Fix every paper: Lee Park was the driver.",
        "Correct all of the discovery to reflect that.",
    ],
)
def test_every_paper_named_by_what_it_is_pins_every_set(ask: str) -> None:
    """Before: "all six papers" named nothing and was held revise_not_pinned."""
    docs = _six()
    got = named.pin(ask, docs)
    assert _files(got) == set(docs) and all(t.may_keep for t in got)


def test_a_whole_set_correction_also_targets_the_paragraphs_before_item_1() -> None:
    """ "Change the definition of YOU in each set": the definitions sit before item 1. FALSIFIER: drop
    _before_items and no definitions paragraph is a target, so the change is refused."""
    docs = _six()
    got = {
        (t.file, t.unit) for t in named.pin("Change the definition of YOU in each set to the owner of the truck.", docs)
    }
    assert {f for f, _ in got} == set(docs)
    for f, u in docs.items():
        defs = [x.id for x in u.units if x.kind == "paragraph" and _DEFS in x.parts["whole"]]
        assert defs and (f, defs[0]) in got
        assert {(f, "item:1"), (f, "item:2")} <= got
