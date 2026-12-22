"""The checking agent's reach: table rows read whole with their labels (facts_tables.py), and pages found by a
sentence's own words when no claim cites them (facts_words.py). Every name, value and page here is invented."""

from __future__ import annotations

from pathlib import Path

from packs.law_ca.tests import revise_support as docs
from workrunner_adapters import (check_agent, check_call, facts_asks, facts_question, facts_tables, facts_words,
                                 verify_tables)  # fmt: skip
from workrunner_adapters.check_questions import Ctx, Unit
from workrunner_adapters.tests.check_support import (Confirm, Model, bill, doc, file_of, home_of, numbered, run,
                                                     world)  # fmt: skip

__all__ = ["world"]

FILLER = [f"General notes page {i} for the file, routine office matters." for i in range(8)]
TRUE = "Lakeside Orthopedic Group statement of account. Billed 520.00 for the consult."
WRONG = "Lakeside Orthopedic Group billed $410.00 for the consult."


def _ctx(home: Path) -> Ctx:
    from workrunner_adapters.result_check import prepared
    from workrunner_adapters.result_cites import Saved

    return Ctx(home, {"id": "r"}, {}, [], Saved(home, prepared(home)), {}, {})


def _odd_table() -> bytes:
    """A table whose body row spans a column (no plain row): its bare amount was read nowhere before."""
    span = '<w:tc><w:tcPr><w:gridSpan w:val="2"/></w:tcPr>' + docs.para(docs.run("Quarry Clinic")) + "</w:tc>"
    plain = "".join(f"<w:tc>{docs.para(docs.run(c))}</w:tc>" for c in ("Provider", "Date", "Billed"))
    row = span + f"<w:tc>{docs.para(docs.run('$310.00'))}</w:tc>"
    return docs.docx(
        docs.para(docs.run("The charges follow.")) + f"<w:tbl><w:tblPr/><w:tr>{plain}</w:tr><w:tr>{row}</w:tr></w:tbl>"
    )


def test_a_row_that_is_not_plain_is_read_whole_with_the_table_s_headings(tmp_path: Path, world: Confirm) -> None:
    (row,) = [r for r in verify_tables.rows(_odd_table()) if not r.heading]
    assert (row.table, row.row, row.text) == (1, 2, "Quarry Clinic | $310.00 (columns: Provider | Date | Billed)")
    home = home_of(tmp_path, {"q.pdf": ["Quarry Clinic invoice. Paid 310.00."]})
    model = Model(lambda u, _r: {"findings": [{"n": n, "verdict": "wrong", "what": "amount", "file": "q.pdf", "page": 1,
                                               "prints": "Paid 310.00"} for n, t in numbered(u.text).items()
                                              if "$310.00" in t]})  # fmt: skip
    found, _n, _s = run(home, [file_of(_odd_table())], model, {"bills": [bill("$310.00", "q.pdf", 1)]})
    assert [(f["code"], f["part"]) for f in found] == [("fact_differs_from_page", "table 1 row 2")]
    assert "(table 1 row 2) Quarry Clinic | $310.00" in model.calls[0][2]
    assert "Provider\n" not in model.calls[0][2]  # the heading row is the labels, never a statement
    ctx = Ctx(home, {"id": "r"}, {}, [file_of(_odd_table())], _ctx(home).saved, {}, {})
    assert facts_tables.count(facts_question.units(ctx, ctx.files[0])) == 1  # the dry run's table_rows
    facts_question.close(ctx)


def test_a_sentence_with_no_claim_is_seeded_with_the_page_its_words_are_on(tmp_path: Path, world: Confirm) -> None:
    home = home_of(tmp_path, {"notes.pdf": FILLER, "acct.pdf": ["Cover.", "Other.", TRUE]})
    model = Model(lambda u, _r: {"findings": [{"n": 1, "verdict": "wrong", "what": "amount", "file": "acct.pdf",
                                               "page": 3, "prints": "Billed 520.00"}] if "$410.00" in u.text else []})  # fmt: skip
    found, _n, _s = run(home, [file_of(doc(WRONG))], model, {})
    assert [(f["code"], f["reference"], f["page"]) for f in found] == [("fact_differs_from_page", "acct.pdf", 3)]
    assert model.calls[0][3] == ["acct.pdf | page 3"]
    assert world.calls  # the same confirming read as a cited page: seeding never refuses on its own


def test_seeding_needs_a_fact_and_its_own_lead_elsewhere_and_skips_words_common_to_the_matter(tmp_path: Path) -> None:
    home = home_of(tmp_path, {"notes.pdf": FILLER, "acct.pdf": ["Cover.", "Other.", TRUE]})
    ctx = _ctx(home)
    st = facts_question.vs.Statement("L", "body", 1, 1, WRONG, "", True)
    assert facts_words.seeds(ctx, st, [], []) == [("acct.pdf", 3)]  # only one page holds two of its words
    plain = facts_question.vs.Statement("L", "body", 1, 1, "Lakeside Orthopedic Group was courteous.", "", True)
    assert facts_words.seeds(ctx, plain, [], []) == []  # no amount, date, number or code: nothing to seed
    assert facts_words.seeds(ctx, st, [("acct.pdf", 1)], []) == []  # its lead is in the top page's file
    assert facts_words.seeds(ctx, st, [("notes.pdf", 2)], []) == [("acct.pdf", 3)]  # lead in another file: one
    assert "routine" not in facts_words.distinctive(ctx, "Routine office notes for Lakeside.")


def test_a_words_ask_ranks_pages_by_how_many_of_the_words_they_print(tmp_path: Path) -> None:
    home = home_of(tmp_path, {"notes.pdf": FILLER, "acct.pdf": ["Lakeside only.", "Other.", TRUE]})
    hits, count = facts_asks.search(_ctx(home), "Lakeside Orthopedic", "words", "", "")
    assert [h[:2] for h in hits] == [("acct.pdf", 3)] and count == 1  # a page with one of two words does not rank
    assert "Lakeside" in hits[0][2]


def test_a_seeded_page_is_named_as_found_and_its_cost_is_projected(tmp_path: Path) -> None:
    home = home_of(tmp_path, {"notes.pdf": FILLER, "acct.pdf": ["Cover.", "Other.", TRUE * 40]})
    ctx = Ctx(home, {"id": "r"}, {}, [file_of(doc(WRONG))], _ctx(home).saved, {}, {})
    (unit,) = facts_question.units(ctx, ctx.files[0])
    assert [m.seeded for m in unit.material] == [True]
    bare = Unit(unit.key, unit.text, [], unit.context)
    run_ = check_agent.Run(ctx, facts_question.QUESTION, "claude-opus-5-5", "", check_agent.Cache(home),
                           lambda *a, **k: "", 0.0, lambda: 0.0)  # fmt: skip
    assert check_call.project(unit, run_.q, run_.model, "") > check_call.project(bare, run_.q, run_.model, "")
    blocks, _missed = check_call.content(unit, lambda _t: None)
    assert blocks[0]["text"].startswith(f"PAGE acct.pdf | page 3 ({check_call.SEEDED}):")
    facts_question.close(ctx)
