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


def test_a_paragraph_whose_bookmark_the_document_refers_to_is_never_removed() -> None:
    import pytest

    from packs.law_ca.documents.revise import flow, prove
    from packs.law_ca.documents.revise.apply import Change

    marked = rs.para('<w:bookmarkStart w:id="7" w:name="_Ref4401"/>', rs.run("See Ex. 4."), '<w:bookmarkEnd w:id="7"/>')
    ref = rs.para(
        rs.run("As stated in paragraph "),
        '<w:r><w:instrText xml:space="preserve"> REF _Ref4401 \\h </w:instrText></w:r>',
    )
    lines = [rs.para(rs.run(x)) for x in LINES]
    data = rs.docx("".join(lines[:2]) + marked + "".join(lines[3:]) + ref)
    with pytest.raises(prove.Unproven, match="_Ref4401"):
        flow.write_proven(data, [Change("para:3", "whole", "remove_unit")], [])
    # The same bookmark that nothing refers to goes with its paragraph.
    alone = rs.docx("".join(lines[:2]) + marked + "".join(lines[3:]))
    assert "See Ex. 4." not in str(
        units.read(flow.write_proven(alone, [Change("para:3", "whole", "remove_unit")], [])).xml
    )


# ---- a line taken out keeps every other paragraph in its OWN properties (review of #4647) ------------------

QUOTE_PPR = '<w:pPr><w:ind w:left="1440" w:right="1440"/></w:pPr>'
LIST_PPR = '<w:pPr><w:pStyle w:val="ListParagraph"/><w:numPr><w:ilvl w:val="0"/><w:numId w:val="3"/></w:numPr></w:pPr>'
F1, F2 = "The defendant was looking at a phone.", "See Ex. 4."
F3, F4 = "Officer narrative: the second vehicle struck the first from behind.", "Plaintiff was stopped at the light."
ITEMS = ("ER visit the same night.", "MRI two weeks later.", "Physical therapy for six weeks.")


def _quoted_facts(*paras: str) -> bytes:
    h = rs._heading
    body = h("INTRODUCTION") + rs.para(rs.run("This case arises from a collision.")) + h("STATEMENT OF FACTS")
    body += "".join(paras) + h("CONCLUSION") + rs.para(rs.run("Plaintiff asks for a fair settlement."))
    return rs.docx(body + rs.para(rs.run("Respectfully submitted,")) + rs.para(rs.run("/s/ Ana Vale")))


def _block_quote() -> bytes:
    p, r = rs.para, rs.run
    return _quoted_facts(p(r(F1)), p(r(F2)), p(r(F3), p_pr=QUOTE_PPR), p(r(F4)))


def _treatment() -> bytes:
    p, r = rs.para, rs.run
    return _quoted_facts(p(r(F1)), *(p(r(x), p_pr=LIST_PPR) for x in ITEMS), p(r(F4)))


def _properties(data: bytes) -> dict[str, str]:
    """Each paragraph's words -> its properties, as the written file holds them."""
    from packs.law_ca.wordxml import first, read_xml, spans, text_of

    xml = read_xml(data)
    return {text_of(xml[s.start : s.end]): first(xml[s.start : s.end], "w:pPr") for s in spans(xml, "w:p")}


def _located_line(tmp_path: Path, doc: bytes, words: str, after: list[str]) -> bytes:
    ask = f"Please take out the line {words!r}."
    quote = ask.rstrip(".")
    loc = _located({"quote": quote, "places": [{"file": "Brief.docx", "target": "section:2", "words": words}]})
    change = _change(quote, "section:2", "whole", "shorten", "\n".join(after), file="Brief.docx")
    ctx = Ctx(tmp_path, ask, {"locate": loc, "propose": {"changes": [change]}, "check": _all_met}, {"Brief.docx": doc})
    got = _through(ctx, MEMO_SPEC, "mediation_brief")
    assert isinstance(got, Done), got
    return _filed(ctx, "Brief.docx")


def test_a_line_taken_out_above_a_block_quote_leaves_the_quote_indented(tmp_path: Path) -> None:
    before = _block_quote()
    after = _located_line(tmp_path, before, F2, [F1, F3, F4])
    was, now = _properties(before), _properties(after)
    assert F2 not in now and all(now[t] == was[t] for t in (F1, F3, F4))


def test_a_middle_item_taken_out_of_a_numbered_list_keeps_each_item_numbered(tmp_path: Path) -> None:
    before = _treatment()
    after = _located_line(tmp_path, before, ITEMS[1], [F1, ITEMS[0], ITEMS[2], F4])
    was, now = _properties(before), _properties(after)
    assert ITEMS[1] not in now and all(now[t] == was[t] for t in (F1, ITEMS[0], ITEMS[2], F4))


