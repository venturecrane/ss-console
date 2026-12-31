"""The facts question (facts_question.py): its sections, leads, answer shape and posture. Every value is invented."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from document_deliverables.support import facts_question as fq
from document_deliverables.support.check_questions import Ctx, Material, Unit
from document_deliverables.support.result_check import prepared
from document_deliverables.support.result_cites import Saved
from document_deliverables.support.tests.check_support import bill, claim, doc, file_of, home_of, world
from document_deliverables.support import verify_statements as vs

__all__ = ["world"]


def _ctx(home: Path, good: dict[str, Any] | None = None) -> Ctx:
    return Ctx(home, {"id": "owed-7"}, {}, [], Saved(home, prepared(home)), good or {}, {})


def _unit(lines: list[str], material: list[Material]) -> Unit:
    sts = [vs.Statement("Letter.docx", "body", n, 1, t, "", True) for n, t in enumerate(lines, 1)]
    return Unit("Letter.docx#0#0", fq.text_of(sts), material, {"file": "Letter.docx", "section": 0, "lines": sts})


def test_sections_pack_paragraphs_in_order_and_split_a_long_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(fq, "SECTION_CHARS", 120)
    home = home_of(tmp_path, {"a.pdf": ["Page."]})
    long = " ".join(f"Sentence {w} of the long paragraph ends here." for w in ("one", "two", "three", "four"))
    got = fq.sections(_ctx(home), file_of(doc("Short opening line.", long, "Closing line.")))
    assert [[(s.paragraph, s.sentence) for s in sec] for sec in got][0][0] == (1, 1)
    assert len(got) >= 3 and all(sum(len(s.text) + 40 for s in sec) <= 120 or len(sec) == 1 for sec in got)
    flat = [(s.paragraph, s.sentence) for sec in got for s in sec]
    assert flat == sorted(flat)  # in order, nothing lost or repeated


def test_leads_are_file_and_page_only_and_a_table_cell_keeps_its_labels(tmp_path: Path, world: Any) -> None:
    from packs.law_ca.tests import revise_support as docs

    home = home_of(tmp_path, {"b.pdf": ["Cover.", "Harbor billed 2,975.00, paid 1,840.00."]})
    ctx = _ctx(home, {"bills": [bill("$1,840.00", "b.pdf", 2)], "claims": [claim("Harbor", "b.pdf", 1)]})
    data = docs.docx(docs.table([docs.cell(docs.para(docs.run("Provider"))), docs.cell(docs.para(docs.run("Paid")))],
                                [docs.cell(docs.para(docs.run("Harbor"))), docs.cell(docs.para(docs.run("$1,840.00")))]))  # fmt: skip
    (unit,) = fq.units(ctx, file_of(data))
    assert "(table 1 row 2) Provider: Harbor; Paid: $1,840.00" in unit.text  # the row whole, with its labels
    assert [m.label for m in unit.material] == ["b.pdf | page 2"]  # the row's own page: its bill, not a name's
    assert all("quote" not in m.text and m.kind == "text" for m in unit.material)


def test_batches_hold_a_call_to_its_caps_and_keep_each_sentence_s_leads_together() -> None:
    pages = [Material("text", f"f | page {n}", "x" * 25_000) for n in range(1, 6)]
    pics = [Material("picture", f"g | page {n}", f"<<picture>> t{n}") for n in range(1, 9)]
    per = [[pages[0], pages[1]], [pages[2], pages[3]], [pages[4]], pics[:4], pics[4:]]
    got = fq.batches(per)
    assert all(sum(len(m.text) for m in b if m.kind == "text") <= fq.LEAD_CHARS for b, _o in got)
    assert all(sum(m.kind == "picture" for m in b) <= fq.LEAD_PICTURES for b, _o in got)
    for n, ms in enumerate(per, 1):  # every sentence is owned whole by one call holding all of its leads
        (owner,) = [b for b, o in got if o.get(n) == "whole"]
        assert all(m in owner for m in ms)
    assert fq.batches([]) == [([], {})] and fq.batches([[], []]) == [([], {1: "whole", 2: "whole"})]
    huge = [Material("text", f"h | page {n}", "y" * 40_000) for n in range(1, 4)]
    split = fq.batches([huge, []])  # one sentence's leads alone pass the cap: split, each holder knows
    assert [o.get(1) for _b, o in split] == ["split"] * len(split) and len(split) >= 2
    assert [m for b, _o in split for m in b] == huge


@pytest.mark.parametrize("text", ["not json", "[]", "the answer is no", "{broken"])
def test_an_answer_with_no_json_object_is_malformed(text: str) -> None:
    with pytest.raises(ValueError):
        fq.parse(text, _unit(["A line."], []))


@pytest.mark.parametrize("text", [
    json.dumps({"findings": [{"n": 9, "verdict": "wrong", "what": "amount"}]}),
    json.dumps({"findings": [{"n": 1, "verdict": "maybe", "what": "amount"}]}),
    json.dumps({"findings": [{"n": 1, "verdict": "wrong", "what": "amount"}]}),  # no page, no words
    json.dumps({"findings": [], "asks": "open everything"}),
    json.dumps({"findings": "none"}),
])  # fmt: skip
def test_a_bad_item_makes_the_whole_answer_malformed(text: str) -> None:
    with pytest.raises(ValueError):  # never dropped silently: asked once more, then the section counts as partial
        fq.parse(text, _unit(["A line."], []))


def test_the_last_object_is_read_and_an_unknown_part_is_other() -> None:
    good = {"n": 1, "verdict": "wrong", "what": "amounts", "file": "a.pdf", "page": 1, "prints": "Paid 5.00"}
    text = "Here is my answer:\n" + json.dumps({"findings": [good]}) + " done {x}"
    (f,) = fq.parse(text, _unit(["A line."], [])).findings
    assert f["what"] == "other" and f["n"] == 1 and f["prints"] == "Paid 5.00"
    with pytest.raises(ValueError):
        fq.parse(json.dumps({"findings": [good, {"n": 99, "verdict": "unsupported"}]}), _unit(["A line."], []))


def test_an_answer_keeps_its_fixed_words_only_and_at_most_six_asks() -> None:
    asks = [{"n": 1, "open": {"file": "a.pdf", "page": n}} for n in range(1, 9)]
    text = "```json\n" + json.dumps({"findings": [{"n": 1, "verdict": "unsupported", "what": "date", "why": "x"}],
                                     "asks": asks}) + "\n```"  # fmt: skip
    got = fq.parse(text, _unit(["A line."], []))
    assert got.findings == [{"n": 1, "verdict": "unsupported", "what": "date"}] and len(got.asks) == 6
    with pytest.raises(ValueError):  # an ask that opens nothing and searches for nothing
        fq.parse(json.dumps({"findings": [], "asks": [{"n": 1, "search": {"value": ""}}]}), _unit(["A line."], []))


def test_a_wrong_finding_refuses_only_on_a_handed_page_that_prints_its_words(tmp_path: Path) -> None:
    home = home_of(tmp_path, {"b.pdf": ["Paid 1,840.00."]})
    ctx = _ctx(home)
    unit = _unit(["Billed $1,840.00."], [Material("text", "b.pdf | page 1", "Paid 1,840.00.")])
    base = {"n": 1, "verdict": "wrong", "what": "amount", "file": "b.pdf", "page": 1}
    refusals, notes = fq.posture(ctx, unit, [{**base, "prints": "Paid 1,840.00"}])
    assert [r["code"] for r in refusals] == ["fact_differs_from_page"] and notes == []
    assert refusals[0]["_quote"]["prints"] == "Paid 1,840.00" and refusals[0]["key"]
    for other in ({**base, "prints": "Paid 9.00"}, {**base, "page": 2, "prints": "Paid 1,840.00"}):
        refusals, notes = fq.posture(ctx, unit, [other])
        assert refusals == [] and [n["code"] for n in notes] == ["fact_not_confirmed"]


def test_the_quote_line_names_the_sentence_and_what_the_page_prints() -> None:
    line = fq.quote({"file": "L.docx", "paragraph": 3, "reference": "b.pdf", "page": 2,
                     "_quote": {"sentence": "Billed $1.", "prints": "Paid 1.00", "has": "paid"}})  # fmt: skip
    assert line == 'L.docx, paragraph 3: the document says "Billed $1."; b.pdf page 2 prints "Paid 1.00" (paid)'


def test_the_note_after_two_send_backs_tells_the_lead_to_name_the_statement_in_one_plain_line() -> None:
    assert fq.QUESTION.stands == "fact_stands_after_review"
    assert fq.QUESTION.stands_say == fq.STANDS_SAY
    assert "one plain line, which statement could not be confirmed against the file" in fq.STANDS_SAY
    assert "name the document and the statement" in fq.STANDS_SAY
