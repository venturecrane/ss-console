"""Whether a draft has the firm's structure (documents/structure.py). Every heading, name, date and word is
invented; the papers are built here from their parts so each test changes one thing about the structure."""

from __future__ import annotations

import pytest

from packs.law_ca.documents import structure as st
from packs.law_ca.documents import structure_tables as tb
from packs.law_ca.tests import revise_support as docs

BOLD = "<w:rPr><w:b/></w:rPr>"
BODY = "The heron counted every pebble along the quiet shore before the tide came back over the flat grey sand."
NAMES = [f"Juniper Hollow Group {c}" for c in "ABCDEFGHIJKLMNOPQRST"]  # twenty invented names


def h(text: str, styled: bool = False) -> str:
    """A heading: bold body text, or a paragraph in the Heading 1 style."""
    if styled:
        return docs.para(docs.run(text, docs.PLAIN), p_pr='<w:pPr><w:pStyle w:val="Heading1"/></w:pPr>')
    return docs.para(docs.run(text, BOLD), p_pr="<w:pPr/>")


def p(text: str = BODY) -> str:
    return docs.para(docs.run(text))


def c(text: str, bold: bool = False, span: int = 1) -> str:
    grid = f'<w:gridSpan w:val="{span}"/>' if span > 1 else ""
    return f"<w:tc><w:tcPr>{grid}</w:tcPr>{docs.para(docs.run(text, BOLD if bold else docs.PLAIN), p_pr='')}</w:tc>"


def t(header: list[str] | None, rows: list[list[str]], bold: bool = True) -> str:
    out = [[c(x, bold) for x in header]] if header else []
    return docs.table(*out, *[[c(x) for x in r] for r in rows])


def paper(*parts: str) -> bytes:
    return docs.docx("".join(parts))


def codes(found: list[st.Difference]) -> list[str]:
    return [d.code for d in found]


SIX = ["I. INTRODUCTION", "II. FACTS", "III. LIABILITY", "IV. INJURIES", "V. DAMAGES", "VI. PROVIDERS"]
PROVIDERS = t(["Provider", "Dates", "Amount"], [[n, "01/02/2025", "$1,250.00"] for n in NAMES])


def six(headings: list[str] = SIX, last: str = PROVIDERS, extra: tuple[str, ...] = ()) -> bytes:
    parts = [p()]
    for n, name in enumerate(headings):
        parts += [h(name), p()]
        if n == len(headings) - 1:
            parts += [*extra, last]
    return paper(*parts)


BASE, EXAMPLE = six(), six(last=t(["Provider", "Dates", "Amount"], [[n, "3/4/2024", "$90.00"] for n in NAMES[:14]]))
RULE = st.rule(BASE, [EXAMPLE])


# -- reading ------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("typed", ["I. FACTS", "1. Facts", "FACTS:", "A) facts.", "(b) Facts", "1.2. FACTS"])
def test_numbering_and_punctuation_do_not_change_a_heading(typed: str) -> None:
    assert st.heading_name(typed) == "facts"


def test_curly_quotes_and_hard_spaces_are_plain() -> None:
    assert st.heading_name("PLAINTIFF\u2019S\u00a0CLAIMS") == st.heading_name("Plaintiff's claims")
    assert st.heading_name("COUNT 12") == st.heading_name("COUNT 3") == "count #"


def test_a_word_that_looks_like_numbering_is_kept() -> None:
    assert st.heading_name("CIVIL. RIGHTS") == "civil. rights"


@pytest.mark.parametrize(
    ("cell", "shape"),
    [("$1,200.00", tb.MONEY), ("01/02/2020", tb.DATE), ("Jan 2, 2020", tb.DATE), ("1/2/20 - 3/4/20", tb.DATE),
     ("12", tb.NUMBER), ("A", tb.LABEL), ("B-2", tb.LABEL), ("Radiology", tb.WORDS), ("Valley Clinic", tb.WORDS),
     (BODY, tb.TEXT), ("", tb.EMPTY)],
)  # fmt: skip
def test_cell_shapes(cell: str, shape: str) -> None:
    assert tb.shape(cell) == shape