def _answer_with_list() -> bytes:
    """Responses whose answer to 1 opens with a lead-in, lists three treatments, and closes with a reservation."""
    p, r = rs.para, rs.run
    label = p(r("SPECIAL INTERROGATORY NO. 1:", rs.BOLD), p_pr=rs.LABEL_PPR) + p(r("Describe your treatment."))
    resp = p(r("RESPONSE TO SPECIAL INTERROGATORY NO. 1:", rs.BOLD), p_pr=rs.LABEL_PPR)
    answer = p(r("Responding Party was treated as follows:")) + "".join(p(r(x), p_pr=LIST_PPR) for x in ITEMS)
    answer += p(r("Discovery continues."))
    two = p(r("SPECIAL INTERROGATORY NO. 2:", rs.BOLD), p_pr=rs.LABEL_PPR) + p(r("State your address."))
    two += p(r("RESPONSE TO SPECIAL INTERROGATORY NO. 2:", rs.BOLD), p_pr=rs.LABEL_PPR) + p(r("On file."))
    return rs.docx(label + resp + answer + two + p(r("DATED: December 1, 2026")))


def test_a_pinned_shorten_that_drops_a_list_item_keeps_each_paragraph_its_own(tmp_path: Path) -> None:
    from packs.law_ca.tests.test_revise_flow import DOC, SPEC

    ask = "Please shorten the answer to 1 by dropping the MRI."
    quote = "shorten the answer to 1 by dropping the MRI"
    text = "\n".join(["Responding Party was treated as follows:", ITEMS[0], ITEMS[2], "Discovery continues."])
    runs = {"propose": {"changes": [_change(quote, "item:1", "answer", "shorten", text, file=DOC)]}, "check": _all_met}
    before = _answer_with_list()
    ctx = Ctx(tmp_path, ask, runs, {DOC: before})
    got = _through(ctx, SPEC)
    assert isinstance(got, Done), got
    was, now = _properties(before), _properties(_filed(ctx, DOC))
    assert ITEMS[1] not in now
    assert all(
        now[t] == was[t]
        for t in ("Responding Party was treated as follows:", ITEMS[0], ITEMS[2], "Discovery continues.")
    )


def test_the_proof_fails_a_write_that_shifts_lines_into_their_neighbours(monkeypatch: Any) -> None:
    """The write before this fix (each later line into the paragraph above, the last paragraph dropped) is
    refused by the proof on its own, so a regression in apply.py can never file a shifted document."""
    import pytest

    from packs.law_ca.documents.revise import apply as apply_mod
    from packs.law_ca.documents.revise import flow, prove

    def shifting(xml: str, found: list[Any], plan: Any) -> str:
        lines = [words for _kind, _i, words in plan]  # every written line, poured in from the top
        out = []
        for n, piece in enumerate(found):
            p_xml = xml[piece.span.start : piece.span.end]
            if n < len(lines):
                out.append(apply_mod._edit(p_xml, piece.keep, lines[n]))
            if n + 1 < len(found):
                out.append(xml[piece.span.end : found[n + 1].span.start])
        return "".join(out)

    monkeypatch.setattr(apply_mod, "_rewrite_part", shifting)
    for doc, after in ((_block_quote(), [F1, F3, F4]), (_treatment(), [F1, ITEMS[0], ITEMS[2], F4])):
        change = apply_mod.Change("section:2", "whole", "shorten", "\n".join(after))
        with pytest.raises(prove.Unproven, match="own properties"):
            flow.write_proven(doc, [change], [])


# ---- which paragraph is which comes from structure, never from how alike two lines read ----------------------

X4, X5 = "See Ex. 4.", "See Ex. 5."


def _two_cites() -> bytes:
    p, r = rs.para, rs.run
    return _quoted_facts(p(r(F1)), p(r(X4)), p(r(X5), p_pr=QUOTE_PPR), p(r(F4)))


def test_a_removed_cite_and_an_edited_cite_beside_it_are_each_their_own_paragraph(tmp_path: Path) -> None:
    """The reviewer's case: "See Ex. 4." taken out, "See Ex. 5." (a block quote) changed to "See Ex. 6.". The
    edited line reads as close to the removed one as to its own; code knows which is which because "See Ex. 4."
    is located whole and "See Ex. 5." only in part, so only the first may go."""
    ask = "Take out the See Ex. 4 line and change Ex. 5 to Ex. 6."
    q1, q2 = "Take out the See Ex. 4 line and", "change Ex. 5 to Ex. 6"
    loc = _located(
        {"quote": q1, "places": [{"file": "Brief.docx", "target": "section:2", "words": X4}]},
        {"quote": q2, "places": [{"file": "Brief.docx", "target": "section:2", "words": "5"}]},
    )
    change = _change(q1, "section:2", "whole", "replace", "\n".join([F1, "See Ex. 6.", F4]), file="Brief.docx")
    before = _two_cites()
    ctx = Ctx(
        tmp_path, ask, {"locate": loc, "propose": {"changes": [change]}, "check": _all_met}, {"Brief.docx": before}
    )
    got = _through(ctx, MEMO_SPEC, "mediation_brief")
    assert isinstance(got, Done), got
    was, now = _properties(before), _properties(_filed(ctx, "Brief.docx"))
    assert X4 not in now and now["See Ex. 6."] == was[X5] == QUOTE_PPR  # the quote kept its indent
    assert now[F1] == was[F1] and now[F4] == was[F4]


