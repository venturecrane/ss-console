"""The checking agent's reach: table rows read whole with their labels (facts_tables.py), and pages found by a
sentence's own words when no claim cites them (facts_words.py). Every name, value and page here is invented."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.tests import revise_support as docs
from document_deliverables.support import (check_agent, check_call, facts_asks, facts_question, facts_sections, facts_seeds, facts_tables,
                                 facts_words, verify_tables)  # fmt: skip
from document_deliverables.support.check_questions import Ctx, Unit
from document_deliverables.support.tests.check_support import (Confirm, Model, bill, doc, file_of, home_of, numbered, run,
                                                     world)  # fmt: skip

__all__ = ["world"]

FILLER = [f"General notes page {i} for the file, routine office matters." for i in range(8)]
TRUE = "Lakeside Orthopedic Group statement of account. Billed 520.00 for the consult."
WRONG = "Lakeside Orthopedic Group billed $410.00 for the consult."


def _ctx(home: Path) -> Ctx:
    from document_deliverables.support.result_check import prepared
    from document_deliverables.support.result_cites import Saved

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


def test_seeding_needs_a_fact_and_a_top_page_not_its_lead_and_skips_words_common_to_the_matter(tmp_path: Path) -> None:
    home = home_of(tmp_path, {"notes.pdf": FILLER, "acct.pdf": ["Cover.", "Other.", TRUE]})
    ctx = _ctx(home)
    st = facts_question.vs.Statement("L", "body", 1, 1, WRONG, "", True)
    assert facts_words.why(ctx, st, [], [])[0] == [("acct.pdf", 3)]  # only one page holds two of its words
    plain = facts_question.vs.Statement("L", "body", 1, 1, "Lakeside Orthopedic Group was courteous.", "", True)
    assert facts_words.why(ctx, plain, [], [])[0] == []  # no amount, date, number or code: nothing to seed
    # a lead in the top page's file, not the top page: the true page is seeded all the same (a wrong citation in the
    # right file hid it before); the top page as its own lead seeds nothing
    assert facts_words.why(ctx, st, [("acct.pdf", 1)], [])[0] == [("acct.pdf", 3)]
    assert facts_words.why(ctx, st, [("acct.pdf", 3)], []) == ([], "top_is_lead")
    assert facts_words.why(ctx, st, [("notes.pdf", 2)], [])[0] == [("acct.pdf", 3)]
    assert facts_words.why(ctx, plain, [], [])[1] == "no_fact_kind"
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


# -- the shape of a long table, the seeding budget, the rank and the measure ---------------------------------------

PAD = " ".join(["routine office notes"] * 120)
PROVS = [
    f"{a} {b}" for a in ("Wexford", "Olvera", "Brisk", "Tamsin", "Corley", "Pruett") for b in ("Imaging", "Clinic")
]


def _ledger(rows: int, pages: int) -> tuple[bytes, list[str], dict[str, Any]]:
    """A schedule of ``rows`` rows, each from one of ``pages`` statement pages (rows share pages), and a body."""
    texts = [f"{PROVS[i % len(PROVS)]} statement. Billed {1000 + i}.00 on visit {i}. {PAD}" for i in range(pages)]
    cells = [["Provider", "Billed"]] + [[PROVS[(r % pages) % len(PROVS)], f"${1000 + r % pages:,}.00"]
                                        for r in range(rows)]  # fmt: skip
    data = docs.docx(docs.para(docs.run("The charges follow."))
                     + docs.table(*[[docs.cell(docs.para(docs.run(c))) for c in row] for row in cells]))  # fmt: skip
    bills = [bill(f"${1000 + i:,}.00", "acct.pdf", i + 1) for i in range(pages)]
    return data, texts, {"bills": bills}


def test_a_long_table_is_cut_by_rows_into_calls_that_hold_their_pages_once(tmp_path: Path) -> None:
    data, texts, good = _ledger(rows=240, pages=60)
    home = home_of(tmp_path, {"acct.pdf": texts})
    ctx = Ctx(home, {"id": "r"}, {}, [file_of(data)], _ctx(home).saved, good, {})
    units = facts_question.units(ctx, ctx.files[0])
    assert len({u.context["section"] for u in units}) == len(units)  # no section over a call's cap
    for u in units:
        labels = [m.label for m in u.material]
        assert len(labels) == len(set(labels))  # a page many rows rest on is handed once in their call
        assert sum(len(m.text) for m in u.material) <= facts_question.LEAD_CHARS
        assert all(m.text.startswith(facts_tables.EXCERPT_HEAD) for m in u.material)  # a row's page: its lines
    row = next(st for u in units for st in u.context["lines"] if st.part == "table 1 row 3")
    assert facts_sections.own_leads(ctx, row) == [("acct.pdf", 2)]  # the bill that is its own, not every page
    facts_question.close(ctx)


def test_an_excerpt_keeps_the_lines_near_the_row_and_a_short_page_whole() -> None:
    page = (
        "Cover letter. " + "filler words here " * 200 + "Wexford Imaging billed 1,234.00 on May 2, 2025. " + "x " * 600
    )
    got = facts_tables.excerpt(page, "Provider: Wexford Imaging; Billed: $1,234.00")
    assert got.startswith(facts_tables.EXCERPT_HEAD) and "billed 1,234.00" in got
    assert len(got) <= facts_tables.EXCERPT_MAX + len(facts_tables.EXCERPT_HEAD) + 40
    assert facts_tables.excerpt("Short page, Wexford.", "Wexford: $1.00") == "Short page, Wexford."


def test_seeding_is_left_to_the_ask_when_the_words_do_not_single_a_page_out(tmp_path: Path) -> None:
    same = [f"Lakeside Orthopedic Group note {i}. {PAD}" for i in range(6)]
    home = home_of(tmp_path, {"notes.pdf": FILLER, "acct.pdf": same})
    st = facts_question.vs.Statement("L", "body", 1, 1, WRONG, "", True)
    assert facts_words.why(_ctx(home), st, [], [])[0] == []  # six pages tie: no page is singled out


def test_the_document_s_seeding_has_a_budget(tmp_path: Path, monkeypatch: Any) -> None:
    monkeypatch.setattr(facts_seeds, "SEED_USD_SHARE", 0.0)
    monkeypatch.setattr(facts_seeds, "SEED_DOC_FLOOR", 1)
    monkeypatch.setattr(facts_seeds, "SEED_DOC_SHARE", 0.0)
    home = home_of(tmp_path, {"notes.pdf": FILLER, "acct.pdf": ["Cover.", "Other.", TRUE]})
    ctx = Ctx(home, {"id": "r"}, {}, [file_of(doc(WRONG))], _ctx(home).saved, {}, {})
    (unit,) = facts_question.units(ctx, ctx.files[0])
    assert unit.material == []  # the budget is spent: nothing seeded
    facts_question.close(ctx)


def test_a_nearby_value_and_the_sentence_before_raise_the_true_page(tmp_path: Path) -> None:
    pages = ["Lakeside Orthopedic Group newsletter, no charges listed. " + PAD,
             "Lakeside Orthopedic Group statement. Billed 520.00 for the consult. " + PAD,
             "Lakeside Orthopedic Group policy page. " + PAD]  # fmt: skip
    home = home_of(tmp_path, {"notes.pdf": FILLER, "acct.pdf": pages})
    ctx = _ctx(home)
    assert facts_words.rank(ctx, WRONG)[0][:2] == ("acct.pdf", 2)  # it prints an amount beside the names
    later = "That group billed $410.00 for it."
    assert facts_words.rank(ctx, later, before="Seen at Lakeside Orthopedic Group.")[0][:2] == ("acct.pdf", 2)


def test_the_measure_finds_a_sentence_in_a_later_batch_and_a_cell_in_its_row(tmp_path: Path, monkeypatch: Any) -> None:
    from document_deliverables.support import check_dry

    monkeypatch.setattr(facts_question, "LEAD_CHARS", 3_000)  # every sentence its own call: a later batch
    big = ["Cover.", f"Harbor Imaging billed 1,840.00. {PAD}", f"Quarry Clinic billed 310.00. {PAD}"]
    home = home_of(tmp_path, {"acct.pdf": big})
    data = docs.docx(docs.para(docs.run("Harbor Imaging billed $1,840.00. Quarry Clinic billed $310.00."))
                     + docs.table([docs.cell(docs.para(docs.run("Provider"))), docs.cell(docs.para(docs.run("Paid")))],
                                  [docs.cell(docs.para(docs.run("Quarry Clinic"))),
                                   docs.cell(docs.para(docs.run("$310.00")))]))  # fmt: skip
    good = {"bills": [bill("$1,840.00", "acct.pdf", 2), bill("$310.00", "acct.pdf", 3)]}
    ctx = Ctx(home, {"id": "r"}, {}, [file_of(data)], _ctx(home).saved, good, {})
    units = facts_question.units(ctx, ctx.files[0])
    assert len(units) >= 2
    key = [
        {"line": 1, "sentence": "Quarry Clinic billed $310.00.", "file": "acct.pdf", "page": 3},
        {"line": 2, "sentence": "Quarry Clinic | Paid: $310.00", "file": "acct.pdf", "page": 3},
    ]
    out = check_dry.keyed(ctx, units, key)
    assert out[0].startswith("key 1 in_section y source_among_leads y source_in_seeded n source_rank_words")
    assert out[1].startswith("key 2 in_section y source_among_leads y")
    facts_question.close(ctx)


STRONG_TRUE = "Lakeside Orthopedic Group statement of account for Corwin Abernathy. Billed 520.00 for the consult."


def test_seeds_go_best_first_across_the_document_within_a_dollar_budget(tmp_path: Path, monkeypatch: Any) -> None:
    pages = ["Cover.", "Other.", TRUE, STRONG_TRUE.replace("Lakeside Orthopedic Group", "Brightwater Spine Center")]
    home = home_of(tmp_path, {"notes.pdf": FILLER, "acct.pdf": pages})
    later = "Brightwater Spine Center billed Corwin Abernathy $455.00 for the consult."
    ctx = Ctx(home, {"id": "r"}, {}, [file_of(doc(WRONG, later))], _ctx(home).saved, {}, {})
    page = facts_question.material(ctx, "acct.pdf", 4)
    assert page is not None
    one = facts_seeds.cost(page)  # room for one page: the stronger match takes it
    monkeypatch.setattr(facts_seeds, "allowed", lambda _c, _cuts: (one, 0.5))
    (unit,) = facts_question.units(ctx, ctx.files[0])
    assert [m.label for m in unit.material if m.seeded] == [
        "acct.pdf | page 4"
    ]  # the later sentence's, not the first's
    whys = ctx.memo["seed_why"]
    assert sorted(whys.values()) == ["doc_budget", "seeded"]
    assert facts_seeds.usd_line(ctx).endswith("/0.50")
    facts_question.close(ctx)


def test_the_seed_budget_is_a_share_of_the_check_s_limit_and_what_it_leaves(tmp_path: Path, monkeypatch: Any) -> None:
    from document_deliverables.support import check_questions, prepare_reads

    home = home_of(tmp_path, {"notes.pdf": FILLER, "acct.pdf": ["Cover.", "Other.", TRUE]})
    ctx = Ctx(home, {"id": "r"}, {}, [file_of(doc(WRONG))], _ctx(home).saved, {}, {})
    cuts = [facts_sections._cut(ctx, ctx.files[0])]
    monkeypatch.setattr(prepare_reads, "side_ceiling", lambda _h: 50.0)
    monkeypatch.setattr(check_questions, "check_max", lambda *a: 9.0)
    chars, usd = facts_seeds.allowed(ctx, cuts)
    assert usd == pytest.approx(facts_seeds.SEED_USD_SHARE * 9.0) and chars > 0
    monkeypatch.setattr(check_questions, "check_max", lambda *a: 0.01)  # the sections alone pass it: nothing left
    assert facts_seeds.allowed(ctx, cuts) == (0, 0.0)
    monkeypatch.setattr(check_questions, "check_max", lambda *a: None)  # no limit authored: the side ceiling's
    assert facts_seeds.allowed(ctx, cuts)[1] == pytest.approx(facts_seeds.SEED_USD_SHARE * 50.0)

    def unread(_h: Path) -> float:
        raise OSError("no conversation laid out")

    monkeypatch.setattr(prepare_reads, "side_ceiling", unread)  # neither read: the share of the text
    assert facts_seeds.allowed(ctx, cuts) == (facts_seeds.SEED_DOC_FLOOR, None)
    facts_question.close(ctx)


def test_seeds_are_figured_against_the_limit_the_purse_gets_the_row_s_side_ceiling_too(
    tmp_path: Path, monkeypatch: Any
) -> None:
    from document_deliverables.support import check_agent, check_questions, prepare_reads

    monkeypatch.setattr(check_questions, "check_max", lambda *a, **k: 9.0)
    monkeypatch.setattr(facts_seeds, "_price", lambda ctx: 1e-6)
    home = home_of(tmp_path, {"notes.pdf": FILLER, "acct.pdf": ["Cover.", "Other.", TRUE]})
    ctx = Ctx(home, {"id": "r"}, {}, [file_of(doc(WRONG))], _ctx(home).saved, {}, {})
    got = []
    for ceiling in (50.0, 0.05):
        monkeypatch.setattr(prepare_reads, "side_ceiling", lambda _h, c=ceiling: c)
        got.append(facts_seeds.allowed(ctx, [facts_sections._cut(ctx, ctx.files[0])])[1])
    assert got[1] is not None and got[1] < got[0] and got[1] <= check_agent.limit_of(home, 5.0)
    facts_question.close(ctx)


def test_a_seed_is_only_the_rank_one_page_and_only_when_no_cited_page_prints_the_value(tmp_path: Path) -> None:
    pages = ["Cover.", "Lakeside Orthopedic Group, billed 410.00.", TRUE]
    home = home_of(tmp_path, {"notes.pdf": FILLER, "acct.pdf": pages})
    cited = Ctx(
        home, {"id": "r"}, {}, [file_of(doc(WRONG))], _ctx(home).saved, {"bills": [bill("$410.00", "acct.pdf", 2)]}, {}
    )
    (unit,) = facts_question.units(cited, cited.files[0])
    assert not [m for m in unit.material if m.seeded]  # its cited page prints its amount: the writer's source stands
    assert list(cited.memo["seed_why"].values()) == ["lead_has_value"]
    facts_question.close(cited)
    elsewhere = Ctx(home, {"id": "r"}, {}, [file_of(doc(WRONG))], _ctx(home).saved,
                    {"bills": [bill("$410.00", "notes.pdf", 1)]}, {})  # fmt: skip
    (unit,) = facts_question.units(elsewhere, elsewhere.files[0])
    assert [m.label for m in unit.material if m.seeded] == ["acct.pdf | page 3"]  # one page, the strongest match's
    facts_question.close(elsewhere)