def test_a_tie_goes_to_the_more_specific_shape() -> None:
    assert tb.majority([tb.WORDS, tb.DATE, tb.EMPTY, tb.EMPTY]) == tb.DATE
    assert tb.majority([tb.EMPTY]) == tb.EMPTY


def test_outline_reads_bold_and_styled_headings_and_the_tables_under_them() -> None:
    o = st.outline(paper(p(), h("Statement", styled=True), p(), h("RELIEF"), t(["Item"], [["one"]]), t(None, [["x"]])))
    assert [x.name for x in o.headings] == ["statement", "relief"]
    assert [len(s.tables) for s in o.sections] == [0, 0, 2]
    assert o.headings[0].paragraph == 2


def test_a_long_bold_line_and_a_plain_short_line_are_not_headings() -> None:
    o = st.outline(paper(docs.para(docs.run(BODY + " " + BODY, BOLD), p_pr=""), p("Plain short line"), p()))
    assert o.headings == ()


def test_merged_header_cells_count_every_column_they_span() -> None:
    merged = docs.table([c("Visit", True, span=2), c("Cost", True)], [c("3/1/2024"), c("Clinic"), c("$5.00")])
    shape = st.outline(paper(h("COSTS"), merged)).sections[1].tables[0]
    assert (shape.header, shape.columns, shape.shapes) == (("visit", "cost"), 3, (tb.DATE, tb.WORDS, tb.MONEY))


def test_a_plain_header_over_dates_is_a_header_and_a_table_of_data_has_none() -> None:
    plain_header = st.outline(paper(h("A"), t(["Date", "Paid"], [["1/1/2024", "$3.00"]], bold=False)))
    assert plain_header.sections[1].tables[0].header == ("date", "paid")
    no_header = st.outline(paper(h("A"), t(None, [["1/1/2024", "$3.00"], ["2/1/2024", "$4.00"]])))
    shape = no_header.sections[1].tables[0]
    assert (shape.header, shape.rows, shape.shapes) == ((), 2, (tb.DATE, tb.MONEY))


def test_repeating_blocks_of_headings_collapse_to_one() -> None:
    blocks = [
        part
        for n in range(1, 6)
        for part in (h(f"SPECIAL INTERROGATORY NO. {n}:"), p(), h(f"RESPONSE TO NO. {n}:"), p())
    ]
    o = st.outline(paper(h("PRELIMINARY STATEMENT"), p(), *blocks, h("VERIFICATION"), p()))
    assert [(x.name, x.repeating) for x in o.headings] == [
        ("preliminary statement", False), ("special interrogatory no. #", True), ("response to no. #", True),
        ("verification", False)]  # fmt: skip


@pytest.mark.parametrize("data", [b"not a word file", paper(p(""))])
def test_an_unreadable_or_empty_file_raises(data: bytes) -> None:
    with pytest.raises(st.Unreadable):
        st.outline(data)


# -- the measured miss, with invented words -------------------------------------------------------------------------


def test_an_added_section_and_a_list_keyed_by_letter_are_both_named() -> None:
    letters = t(["Provider", "Dates", "Amount"], [[x, "5/6/2025", "$1.00"] for x in "ABC"])
    draft = six([*SIX[:5], "VI. SUMMARY OF EXHIBITS", "VII. PROVIDERS"], last=letters)
    found = st.differences(draft, RULE)
    assert codes(found) == ["section_added", "table_rows_keyed_differently"]
    assert '"SUMMARY OF EXHIBITS"' in found[0].say or '"VI. SUMMARY OF EXHIBITS"' in found[0].say
    assert found[1].section == "providers" and "a few words such as a name" in found[1].say
    # A letter against a name is soft: one firm may list by a one-word name (review 2026-12-21, fault 6).
    assert not RULE.soft and RULE.closed and (found[0].soft, found[1].soft) == (False, True)