def test_two_identical_lines_one_taken_out_is_held_never_guessed(tmp_path: Path) -> None:
    from packs.law_ca.documents.revise import changes as changes_mod

    p, r = rs.para, rs.run
    before = _quoted_facts(p(r(F1)), p(r(X4)), p(r(X4), p_pr=QUOTE_PPR), p(r(F4)))
    ask = "Please take out the duplicate See Ex. 4 line."
    quote = ask.rstrip(".")
    loc = _located({"quote": quote, "places": [{"file": "Brief.docx", "target": "section:2", "words": X4}]})
    change = _change(quote, "section:2", "whole", "shorten", "\n".join([F1, X4, F4]), file="Brief.docx")
    ctx = Ctx(tmp_path, ask, {"locate": loc, "propose": {"changes": [change]}}, {"Brief.docx": before})
    held = _through(ctx, MEMO_SPEC, "mediation_brief")
    assert isinstance(held, NeedHelp) and held.stop_code == changes_mod.UNPROVEN and ctx.effects == []


def test_a_pinned_shorten_of_two_identical_lines_is_held_never_guessed(tmp_path: Path) -> None:
    """The pinned path writes by the same plan: an identical pair, one gone, holds the job (revise_unproven)."""
    from packs.law_ca.documents.revise import changes as changes_mod
    from packs.law_ca.tests.test_revise_flow import DOC, SPEC

    p, r = rs.para, rs.run
    label = p(r("SPECIAL INTERROGATORY NO. 1:", rs.BOLD), p_pr=rs.LABEL_PPR) + p(r("Describe your treatment."))
    resp = p(r("RESPONSE TO SPECIAL INTERROGATORY NO. 1:", rs.BOLD), p_pr=rs.LABEL_PPR)
    answer = (
        p(r("Treated as follows:")) + p(r(X4), p_pr=LIST_PPR) + p(r(X4), p_pr=LIST_PPR) + p(r("Discovery continues."))
    )
    doc = rs.docx(label + resp + answer + p(r("DATED: December 1, 2026")))
    quote = "shorten the answer to 1"
    text = "\n".join(["Treated as follows:", X4, "Discovery continues."])
    runs = {"propose": {"changes": [_change(quote, "item:1", "answer", "shorten", text, file=DOC)]}, "check": _all_met}
    ctx = Ctx(tmp_path, "Please shorten the answer to 1.", runs, {DOC: doc})
    held = _through(ctx, SPEC)
    assert isinstance(held, NeedHelp) and held.stop_code == changes_mod.UNPROVEN and ctx.effects == []


@__import__("pytest").mark.parametrize(
    "olds,news,removable,want",
    [
        (["a", "b", "c"], ["a", "c"], None, (("keep", 0, "a"), ("keep", 2, "c"))),
        (["a", "b", "c"], ["a", "B", "c"], None, (("keep", 0, "a"), ("edit", 1, "B"), ("keep", 2, "c"))),
        (["a", "b"], ["a", "n", "b"], None, (("keep", 0, "a"), ("add", 0, "n"), ("keep", 1, "b"))),
        (["a", "x", "y", "d"], ["a", "z", "d"], {1}, (("keep", 0, "a"), ("edit", 2, "z"), ("keep", 3, "d"))),
        (["a", "x", "y", "d"], ["a", "z", "d"], {2}, (("keep", 0, "a"), ("edit", 1, "z"), ("keep", 3, "d"))),
    ],
)
def test_the_plan_is_read_from_structure(olds: list[str], news: list[str], removable: Any, want: Any) -> None:
    assert units.plan_lines(olds, news, removable=removable) == want


@__import__("pytest").mark.parametrize(
    "olds,news,removable",
    [
        (["a", "x", "y", "d"], ["a", "z", "d"], None),  # either middle paragraph could have gone
        (["a", "x", "x", "d"], ["a", "x", "d"], None),  # two identical lines, one gone
        (["x", "y"], ["p", "q", "r"], None),  # three lines over two paragraphs, none unchanged
    ],
)
def test_a_plan_structure_cannot_tell_is_never_guessed(olds: list[str], news: list[str], removable: Any) -> None:
    import pytest

    with pytest.raises(units.Unplanned):
        units.plan_lines(olds, news, removable=removable)


@__import__("pytest").mark.parametrize(
    "news,props,want",
    [
        (["m"], ["P", "P"], (("edit", 0, "m"),)),  # merged into the first place, the alike second goes
        (["p", "q", "r"], ["P", "P"], (("edit", 0, "p"), ("edit", 1, "q"), ("add", 1, "r"))),
        (["m"], ["P", "Q"], None),  # unlike properties: which one the line keeps would show
        (["p", "q", "r"], ["P", "Q"], None),
    ],
)
def test_a_run_of_alike_paragraphs_with_no_anchor_goes_by_place(news: list[str], props: list[str], want: Any) -> None:
    import pytest

    if want is None:
        with pytest.raises(units.Unplanned):
            units.plan_lines(["x", "y"], news, props=props)
    else:
        assert units.plan_lines(["x", "y"], news, props=props) == want
