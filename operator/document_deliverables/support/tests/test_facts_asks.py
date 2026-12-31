"""What the facts checker asks to see, fulfilled by code (facts_asks.py). Every value is invented."""

from __future__ import annotations

from pathlib import Path

from document_deliverables.support import facts_asks
from document_deliverables.support import facts_question as fq
from document_deliverables.support.check_questions import Ctx, Material
from document_deliverables.support.result_check import prepared
from document_deliverables.support.result_cites import Saved
from document_deliverables.support.tests.check_support import home_of
from document_deliverables.support import verify_statements as vs


def _ctx(home: Path) -> Ctx:
    return Ctx(home, {"id": "owed-7"}, {}, [], Saved(home, prepared(home)), {}, {})


def test_search_finds_an_amount_however_written_and_ranks_by_the_words_near_it(tmp_path: Path) -> None:
    home = home_of(tmp_path, {"a.pdf": ["Copay 312.50 at the pharmacy.", "Nothing here."],
                              "b.pdf": ["Harbor Imaging copay $312.50 for the study."]},
                   request="The client says the copay was $312.50.")  # fmt: skip
    hits, count = facts_asks.search(_ctx(home), "$312.50", "amount", "Harbor Imaging study")
    assert count == 3 and [(h[0], h[1]) for h in hits][:2] == [("b.pdf", 1), ("a.pdf", 1)]
    assert hits[-1][1] == 0  # the request thread is searched too, as no page


def test_a_common_value_lists_twelve_hits_and_opens_four(tmp_path: Path) -> None:
    pages = [f"Visit {n} on March 4, 2025." for n in range(1, 31)]
    home = home_of(tmp_path, {"v.pdf": pages})
    ctx = _ctx(home)
    sts = [vs.Statement("L.docx", "body", 1, 1, "Seen March 4, 2025.", "", True)]
    from document_deliverables.support.check_questions import Unit

    unit = Unit("L.docx#0#0", fq.text_of(sts), [], {"file": "L.docx", "lines": sts})
    got = facts_asks.fulfil(ctx, unit, [{"n": 1, "search": {"value": "March 4, 2025", "kind": "date", "near": ""}}])
    listed, *opened = got
    assert "(30 hits, 12 shown)" in listed.label and listed.text.count("\n") == 11
    assert len(opened) == facts_asks.OPENED and all(m.kind == "text" for m in opened)


def test_asks_add_at_most_eight_new_pages_and_never_one_already_handed(tmp_path: Path) -> None:
    home = home_of(tmp_path, {"v.pdf": [f"Page {n} text." for n in range(1, 15)]})
    from document_deliverables.support.check_questions import Unit

    unit = Unit("L#0#0", "[1] (paragraph 1, sentence 1) X.", [Material("text", "v.pdf | page 1", "Page 1 text.")],
                {"lines": []})  # fmt: skip
    asks = [{"n": 1, "open": {"file": "v.pdf", "page": n}} for n in range(1, 15)]
    got = facts_asks.fulfil(_ctx(home), unit, asks)
    labels = [m.label for m in got]
    assert "v.pdf | page 1" not in labels and len(labels) <= fq.EXTRA_PAGES
    assert facts_asks.fulfil(_ctx(home), unit, [{"n": 1, "open": {"file": "v.pdf", "page": 99}}]) == []