def test_the_firms_own_structure_passes() -> None:
    assert st.differences(six(last=t(["Provider", "Dates", "Amount"], [[NAMES[0], "1/1/2025", "$2.00"]])), RULE) == []


# -- each code ------------------------------------------------------------------------------------------------------


def test_section_missing() -> None:
    found = st.differences(six([x for x in SIX if x != "III. LIABILITY"]), RULE)
    assert codes(found) == ["section_missing"]
    assert found[0].section == "liability" and '"III. LIABILITY"' in found[0].say and found[0].paragraph > 0


def test_section_reordered() -> None:
    found = st.differences(six([SIX[0], SIX[2], SIX[1], *SIX[3:]]), RULE)
    assert codes(found) == ["section_reordered"] and found[0].section == "liability"


def test_section_renamed() -> None:
    found = st.differences(six([SIX[0], "II. WHAT HAPPENED", *SIX[2:]]), RULE)
    assert codes(found) == ["section_renamed"]
    assert found[0].section == "facts" and '"II. FACTS"' in found[0].say


def test_a_renamed_heading_keeps_its_tables_checked() -> None:
    letters = t(["Provider", "Dates", "Amount"], [[x, "5/6/2025", "$1.00"] for x in "AB"])
    found = st.differences(six([*SIX[:5], "VI. TREATING DOCTORS"], last=letters), RULE)
    assert codes(found) == ["section_renamed", "table_rows_keyed_differently"]


def test_table_missing() -> None:
    found = st.differences(six(last=p()), RULE)
    assert codes(found) == ["table_missing"] and found[0].table == 0


def test_table_columns_differ() -> None:
    found = st.differences(six(last=t(["Provider", "Dates"], [[NAMES[0], "1/1/2025"]])), RULE)
    assert codes(found) == ["table_columns_differ"]
    assert '"provider | dates | amount"' in found[0].say


def test_unreadable() -> None:
    found = st.differences(b"\x00garbage", RULE)
    assert [(d.code, d.soft) for d in found] == [("unreadable", True)]


def test_every_code_is_exercised_by_this_file() -> None:
    letters = t(["Provider", "Dates", "Amount"], [[x, "5/6/2025", "$1.00"] for x in "ABC"])
    drafts = [six([*SIX[:5], "VI. EXTRA", "VII. PROVIDERS"], last=letters), six(SIX[1:]),
              six([SIX[0], SIX[2], SIX[1], *SIX[3:]]), six([SIX[0], "II. OTHER", *SIX[2:]]), six(last=p()),
              six(last=t(["Provider"], [[NAMES[0]]])), b"",
              six(extra=(t(["Note"], [["Kept apart"]]),))]  # fmt: skip
    seen = {d.code for x in drafts for d in st.differences(x, RULE)}
    assert seen == set(st.CODES)


def test_no_sentence_is_long_or_quotes_body_text() -> None:
    long_heading = "VI. " + " ".join(["PROVIDERS"] * 12)
    drafts = [six([*SIX[:5], long_heading]), six([SIX[0], SIX[2], SIX[1], *SIX[3:]]), six(last=p())]
    for draft in drafts:
        for d in st.differences(draft, RULE):
            assert len(d.say) <= st.SAY and "heron" not in d.say


# -- rules ----------------------------------------------------------------------------------------------------------


def test_one_reference_proves_nothing_so_every_difference_is_soft() -> None:
    one = st.rule(None, [BASE])
    found = st.differences(six(SIX[1:]), one)
    assert one.soft and not one.closed and codes(found) == ["section_missing"] and all(d.soft for d in found)


def test_an_open_rule_allows_variable_headings_between_fixed_ones() -> None:
    a = paper(h("FACTS"), p(), h("ARGUMENT"), p(), h("A. The gate was open"), p(), h("CONCLUSION"), p())
    b = paper(h("FACTS"), p(), h("ARGUMENT"), p(), h("A. No notice was given"), p(), h("CONCLUSION"), p())
    r = st.rule(a, [b])
    assert r.fixed == ("facts", "argument", "conclusion") and not r.closed
    draft = paper(h("FACTS"), p(), h("ARGUMENT"), p(), h("A. The lamp was out"), p(), h("B. Nobody looked"), p(),
                  h("CONCLUSION"), p())  # fmt: skip
    assert st.differences(draft, r) == []


