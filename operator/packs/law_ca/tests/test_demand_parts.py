"""The demand kind's code decisions, part by part (packs/law_ca/demand): the bills two reads agree on, the gap
audit's lines, code's fill of the record's fields, and code's checks before filing. Made-up names only."""

from __future__ import annotations

import pytest

from packs.law_ca import wordxml
from packs.law_ca.demand import bills, checks, fill, gap
from packs.law_ca.tests.demand_support import letter

F = "doc-1 bill.pdf.txt"


def _row(provider: str, amount: str | None, when: str = "01/05/2026", file: str = F) -> dict[str, object]:
    return {"provider": provider, "from": when, "to": "", "file": file, "page": 1, "amount": bills.cents(amount)}


# -- bills: an amount is admitted only where both reads agree ------------------------------------------


def test_an_amount_both_reads_give_is_admitted_and_totalled() -> None:
    rows = bills.agree([_row("Example Imaging", "$1,200.00")], [_row("EXAMPLE IMAGING.", "1200")])
    assert [r["amount"] for r in rows] == [120000] and bills.total(rows) == 120000


def test_an_amount_the_reads_differ_on_is_a_blank_not_in_the_total() -> None:
    rows = bills.agree([_row("Example Imaging", "$1,200.00")], [_row("Example Imaging", "$1,250.00")])
    assert rows[0]["amount"] is None and not rows[0]["agreed"] and bills.total(rows) == 0
    assert rows[0]["said"] == ["$1,200.00", "$1,250.00"]


def test_a_charge_only_one_read_found_is_a_blank() -> None:
    rows = bills.agree([_row("Example Imaging", "$90.00"), _row("Example PT", "$40.00")], [_row("Example PT", "$40")])
    assert [(r["provider"], r["amount"]) for r in rows] == [("Example Imaging", None), ("Example PT", 4000)]


def test_two_equal_charges_on_one_day_are_both_admitted_only_when_both_reads_have_both() -> None:
    two = [_row("Example PT", "$40.00"), _row("Example PT", "$40.00")]
    assert bills.total(bills.agree(two, two)) == 8000
    assert bills.total(bills.agree(two, two[:1])) == 4000


def test_a_read_naming_a_file_it_was_not_given_says_nothing_about_it() -> None:
    raw = {"bills": [{"provider": "Example PT", "from": "x", "amount": "$1.00", "file": "elsewhere.txt"}]}
    assert bills.parse(raw, {F})["bills"] == []


def test_a_read_that_is_not_the_shape_asked_for_is_unusable() -> None:
    with pytest.raises(bills.Unusable):
        bills.parse({"rows": []}, {F})


def test_batches_keep_folders_whole_and_never_pass_thirty() -> None:
    docs = [{"folder": "a"}] * 20 + [{"folder": "b"}] * 15 + [{"folder": "c"}] * 70
    sizes = [len(b) for b in bills.batches(docs)]
    assert sizes == [20, 15, 30, 30, 10] and max(sizes) <= bills.BATCH_DOCS


# -- the gap audit ---------------------------------------------------------------------------------------


def test_a_provider_named_with_no_bill_and_no_file_of_its_own_is_a_line() -> None:
    texts = {"Imaging bill.pdf": "Referred to Example Spine Group for follow up.", "Letter.pdf": "nothing"}
    providers = [{"name": "Example Spine Group", "file": "Imaging bill.pdf"}]
    rows = gap.rows(providers, [], texts, {"/Medical Imaging bill.pdf": "Imaging bill.pdf"})
    assert [gap.sentence(r) for r in rows] == ["Example Spine Group: named in Imaging bill.pdf, no records found."]


def test_a_provider_with_a_bill_never_gets_a_not_found_line() -> None:
    charges = [_row("Example Spine Group", "$10.00")]
    providers = [{"name": "EXAMPLE SPINE GROUP", "file": F}]
    assert gap.rows(providers, charges, {F: "Example Spine Group"}, {}) == []


def test_a_provider_with_a_document_under_its_own_name_has_records() -> None:
    providers = [{"name": "Example Spine Group", "file": F}]
    assert gap.rows(providers, [], {F: "Example Spine Group"}, {"/Medical/Example Spine Group notes.pdf": "x"}) == []


