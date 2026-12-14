"""A revision request in plain words, naming no heading, item or quote, is located and changed only there
(revise/located.py). Before: it was held ``revise_not_pinned`` (2026-12-14, a brief's revision with four asks
and no heading). Every document, request, name, figure and citation here is invented.

The shapes: one ask meant throughout (code completes its places), a section softened by topic, a paragraph
added after a topic, several asks in one request (one of them bringing in a quotation from a matter file), a
truly ambiguous request (still held, nothing paid past the locate read), and a change that edits outside the
words located for it (refused, nothing filed).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.documents.revise import changes as ch
from packs.law_ca.documents.revise import located, named, units
from packs.law_ca.tests import revise_support as rs
from packs.law_ca.tests.test_revise_flow import MEMO_SPEC, Ctx, _all_met, _change, _filed, _same_except, _through
from workrunner.api import Done, NeedHelp

BRIEF = "Settlement Brief.docx"
INTRO = "This case arises from a rear-end collision on Elm Road (Ex. 4). Plaintiff seeks a fair settlement."
FACTS_1 = "The defendant was looking at a phone (Ex. 4). Plaintiff was stopped at the light."
FACTS_2 = "Witness Lee saw the impact (Lee Dep. 12:4)."
FACTS_3 = "Timeline: 3/2 crash; 3/3 ER visit; 3/9 MRI."
FAULT = "The defendant is plainly and entirely at fault and has no defense whatsoever."
SPECIALS = "Plaintiff's medical specials total $48,200."
REPORT = 'Officer narrative. "Vehicle 2 struck Vehicle 1 from behind at the light." End of report.'


def _brief() -> bytes:
    p, r, h = rs.para, rs.run, rs._heading
    head = p(r("SUPERIOR COURT OF THE STATE OF CALIFORNIA", rs.BOLD)) + p(r("Case No.: 25CV0311"), p_pr="<w:pPr/>")
    head += p(r("PLAINTIFF'S MEDIATION BRIEF", rs.BOLD))
    body = h("INTRODUCTION") + p(r(INTRO))
    body += h("STATEMENT OF FACTS") + p(r(FACTS_1)) + p(r(FACTS_2)) + p(r(FACTS_3))
    body += h("LIABILITY") + p(r(FAULT))
    body += h("DAMAGES") + p(r(SPECIALS))
    body += h("CONCLUSION") + p(r("Plaintiff asks for a fair settlement."))
    return rs.docx(head + body + p(r("Respectfully submitted,")) + p(r("/s/ Ana Vale")))


def _docs() -> dict[str, Any]:
    return {BRIEF: units.read(_brief())}


def _place(target: str, words: str) -> dict[str, str]:
    return {"file": BRIEF, "target": target, "words": words}


def _located(*asks: dict[str, Any], no_change: tuple[str, ...] = (), unclear: str = "") -> dict[str, Any]:
    return {"asks": list(asks), "no_change": list(no_change), "unclear": unclear}


def _section(data: bytes, target: str) -> str:
    return str(units.read(data).unit(target).parts["whole"])


# ---- through the job -------------------------------------------------------------------------------------------


def test_one_ask_meant_throughout_is_completed_by_code_and_changed_only_there(tmp_path: Path) -> None:
    ask = "Please take out the Ex. 4 cites throughout."
    quote = "Please take out the Ex. 4 cites throughout"
    intro = "This case arises from a rear-end collision on Elm Road. Plaintiff seeks a fair settlement."
    facts = "\n".join(["The defendant was looking at a phone. Plaintiff was stopped at the light.", FACTS_2, FACTS_3])
    runs = {
        # The read found one place; code finds the other unit holding the same words.
        "locate": _located({"quote": quote, "everywhere": True, "places": [_place("section:1", "Ex. 4")]}),
        "propose": {
            "changes": [
                _change(quote, "section:1", "whole", "shorten", intro, file=BRIEF),
                _change(quote, "section:2", "whole", "shorten", facts, file=BRIEF),
            ]
        },
        "check": _all_met,
    }
    before = _brief()
    ctx = Ctx(tmp_path, ask, runs, {BRIEF: before})
    got = _through(ctx, MEMO_SPEC, "mediation_brief")
    assert isinstance(got, Done), got
    after = _filed(ctx, BRIEF)
    _same_except(before, after, {"section:1", "section:2"})
    assert "Ex. 4" not in _section(after, "section:1") + _section(after, "section:2")
    assert "documents.txt" in {r["name"] for r in ctx.work_reads["locate"]}
    assert "asks located here" in ctx.briefs["propose"]
    assert ctx.calls == ["locate", "propose", "check"]


def test_a_place_code_found_throughout_must_be_changed_too(tmp_path: Path) -> None:
    ask = "Please take out the Ex. 4 cites throughout."
    quote = "Please take out the Ex. 4 cites throughout"
    intro = "This case arises from a rear-end collision on Elm Road. Plaintiff seeks a fair settlement."
    runs = {
        "locate": _located({"quote": quote, "everywhere": True, "places": [_place("section:1", "Ex. 4")]}),
        "propose": {"changes": [_change(quote, "section:1", "whole", "shorten", intro, file=BRIEF)]},
    }
    ctx = Ctx(tmp_path, ask, runs, {BRIEF: _brief()})
    held = _through(ctx, MEMO_SPEC, "mediation_brief")
    assert isinstance(held, NeedHelp) and held.stop_code == ch.CHANGE_REFUSED
    assert "section:2" in held.tried and ctx.effects == []


def test_a_section_softened_by_its_topic_is_changed_within_the_words_located(tmp_path: Path) -> None:
    ask = "Can you tone down the part about fault? It reads too strong."
    quote = "Can you tone down the part about fault"
    soft = "The defendant is at fault."
    runs = {
        "locate": _located(
            {
                "quote": quote,
                "places": [_place("section:3", "plainly and entirely at fault and has no defense whatsoever")],
            },
            no_change=("It reads too strong",),
        ),
        "propose": {"changes": [_change(quote, "section:3", "whole", "shorten", soft, file=BRIEF)]},
        "check": _all_met,
    }
    before = _brief()
    ctx = Ctx(tmp_path, ask, runs, {BRIEF: before})
    assert isinstance(_through(ctx, MEMO_SPEC, "mediation_brief"), Done)
    after = _filed(ctx, BRIEF)
    _same_except(before, after, {"section:3"})
    assert _section(after, "section:3") == soft


def test_a_paragraph_added_after_a_topic_goes_right_after_it(tmp_path: Path) -> None:
    ask = "Add a line that defendant offered $75,000 on May 1, right after the medical specials."
    quote = ask.rstrip(".")
    added = SPECIALS + "\nDefendant offered $75,000 on May 1."
    runs = {
        "locate": _located({"quote": quote, "places": [_place("section:4", SPECIALS)]}),
        "propose": {"changes": [_change(quote, "section:4", "whole", "replace", added, file=BRIEF)]},
        "check": _all_met,
    }
    before = _brief()
    ctx = Ctx(tmp_path, ask, runs, {BRIEF: before})
    assert isinstance(_through(ctx, MEMO_SPEC, "mediation_brief"), Done)
    after = _filed(ctx, BRIEF)
    _same_except(before, after, {"section:4"})
    assert _section(after, "section:4") == added


def test_four_asks_in_one_request_each_located_and_changed_with_a_quotation_from_the_file(tmp_path: Path) -> None:
    """The 2026-12-14 shape: a category removed throughout, one element rewritten as narrative, two figures put
    into one section (named by its heading, which code pins and the read must locate too), and a class of
    citations replaced by a quotation of a matter file the change cites."""
    a1 = "Please take out the Ex. 4 cites throughout"
    a2 = "Rewrite the timeline as a narrative"
    a3 = "Add the $12,500 wage loss and the $30,000 future care figures to the damages section"
    a4 = "Drop the deposition cites and quote the police report instead"
    ask = f"{a1}. {a2}. {a3}. {a4}. Thanks!"
    facts = "\n".join(
        [
            "The defendant was looking at a phone. Plaintiff was stopped at the light.",
            'Witness Lee saw the impact. The police report states: "Vehicle 2 struck Vehicle 1 from behind at the light."',
            "The crash happened on 3/2; Plaintiff went to the ER on 3/3 and had an MRI on 3/9.",
        ]
    )
    damages = SPECIALS + " Plaintiff also claims $12,500 in wage loss and $30,000 in future care."
    intro = "This case arises from a rear-end collision on Elm Road. Plaintiff seeks a fair settlement."
    runs = {
        "locate": _located(
            {"quote": a1, "everywhere": True, "places": [_place("section:1", "Ex. 4")]},
            {"quote": a2, "places": [_place("section:2", FACTS_3)]},
            {"quote": a3, "places": [_place("section:4", SPECIALS)]},
            {"quote": a4, "places": [_place("section:2", "(Lee Dep. 12:4)")]},
            no_change=("Thanks",),
        ),
        "propose": {
            "changes": [
                _change(a1, "section:1", "whole", "shorten", intro, file=BRIEF),
                _change(a4, "section:2", "whole", "replace", facts, file=BRIEF, cites=["Police Report.txt"]),
                _change(a3, "section:4", "whole", "replace", damages, file=BRIEF),
            ]
        },
        "check": _all_met,
    }
    before = _brief()
    ctx = Ctx(tmp_path, ask, runs, {BRIEF: before})
    (tmp_path / "matter" / "Police Report.txt").write_text(REPORT)
    got = _through(ctx, MEMO_SPEC, "mediation_brief")
    assert isinstance(got, Done), got
    after = _filed(ctx, BRIEF)
    _same_except(before, after, {"section:1", "section:2", "section:4"})
    assert _section(after, "section:2") == facts and _section(after, "section:4") == damages
    # The one change to the facts makes three asks; its check reads all three of them.
    assert all(q in ctx.briefs["check"] for q in (a1, a2, a4))


def test_a_quotation_no_matter_file_holds_is_never_filed(tmp_path: Path) -> None:
    """New content comes from the matter's files or the request: an invented quotation fails code's check."""
    a4 = "Drop the deposition cites and quote the police report instead"
    ask = f"{a4}."
    made_up = "\n".join(
        [FACTS_1, 'Witness Lee saw the impact. The report says: "Vehicle 2 ran the red light at speed."', FACTS_3]
    )
    change = _change(a4, "section:2", "whole", "replace", made_up, file=BRIEF, cites=["Police Report.txt"])
    runs = {
        "locate": _located({"quote": a4, "places": [_place("section:2", "(Lee Dep. 12:4)")]}),
        "propose": {"changes": [change]},
        "check": _all_met,
        "repropose": {"changes": [change]},
        "recheck": _all_met,
    }
    ctx = Ctx(tmp_path, ask, runs, {BRIEF: _brief()})
    (tmp_path / "matter" / "Police Report.txt").write_text(REPORT)
    held = _through(ctx, MEMO_SPEC, "mediation_brief")
    assert isinstance(held, NeedHelp) and held.stop_code == ch.CHECK_FAILED and ctx.effects == []


def test_a_truly_ambiguous_request_is_still_held_and_asks_the_firm_nothing(tmp_path: Path) -> None:
    ask = "Please fix the part we talked about."
    runs = {"locate": _located(unclear="The request does not say which part; the brief has five sections.")}
    ctx = Ctx(tmp_path, ask, runs, {BRIEF: _brief()})
    held = _through(ctx, MEMO_SPEC, "mediation_brief")
    assert isinstance(held, NeedHelp) and held.stop_code == named.NOT_PINNED
    assert ctx.calls == ["locate"] and ctx.effects == []


def test_a_change_that_edits_outside_its_located_words_is_refused_and_nothing_is_filed(tmp_path: Path) -> None:
    ask = "Can you tone down the part about fault?"
    quote = "Can you tone down the part about fault"
    runs = {
        "locate": _located(
            {
                "quote": quote,
                "places": [_place("section:3", "plainly and entirely at fault and has no defense whatsoever")],
            }
        ),
        # "The defendant" stands outside the located words: changing it is more than the request asked.
        "propose": {"changes": [_change(quote, "section:3", "whole", "shorten", "Defendant is at fault.", file=BRIEF)]},
    }
    ctx = Ctx(tmp_path, ask, runs, {BRIEF: _brief()})
    held = _through(ctx, MEMO_SPEC, "mediation_brief")
    assert isinstance(held, NeedHelp) and held.stop_code == ch.CHANGE_REFUSED
    assert "before the located" in held.tried and ctx.effects == [] and "check" not in ctx.calls


# ---- code's checks by themselves ------------------------------------------------------------------------------


def test_a_request_code_can_pin_on_numbered_items_is_never_located() -> None:
    docs = {"r.docx": units.read(rs.responses())}
    locate, pinned, stop = located.wanted("Shorten the objections to 2.", docs)
    assert not locate and stop is None and {t.unit for t in pinned} == {"item:2"}


def test_a_request_in_plain_words_is_located() -> None:
    locate, pinned, stop = located.wanted("Tone down the part about fault.", _docs())
    assert locate and pinned == [] and stop is not None and stop.code == named.NOT_PINNED


def test_a_formatting_request_is_never_located() -> None:
    locate, _pinned, _stop = located.wanted("Make it double spaced and tone it down.", _docs())
    assert not locate


@pytest.mark.parametrize(
    "raw,why",
    [
        (_located({"quote": "tone it way down", "places": [_place("section:3", "plainly")]}), "not the request's"),
        (_located({"quote": "tone down the part about fault", "places": [_place("section:3", "gently")]}), "own words"),
        (
            _located({"quote": "tone down the part about fault", "places": [_place("caption:court", "SUPERIOR")]}),
            "no section",
        ),
        (_located({"quote": "tone down the part", "places": [_place("section:3", "plainly")]}), "in no ask"),
        (_located({"quote": "tone down the part about fault", "places": []}), "located nowhere"),
        ({"asks": []}, "no"),
    ],
)
def test_the_locate_reads_answer_is_checked_by_code(raw: dict[str, Any], why: str) -> None:
    with pytest.raises(located.Unlocated, match=why):
        located.parse(raw, "Please tone down the part about fault.", _docs())


def test_an_ask_meant_throughout_gains_every_unit_with_the_same_words() -> None:
    raw = _located({"quote": "take out Ex. 4 everywhere", "everywhere": True, "places": [_place("section:1", "Ex. 4")]})
    asks = located.parse(raw, "take out Ex. 4 everywhere", _docs())
    assert [t.unit for t in located.targets(asks)] == ["section:1", "section:2"]


@pytest.mark.parametrize(
    "after,ok",
    [
        ("The defendant is at fault.", True),
        ("The defendant is at fault, as the record shows.", True),
        ("Defendant is at fault.", False),  # before the located words
        ("The plaintiff is at fault.", False),  # a word before the located ones changed
    ],
)
def test_untouched_text_stays_identical(after: str, ok: bool) -> None:
    before = FAULT
    where = located.spans(before, ["plainly and entirely at fault and has no defense whatsoever"])
    assert (located.outside(before, after, where) == "") is ok


def test_text_between_two_located_places_stays_identical() -> None:
    before = "Alpha one (Ex. 4). Bravo two stays. Charlie three (Ex. 4)."
    where = located.spans(before, ["Ex. 4"])
    assert len(where) == 2
    assert located.outside(before, "Alpha one. Bravo two stays. Charlie three.", where) == ""
    assert located.outside(before, "Alpha one. Bravo two changed. Charlie three.", where) != ""