def test_a_closed_rule_refuses_an_extra_heading_an_open_one_allows() -> None:
    a, b = paper(h("FACTS"), p(), h("RELIEF"), p()), paper(h("FACTS"), p(), h("RELIEF"), p())
    draft = paper(h("FACTS"), p(), h("ASIDE"), p(), h("RELIEF"), p())
    assert codes(st.differences(draft, st.rule(a, [b]))) == ["section_added"]
    opened = st.rule(a, [paper(h("FACTS"), p(), h("NOTE"), p(), h("RELIEF"), p())])
    assert st.differences(draft, opened) == []


def test_order_two_references_disagree_on_is_not_held() -> None:
    a = paper(h("FACTS"), p(), h("RELIEF"), p(), h("PRAYER"), p())
    b = paper(h("RELIEF"), p(), h("FACTS"), p(), h("PRAYER"), p())
    r = st.rule(a, [b])
    assert ("facts", "relief") not in r.before and ("facts", "prayer") in r.before
    assert st.differences(paper(h("RELIEF"), p(), h("FACTS"), p(), h("PRAYER"), p()), r) == []
    assert codes(st.differences(paper(h("PRAYER"), p(), h("FACTS"), p(), h("RELIEF"), p()), r)) == ["section_reordered"]


def test_a_blank_pleading_base_fixes_nothing() -> None:
    blank = paper(t(None, [["PLAINTIFF NAME", "Case No."]]), p())
    r = st.rule(blank, [BASE])
    assert r.fixed == () and st.differences(six(["ANYTHING AT ALL"]), r) == []


def test_a_heading_split_across_two_lines_is_one_heading() -> None:
    split = paper(p(), h("STATEMENT OF"), h("UNDISPUTED FACTS"), p(), h("RELIEF"), p())
    whole = paper(p(), h("STATEMENT OF UNDISPUTED FACTS"), p(), h("RELIEF"), p())
    r = st.rule(whole, [split])
    assert r.fixed == ("statement of undisputed facts", "relief") and r.closed
    assert st.differences(split, r) == []


def test_the_rule_is_deterministic() -> None:
    assert st.rule(BASE, [EXAMPLE]) == RULE


# -- a revision -----------------------------------------------------------------------------------------------------


def test_a_revision_does_not_relitigate_what_the_delivered_paper_already_had() -> None:
    delivered = six([*SIX[:5], "VI. EXTRA", "VII. PROVIDERS"])
    assert codes(st.differences(delivered, RULE)) == ["section_added"]
    revised = six([*SIX[:5], "VI. EXTRA", "VII. PROVIDERS"], last=p())
    assert codes(st.differences(revised, RULE, live=delivered)) == ["table_missing"]
    assert st.differences(delivered, RULE, live=delivered) == []


# -- families the rule was not written from -------------------------------------------------------------------------


def _invoice(lines: list[list[str]], payments: str) -> bytes:
    return paper(p("Dear Ms. Wren,"), p(), h("STATEMENT OF ACCOUNT"),
                 t(["Date", "Service", "Charge"], lines), p(), payments, h("REMITTANCE"), p())  # fmt: skip


PAID = t(["Date", "Paid"], [["2/2/2025", "$10.00"]])


def test_a_two_table_invoice_letter() -> None:
    a = _invoice([["1/3/2025", "Filing review", "$40.00"]], PAID)
    b = _invoice([["4/5/2025", "Records copy", "$12.50"], ["4/9/2025", "Courier", "$8.00"]], PAID)
    r = st.rule(a, [b])
    assert [(x.section, x.ordinal) for x in r.tables] == [("statement of account", 0), ("statement of account", 1)]
    assert st.differences(_invoice([["6/6/2025", "Postage", "$1.00"]], PAID), r) == []
    found = st.differences(_invoice([["6/6/2025", "Postage", "$1.00"]], t(["Paid"], [["$10.00"]])), r)
    assert [(d.code, d.table) for d in found] == [("table_columns_differ", 1)]