def test_the_audit_says_how_many_files_have_no_readable_text() -> None:
    paras = gap.paragraphs([], matter="100001", pulled_on="2026-12-09", held_out=[], not_read=["a.png", "b.png"], machine=[])  # fmt: skip
    assert ("2 files have no readable text; a provider's records may be among them.", False) in paras
    assert ("a.png: no readable text", False) in paras


def test_a_not_found_line_for_a_billed_provider_is_a_contradiction() -> None:
    rows = [{"provider": "Example PT", "named_in": [F], "found": False}]
    assert gap.contradicts(rows, [_row("example pt", "$5.00")]) == ["Example PT"]


# -- code writes the record's fields ---------------------------------------------------------------------


def test_each_token_gets_its_value_and_a_missing_value_a_yellow_blank() -> None:
    doc = letter("Re: [CLIENT], claim [CLAIM NUMBER].", "[SIGNER]")
    out, report = fill.fill(doc, {"client": "Example Client", "claim_number": None, "signer": "Example A. Lawyer"})
    xml = wordxml.read_xml(out)
    text = wordxml.text_of(xml)
    assert "Re: Example Client, claim " + fill.BLANK + "." in text and "Example A. Lawyer" in text
    assert xml.count('<w:highlight w:val="yellow"/>') == 1 and report["blank"] == ["claim_number"]
    assert set(report["missing"]) == set(fill.TOKENS.values()) - {"[CLIENT]", "[CLAIM NUMBER]", "[SIGNER]"}


def test_a_value_is_written_as_text_never_as_markup() -> None:
    out, _ = fill.fill(letter("[CLIENT]"), {"client": "A <b> & Co"})
    assert "A &lt;b&gt; &amp; Co" in wordxml.read_xml(out)


def test_the_highlight_goes_before_an_underline_in_the_runs_properties() -> None:
    xml = '<w:p><w:r><w:rPr><w:b/><w:u w:val="single"/></w:rPr><w:t>[CARRIER]</w:t></w:r></w:p>'
    filled, _ = fill.fill_xml(xml, {"carrier": None})
    assert '<w:b/><w:highlight w:val="yellow"/><w:u w:val="single"/>' in filled


def test_a_blank_in_a_run_with_a_tab_is_highlighted_and_the_rest_of_the_run_is_not() -> None:
    """python-docx writes "Re:\\tClaim No. [CLAIM NUMBER]" as one run of two texts around a tab: the claim
    number's blank is still a yellow blank, and the label and the tab keep the run's own properties."""
    xml = (
        '<w:p><w:r w:rsidR="1"><w:rPr><w:b/></w:rPr><w:t>Re:</w:t><w:tab/>'
        "<w:t>Claim No. [CLAIM NUMBER] for [CLIENT]</w:t></w:r></w:p>"
    )
    filled, placed = fill.fill_xml(xml, {"claim_number": None, "client": "Example Client"})
    assert placed == {"[CLAIM NUMBER]": 1, "[CLIENT]": 1}
    assert wordxml.text_of(filled) == f"Re:Claim No. {fill.BLANK} for Example Client"  # text_of writes no tab
    assert filled.count("<w:highlight") == 1
    assert f'<w:rPr><w:b/><w:highlight w:val="yellow"/></w:rPr><w:t xml:space="preserve">{fill.BLANK}</w:t>' in filled
    assert "<w:tab/>" in filled and "<w:t>Re:</w:t>" in filled


def test_a_token_cut_across_runs_is_left_and_named() -> None:
    xml = "<w:p><w:r><w:t>[CLI</w:t></w:r><w:r><w:t>ENT]</w:t></w:r></w:p>"
    filled, placed = fill.fill_xml(xml, {"client": "Example Client"})
    assert not placed and fill.left(wordxml.text_of(filled)) == ["[CLIENT]"]


# -- code's checks before filing -------------------------------------------------------------------------

WALLED = "the client told us the pain kept her awake every single night for weeks on end"


def test_words_from_a_walled_document_hold_the_letter() -> None:
    found = checks.walled_findings("L", "She said the pain kept her awake every single night for weeks.", [WALLED], ["a bill"], [])  # fmt: skip
    assert [f["code"] for f in found] == [checks.WALLED_TEXT]


