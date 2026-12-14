"""A located ask may take a whole paragraph out (revise/located.py, apply.py ``remove_unit``, prove.py).

Before: an ask meant throughout whose words filled one paragraph could only empty it, which no change kind
does, so the hand revision (2026-12-14, a brief's "remove this category throughout": 38 paragraphs to 37) was
one the job could not make. Now a paragraph unit whose every word is located is removed whole; a paragraph
inside a section goes with its break; everything outside the located words stays as it was (code's check over
the remaining units, prove.py's over the file). Every document, request and figure here is invented.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from packs.law_ca.documents.revise import changes as ch
from packs.law_ca.documents.revise import located, units
from packs.law_ca.tests import revise_support as rs
from packs.law_ca.tests.test_revise_flow import MEMO_SPEC, Ctx, _all_met, _change, _filed, _through
from packs.law_ca.tests.test_revise_located import BRIEF, FACTS_1, FACTS_3, _brief, _located, _place, _section
from workrunner.api import Done, NeedHelp

MEMO = "Settlement Memo.docx"
LINES = (
    "The collision happened on Oak Lane at dusk (Ex. 4).",
    "Plaintiff was treated the same evening.",
    "See Ex. 4.",
    "Plaintiff returned to work after six weeks.",
    "The defense has not responded to the last letter.",
)
ASK = "Please remove the Ex. 4 references throughout."
QUOTE = ASK.rstrip(".")
OAK = "The collision happened on Oak Lane at dusk."


def _memo() -> bytes:
    return rs.docx("".join(rs.para(rs.run(line)) for line in LINES) + rs.para(rs.run("/s/ Ana Vale")))


def _texts(data: bytes) -> list[str]:
    return [str(u.parts["whole"]) for u in units.read(data).units if u.kind == "paragraph"]


def _throughout(*more: str) -> dict[str, Any]:
    """The ask located throughout: "Ex. 4" in the first paragraph (code adds every other paragraph holding it),
    and ``more`` words of the third, the one whose every word is a reference."""
    places = [{"file": MEMO, "target": "para:1", "words": "Ex. 4"}]
    places += [{"file": MEMO, "target": "para:3", "words": w} for w in more]
    return _located({"quote": QUOTE, "everywhere": True, "places": places})


def test_a_paragraph_only_partly_located_is_never_removed() -> None:
    """Code's completion locates only "Ex. 4" in the third paragraph; "See" stays outside, so removing the
    paragraph whole is refused: the read must locate the whole paragraph for it to go."""
    docs = {MEMO: units.read(_memo())}
    asks = located.parse(_throughout(), ASK, docs)
    p = ch.parse({"changes": [{"quote": QUOTE, "file": MEMO, "target": "para:3", "kind": "remove_unit"}]})
    one = ch.parse({"changes": [{"quote": QUOTE, "file": MEMO, "target": "para:1", "kind": "shorten", "text": OAK}]})
    with __import__("pytest").raises(ch.Refused, match="before the located ones"):
        located.admit([*one, ch.Proposed(**{**p[0].__dict__, "n": 2})], ASK, docs, asks)


def test_an_ask_throughout_that_fills_one_paragraph_removes_that_paragraph(tmp_path: Path) -> None:
    docs = {MEMO: units.read(_memo())}
    asks = located.parse(_throughout("See Ex. 4."), ASK, docs)
    assert [t.unit for t in located.targets(asks)] == ["para:1", "para:3"]
    runs = {
        "locate": _throughout("See Ex. 4."),
        "propose": {
            "changes": [
                _change(QUOTE, "para:1", "whole", "shorten", OAK, file=MEMO),
                _change(QUOTE, "para:3", "whole", "remove_unit", file=MEMO),
            ]
        },
        "check": _all_met,
    }
    before = _memo()
    ctx = Ctx(tmp_path, ASK, runs, {MEMO: before})
    got = _through(ctx, MEMO_SPEC, "legal_memo")
    assert isinstance(got, Done), got
    after = _filed(ctx, MEMO)
    want = [OAK, LINES[1], LINES[3], LINES[4], "/s/ Ana Vale"]
    assert _texts(after) == want  # one paragraph fewer, every other one as it was
    # The check saw the removed paragraph as gone, and the paragraph after it as it is (its id moved up).
    assert "| See Ex. 4." in ctx.briefs["check"] and "judge the request as a whole" in ctx.briefs["check"]


def test_a_paragraph_is_removed_only_when_every_word_of_it_is_located(tmp_path: Path) -> None:
    ask = "Please take out the line about returning to work."
    quote = ask.rstrip(".")
    loc = _located({"quote": quote, "places": [{"file": MEMO, "target": "para:4", "words": "after six weeks"}]})
    runs = {"locate": loc, "propose": {"changes": [_change(quote, "para:4", "whole", "remove_unit", file=MEMO)]}}
    ctx = Ctx(tmp_path, ask, runs, {MEMO: _memo()})
    held = _through(ctx, MEMO_SPEC, "legal_memo")
    assert isinstance(held, NeedHelp) and held.stop_code == ch.CHANGE_REFUSED and ctx.effects == []


def test_a_paragraph_inside_a_section_goes_with_its_break(tmp_path: Path) -> None:
    ask = "Please drop the witness line from the facts."
    quote = ask.rstrip(".")
    loc = _located({"quote": quote, "places": [_place("section:2", "Witness Lee saw the impact (Lee Dep. 12:4).")]})
    facts = FACTS_1 + "\n" + FACTS_3
    runs = {"locate": loc, "propose": {"changes": [_change(quote, "section:2", "whole", "shorten", facts, file=BRIEF)]}}
    runs["check"] = _all_met
    ctx = Ctx(tmp_path, ask, runs, {BRIEF: _brief()})
    assert isinstance(_through(ctx, MEMO_SPEC, "mediation_brief"), Done)
    assert _section(_filed(ctx, BRIEF), "section:2") == facts


def test_a_removal_is_never_made_on_a_pinned_ask() -> None:
    p = ch.parse({"changes": [{"quote": "fix No. 2", "file": "x.docx", "target": "item:2", "kind": "remove_unit"}]})
    with __import__("pytest").raises(ch.Refused, match="located ask"):
        ch.admit(p, "Please fix No. 2.", {"x.docx": units.read(rs.responses())}, [])


def test_a_removed_unit_that_is_no_paragraph_is_refused() -> None:
    docs = {BRIEF: units.read(_brief())}
    loc = _located(
        {"quote": "drop the conclusion", "places": [_place("section:5", "Plaintiff asks for a fair settlement.")]}
    )
    asks = located.parse(loc, "drop the conclusion", docs)
    p = ch.parse(
        {"changes": [{"quote": "drop the conclusion", "file": BRIEF, "target": "section:5", "kind": "remove_unit"}]}
    )
    with __import__("pytest").raises(ch.Refused, match="only a paragraph"):
        located.admit(p, "drop the conclusion", docs, asks)


def test_a_paragraph_holding_more_than_words_is_never_removed() -> None:
    """A footnote reference in the paragraph would leave its footnote dangling: prove.py refuses the removal."""
    import pytest

    from packs.law_ca.documents.revise import flow, prove
    from packs.law_ca.documents.revise.apply import Change

    noted = rs.para('<w:r><w:footnoteReference w:id="1"/></w:r>', rs.run("See Ex. 4."))
    data = rs.docx("".join(rs.para(rs.run(line)) if n != 2 else noted for n, line in enumerate(LINES)))
    with pytest.raises(prove.Unproven, match="footnoteReference"):
        flow.write_proven(data, [Change("para:3", "whole", "remove_unit")], [])