def _discovery(count: int, preliminary: bool = True) -> bytes:
    blocks = [x for n in range(1, count + 1) for x in (h(f"SPECIAL INTERROGATORY NO. {n}:"), p(),
                                                        h(f"RESPONSE TO SPECIAL INTERROGATORY NO. {n}:"), p())]  # fmt: skip
    opening = [h("PRELIMINARY STATEMENT"), p()] if preliminary else []
    return paper(p(), *opening, *blocks, h("VERIFICATION"), p())


def test_a_numbered_discovery_set_with_repeating_headings() -> None:
    r = st.rule(_discovery(3), [_discovery(5)])
    assert r.closed and len(r.fixed) == 4
    assert st.differences(_discovery(40), r) == []
    found = st.differences(_discovery(7, preliminary=False), r)
    assert codes(found) == ["section_missing"] and found[0].section == "preliminary statement"


# -- the review's faults (2026-12-21), each on invented papers --------------------------------------------------------


def test_fault1_a_dated_line_is_never_a_heading_held() -> None:
    a = paper(h("FACTS"), p(), h("Dated: March 3, 2025"), p())
    b = paper(h("FACTS"), p(), h("Dated: May 9, 2024"), p())
    r = st.rule(a, [b])
    assert r.fixed == ("facts",) and r.closed
    assert st.differences(paper(h("FACTS"), p(), h("DATED: JUNE 1, 2026"), p()), r) == []


def test_fault1_number_words_and_ordinals_are_numbers() -> None:
    assert st.heading_name("RESPONSES, SET ONE") == st.heading_name("Responses, Set 2") == "responses, set #"
    assert st.heading_name("FIRST CAUSE OF ACTION") == st.heading_name("3rd Cause of Action")
    r = st.rule(paper(h("RESPONSES, SET ONE"), p()), [paper(h("RESPONSES, SET TWO"), p())])
    assert st.differences(paper(h("RESPONSES, SET THREE"), p()), r) == []


def test_fault1_a_party_name_that_varies_between_references_is_held_to_nothing() -> None:
    a = paper(h("PLAINTIFF JANE DOE'S RESPONSES TO INTERROGATORIES"), p(), h("VERIFICATION"), p())
    b = paper(h("PLAINTIFF TOM RAY'S RESPONSES TO INTERROGATORIES"), p(), h("VERIFICATION"), p())
    r = st.rule(a, [b])
    assert len(r.fixed) == 2 and r.closed
    good = paper(h("PLAINTIFF ANN LEE'S RESPONSES TO INTERROGATORIES"), p(), h("VERIFICATION"), p())
    assert st.differences(good, r) == []
    other = paper(h("DEFENDANT ACME'S REQUESTS FOR ADMISSION"), p(), h("VERIFICATION"), p())
    assert codes(st.differences(other, r)) == ["section_renamed"]


def test_fault1_a_short_tail_on_a_fixed_heading_is_the_same_heading() -> None:
    draft = six([SIX[0], "II. FACTS AND PROCEDURE", *SIX[2:]])
    assert st.differences(draft, RULE) == []


def test_fault2_no_rename_where_the_references_have_headings_of_their_own_beside_it() -> None:
    a = paper(h("FACTS"), p(), h("A. The gate was open"), p(), h("ARGUMENT"), p(), h("CONCLUSION"), p())
    b = paper(h("FACTS"), p(), h("A. No notice was given"), p(), h("ARGUMENT"), p(), h("CONCLUSION"), p())
    draft = paper(h("FACTS"), p(), h("A. The lamp was out"), p(), h("CONCLUSION"), p())
    found = st.differences(draft, st.rule(a, [b]))
    assert codes(found) == ["section_missing"] and found[0].section == "argument"