def test_the_same_words_in_a_kept_document_are_exempt() -> None:
    kept = ["Her doctor wrote that the pain kept her awake every single night for weeks."]
    assert (
        checks.walled_findings("L", "The pain kept her awake every single night for weeks.", [WALLED], kept, []) == []
    )


def test_a_document_name_in_a_walled_email_is_not_its_content() -> None:
    walled = "Fw: Example Mutual Letter Of Coverage Position Dated January Fifth attached here for you"
    said = "We reviewed the Example Mutual Letter Of Coverage Position Dated January Fifth attached here"
    names = ["Example Mutual Letter Of Coverage Position Dated January Fifth.pdf"]
    assert checks.walled_findings("L", said, [walled], [], names) == []


def test_an_amount_the_reads_did_not_agree_on_holds_even_when_a_document_states_it() -> None:
    charges = bills.agree([_row("Example PT", "$40.00")], [_row("Example PT", "$45.00")])
    found = checks.amount_findings(
        "L", "Example PT billed $45.00.", charges, "FULL AVAILABLE POLICY LIMITS", ["$45.00"]
    )
    assert [f["code"] for f in found] == [checks.AMOUNT_NOT_ADMITTED]


def test_admitted_amounts_their_total_the_demand_and_a_documents_own_amount_pass() -> None:
    charges = bills.agree([_row("Example PT", "$40.00")], [_row("Example PT", "$40.00")])
    text = "Billed $40.00. Total $40.00. Policy limits of $15,000 per the carrier. We demand $75,000.00."
    assert checks.amount_findings("L", text, charges, "$75,000.00", ["limits are $15,000"]) == []


def test_a_letter_without_codes_total_holds() -> None:
    charges = bills.agree([_row("Example PT", "$40.00")], [_row("Example PT", "$40.00")])
    found = checks.amount_findings("L", "No totals here.", charges, "x", [])
    assert [f["code"] for f in found] == [checks.TOTAL_NOT_CODES]


def test_a_placeholder_a_reference_tag_or_a_system_word_holds() -> None:
    for words in ("Date of loss [INSERT DATE].", "PROTO:body", "Per the digest, she fell.", "See result.json."):
        assert [f["code"] for f in checks.system_findings("L", [words])] == [checks.SYSTEM_WORD], words
    assert checks.system_findings("L", ["She was treated at Example Imaging."]) == []


def test_tokens_never_written_and_tokens_left_hold() -> None:
    found = checks.token_findings("L", {"missing": ["[CARRIER]"]}, "Dear [CLIENT],")
    assert [f["code"] for f in found] == [checks.TOKEN_NOT_PLACED, checks.TOKEN_LEFT]


def test_a_deliverable_missing_under_its_name_holds() -> None:
    assert [f["code"] for f in checks.deliverable_findings({"Demand.x.docx"}, ["Demand.y.docx"])] == [
        checks.DELIVERABLE_MISSING
    ]


def test_a_gap_line_contradicting_the_bills_holds() -> None:
    rows = [{"provider": "Example PT", "named_in": [F], "found": False}]
    found = checks.gap_findings(rows, [_row("Example PT", "$5.00")])
    assert [f["code"] for f in found] == [checks.GAP_CONTRADICTS_BILLS]


def test_the_demand_figure_passes_even_when_a_disputed_charge_was_read_at_the_same_amount() -> None:
    """A disputed amount is never allowed as a charge, but the figure the request names and code's own total
    are code's, and stay allowed whatever a read said about some charge."""
    charges = bills.agree(
        [_row("Example PT", "$40.00"), _row("Example Spine", "$15,000.00", "02/01/2026")],
        [_row("Example PT", "$40.00"), _row("Example Spine", "$15,040.00", "02/01/2026")],
    )
    text = "Example PT billed $40.00. Total $40.00. We demand $15,000.00."
    assert checks.amount_findings("L", text, charges, "$15,000.00", []) == []
    # The disputed amount as a charge still holds the letter.
    held = checks.amount_findings("L", text + " Example Spine billed $15,040.00.", charges, "$15,000.00", [])
    assert [f["code"] for f in held] == [checks.AMOUNT_NOT_ADMITTED]