def test_fault3_a_header_row_not_in_bold_is_still_read_against_the_firms() -> None:
    plain_other = t(["Name", "Kind", "Place"], [[NAMES[0], "clinic visit", "north office"]], bold=False)
    found = st.differences(six(last=plain_other), RULE)  # not told a header row
    assert codes(found) == ["table_columns_differ"] and 'the header "name | kind | place"' in found[0].say
    plain_same = t(["Provider", "Dates", "Amount"], [[NAMES[0], "1/1/2025", "$2.00"]], bold=False)
    assert st.differences(six(last=plain_same), RULE) == []


@pytest.mark.parametrize("blank", [t(["Provider", "Dates", "Amount"], []), t(["Provider", "Dates", "Amount"], [["", "", ""]] * 3)])  # fmt: skip
def test_fault4_a_blank_forms_table_abstains_on_what_rows_are_listed_by(blank: str) -> None:
    r = st.rule(six(last=blank), [EXAMPLE])
    assert st.differences(six(), r) == []
    found = st.differences(six(last=t(["Provider", "Dates", "Amount"], [["1/1/2025", "1/1/2025", "$1.00"]])), r)
    assert [(d.code, d.soft) for d in found] == [("table_rows_keyed_differently", True)]  # one paper had rows
    assert st.differences(six(last=blank), st.rule(six(last=blank), [six(last=blank)])) == []


def test_fault5_a_revision_hides_only_the_difference_the_delivered_paper_had() -> None:
    two = t(["Provider", "Dates"], [[NAMES[0], "1/1/2025"]])
    one = t(["Provider"], [[NAMES[0]]])
    assert codes(st.differences(six(last=one), RULE, live=six(last=two))) == ["table_columns_differ"]
    assert st.differences(six(last=two), RULE, live=six(last=two)) == []
    was = six([SIX[0], "II. WHAT HAPPENED", *SIX[2:]])
    now = six([SIX[0], "II. OTHER WORDS ENTIRELY", *SIX[2:]])
    assert codes(st.differences(now, RULE, live=was)) == ["section_renamed"]
    assert st.differences(was, RULE, live=was) == []


@pytest.mark.parametrize("cell", ["ER", "PT", "Lab"])
def test_fault6_a_short_name_is_words_not_a_mark(cell: str) -> None:
    assert tb.shape(cell) == tb.WORDS


@pytest.mark.parametrize("cell", ["3/1/2024 - present", "since 3/1/2024", "3/1/2024 -", "2024-01-02", "March 2024 to date"])  # fmt: skip
def test_fault7_a_range_with_an_open_end_is_a_date(cell: str) -> None:
    assert tb.shape(cell) == tb.DATE


def test_fault8_an_added_table_is_said_softly_and_shifts_nothing() -> None:
    found = st.differences(six(extra=(t(["Note"], [["Kept apart"]]),)), RULE)
    assert [(d.code, d.soft) for d in found] == [("table_added", True)]


def test_fault8_tables_pair_by_header_before_position() -> None:
    a = _invoice([["1/3/2025", "Filing review", "$40.00"]], PAID)
    r = st.rule(a, [_invoice([["4/5/2025", "Records copy", "$12.50"]], PAID)])
    swapped = paper(p("Dear Ms. Wren,"), p(), h("STATEMENT OF ACCOUNT"), PAID, p(),
                    t(["Date", "Service", "Charge"], [["6/6/2025", "Postage", "$1.00"]]), h("REMITTANCE"), p())  # fmt: skip
    assert st.differences(swapped, r) == []
    three = t(["Date", "Paid", "By"], [["2/2/2025", "$10.00", "check"]])
    a3 = paper(h("ACCOUNT"), t(["Date", "Service", "Charge"], [["1/3/2025", "Filing", "$40.00"]]), three, p())
    r3 = st.rule(a3, [a3])
    flipped = paper(h("ACCOUNT"), three, t(["Date", "Service", "Charge"], [["4/4/2025", "Copy", "$2.00"]]), p())
    assert st.differences(flipped, r3) == []
