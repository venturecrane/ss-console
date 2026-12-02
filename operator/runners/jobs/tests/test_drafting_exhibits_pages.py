"""The exhibit build, PR 1 ($0, dark): every page read and decided by code.

Answer key written before the builder starts (plan "The Operator produces the
exhibits with every response to requests for production", sections "The
design" and "Examples"). Names the builder fills in: module
``jobs.drafting.exhibits``; ``read_pages(data, firm_data, facts)`` returns one
row per page of every file placed in an exhibit (``id``, ``page`` 1-based,
``sha256`` of the source file, ``whose`` in ``WHOSE``, ``kind`` in ``KINDS``);
``decide(data, rows, firm_data)`` returns the rows each with ``decision`` in
``DECISIONS`` and writes the page map ``exhibit_plan.load`` reads. The client's
date of birth reaches the job's facts as ``client_dob`` (ISO date). Every
value is invented (``exhibits_build_kit``).
"""

from __future__ import annotations

from pathlib import Path

import pytest

import exhibits_build_kit as K
from jobs.drafting import response_scope as rs

WHOSE = {"client", "other", "unconfirmed"}
KINDS = {
    "record", "firm_paper", "authorization", "cover", "vendor_index", "correspondence",
    "recorded_statement", "invoice", "blank", "duplicate",
}  # fmt: skip
DECISIONS = {"keep", "leave_out", "keep_named", "leave_out_named", "needs_read"}
LEFT = {"leave_out", "leave_out_named"}


@pytest.fixture
def main(tmp_path: Path) -> tuple[K.Matter, dict]:
    m = K.make(tmp_path, K.main_files())
    return m, K.by_page(K.decided(m))


# ---- the firm switch and the facts ---------------------------------------------------------------


def test_build_is_one_optional_boolean_in_the_exhibit_table():
    assert rs.validate({"exhibits": {**K.TABLE, "build": True}}) == []
    assert rs.validate({"exhibits": {**K.TABLE, "build": False}}) == []
    assert rs.validate({"exhibits": K.TABLE}) == []  # today's firm file reads as before
    assert rs.validate({"exhibits": {**K.TABLE, "build": "yes"}})


def test_the_clients_date_of_birth_reaches_the_facts_from_the_contact():
    from jobs.demand import facts

    class Client:
        def get(self, path: str, **_p):
            if path == "/matters/m1":
                return {"id": "m1", "number": "M-0001", "clientIds": ["c1"]}
            if path.startswith("/contacts/c1"):
                return {"person": {"firstName": "Avery", "lastName": "Testerman", "birthDate": "1981-03-14T00:00:00"}}
            return {}

    got = facts.from_client(Client(), "m1", dob=True)
    assert got["client_dob"] == K.CLIENT_DOB_ISO and got["client_name"] == "Avery Testerman"
    # A job that builds no exhibits writes exactly the facts it wrote before (lead's ruling, 2026-12-02).
    plain = facts.from_client(Client(), "m1")
    assert "client_dob" not in plain and plain == {k: v for k, v in got.items() if k != "client_dob"}


# ---- every page gets one row ---------------------------------------------------------------------


def test_every_page_of_every_placed_file_has_one_row_in_the_closed_lists(main):
    m, rows = main
    placed = {fid: f for fid, f in m.files.items() if fid not in {"6"}}  # 6: the firm's never row
    want = {(fid, n) for fid, f in placed.items() for n in range(1, len(f.pages) + 1)}
    assert set(rows) == want
    for r in rows.values():
        assert r["whose"] in WHOSE and r["kind"] in KINDS and r["decision"] in DECISIONS, r
        assert r["sha256"] == m.sha[str(r["id"])]


# ---- whose page (code half) ------------------------------------------------------------------------


def test_a_page_with_another_persons_date_of_birth_is_left_out(main):
    _m, rows = main
    assert rows[("1", 10)]["whose"] == "other" and rows[("1", 10)]["decision"] in LEFT


def test_a_page_with_only_another_persons_record_number_is_left_out(main):
    _m, rows = main
    assert rows[("1", 11)]["whose"] == "other" and rows[("1", 11)]["decision"] in LEFT


def test_another_persons_page_inside_a_document_the_clients_pages_dominate_goes_to_the_look(tmp_path):
    """Code never leaves such a page out (4 hand-kept pages, 2026-12-02): with
    no look it is unconfirmed and kept and named; the look decides it in a job
    (``main`` applies ``K.look``). A chart wholly another person's stays
    another person's by code."""
    m = K.make(tmp_path, K.main_files())
    rows = K.by_page(K.decided(m, looks={}))
    for n in (10, 11):
        assert rows[("1", n)]["whose"] == "unconfirmed" and rows[("1", n)]["decision"] == "keep_named"
    assert all(rows[("2", n)]["whose"] == "other" and rows[("2", n)]["decision"] in LEFT for n in range(1, 6))


def test_a_document_wholly_another_persons_has_no_kept_page(main):
    """Example 2: a chart whose every page names another patient and date of birth."""
    _m, rows = main
    got = [rows[("2", n)] for n in range(1, 6)]
    assert all(r["whose"] == "other" and r["decision"] in LEFT for r in got)


def test_a_name_variant_alone_never_excludes(main):
    """A different middle initial with the client's date of birth is the client;
    a maiden surname with nothing else is kept (confirmed or kept and named)."""
    _m, rows = main
    assert rows[("1", 12)]["whose"] == "client" and rows[("1", 12)]["decision"] == "keep"
    assert rows[("1", 13)]["whose"] != "other" and rows[("1", 13)]["decision"] in K.KEPT_EITHER_WAY


def test_a_page_code_cannot_tie_to_anyone_is_kept_and_named_never_left_out(main):
    """Example 5, code half: a statement carrying only an account number."""
    _m, rows = main
    r = rows[("4", 2)]
    assert r["whose"] == "unconfirmed" and r["decision"] == "keep_named"


def test_the_clients_own_pages_are_kept(main):
    _m, rows = main
    for key in [("1", 4), ("1", 5), ("3", 1), ("3", 2), ("4", 1), ("7", 1)]:
        assert rows[key]["whose"] == "client" and rows[key]["decision"] == "keep", (key, rows[key])


# ---- what kind of page (code half) ----------------------------------------------------------------


def test_a_fax_cover_and_an_e_signed_authorization_are_left_out_and_the_firms_letter_kept_and_named(main):
    """Example 3, keep by default (2026-12-02)."""
    _m, rows = main
    assert [rows[("1", n)]["kind"] for n in (1, 2, 3)] == ["cover", "firm_paper", "authorization"]
    assert [rows[("1", n)]["decision"] for n in (1, 2, 3)] == ["leave_out", "keep_named", "leave_out"]
    assert rows[("1", 4)]["kind"] == "record"


def test_an_interior_vendor_index_run_and_a_blank_are_left_out_and_a_repeated_page_is_kept(main):
    """Page 6 has page 5's words: one repeated page is the client's record, not
    a second scan (the duplicate rule's tests are at the end of this file)."""
    _m, rows = main
    assert rows[("1", 6)]["kind"] == rows[("1", 5)]["kind"] == "record"
    assert rows[("1", 6)]["decision"] == "keep"
    assert rows[("1", 7)]["kind"] == rows[("1", 8)]["kind"] == "vendor_index"
    assert rows[("1", 9)]["kind"] == "blank"
    assert all(rows[("1", n)]["decision"] in LEFT for n in (7, 8, 9))


def test_every_decision_on_the_clients_chart_is_the_answer_key(main):
    _m, rows = main
    got = {n: rows[("1", n)]["decision"] for n in K.CHART_DECISIONS}
    want = {n: (LEFT if d == "leave_out" else {d}) for n, d in K.CHART_DECISIONS.items()}
    assert [n for n in got if got[n] not in want[n]] == [], got


def test_the_firms_request_packet_is_kept_and_named_never_left_out(main):
    """A request letter and a release naming the firm: text alone cannot tell
    them from the 55 pages the hand kept with the same words (2026-12-02)."""
    _m, rows = main
    assert [rows[("5", n)]["kind"] for n in (1, 2)] == ["firm_paper", "firm_paper"]
    assert [rows[("5", n)]["decision"] for n in (1, 2)] == ["keep_named", "keep_named"]
    assert [rows[("8", n)]["decision"] for n in (1, 2)] == ["leave_out", "leave_out"]


# ---- the narrow leave-out rules, each with the page it must not take ---------------------------------


def test_a_bill_billed_to_the_firm_is_kept_and_named_even_from_a_vendor(tmp_path):
    """Re-read 2026-12-02 (NEW-3): a lien provider bills the firm for the
    client's care, so "invoice, billed to the firm" left the client's bills
    out unnamed. FALSIFIER: with ``invoice`` in ``exhibits.LEAVE_OUT`` the lien
    bill is ``leave_out``. A records vendor's invoice is kept named too, until
    the firm's page rules name that vendor (next test)."""
    rows = _one(tmp_path, [K.record(1), K.lien_bill(), K.vendor_invoice(), K.record(2)])
    assert [(rows[("1", p)]["kind"], rows[("1", p)]["decision"]) for p in (2, 3)] == [
        ("invoice", "keep_named"), ("invoice", "keep_named")]  # fmt: skip


def test_a_vendor_invoice_named_by_the_firms_rule_leaves_and_the_lien_bill_stays(tmp_path):
    rule = {"class": "vendor_invoice", "lines": 3, "labels_all": ["EXAMPLE RECORDS RETRIEVAL", "INVOICE"]}
    body = K.firm()
    body["response_scope"]["exhibits"]["pages"] = [rule]
    assert rs.validate(body["response_scope"]) == []
    chart = K.File("1", "Valley Ortho records.pdf", "/Medical/Valley Ortho", "medical_records",
                   [K.record(1), K.lien_bill(), K.vendor_invoice(), K.record(2)])  # fmt: skip
    rows = K.by_page(K.decided(K.make(tmp_path, [chart]), body))
    assert rows[("1", 3)]["kind"] == "vendor_invoice" and rows[("1", 3)]["decision"] == "leave_out"
    assert rows[("1", 2)]["decision"] == "keep_named"


def test_q_and_a_pages_inside_a_chart_never_take_the_chart_out(tmp_path):
    """Re-read 2026-12-02 (NEW-2): two "Q: / A:" intake pages made a whole
    chart a recorded statement, left out unread and unnamed. Now a document
    is a statement only when such pages are most of it; otherwise they are
    kept and named. FALSIFIER: the old any-two-pages rule leaves all 8 out."""
    pages = [K.record(n) for n in range(1, 7)]
    pages[2:4] = [K.intake_qa(1), K.intake_qa(2)]
    rows = _one(tmp_path, pages)
    assert [rows[("1", p)]["decision"] for p in range(1, 7)] == [
        "keep", "keep", "keep_named", "keep_named", "keep", "keep"]  # fmt: skip
    assert {rows[("1", p)]["kind"] for p in (3, 4)} == {"question_answer"}


def test_q_and_a_pages_beside_scans_never_make_the_scans_a_statement(tmp_path):
    """Re-read round 5: the share was taken of readable pages only, so a chart
    of scans with 3 typed pages, 2 of them Q/A, became a statement and its
    scans were never read. FALSIFIER: dividing by readable pages leaves every
    page out and clears the scans' reads."""
    pages = [K.SCANNED] * 6 + [K.intake_qa(1), K.intake_qa(2), K.record(1)]
    rows = _one(tmp_path, pages)
    assert {rows[("1", p)]["kind"] for p in (7, 8)} == {"question_answer"}
    assert all(rows[("1", p)]["decision"] == "needs_read" for p in range(1, 7))


def test_a_document_of_mostly_q_and_a_pages_is_still_a_recorded_statement(tmp_path):
    rows = _one(tmp_path, [K.statement_title(), *[K.statement_page(n) for n in range(1, 4)]])
    assert {r["decision"] for r in rows.values()} == {"leave_out"}
    assert {r["kind"] for r in rows.values()} == {"recorded_statement"}


def test_another_patients_faxed_chart_naming_the_firm_is_looked_at_and_left_out(tmp_path):
    """Re-read 2026-12-02 (NEW-1): the look ran only on kind ``record``, so a
    page code called ``firm_paper`` (a fax header naming the firm) was kept
    on that label, never looked at. FALSIFIER: with the look limited to
    ``record`` both pages are ``keep_named`` firm paper."""
    rows = _one(tmp_path, [K.record(1), K.faxed_other_chart(2), K.faxed_other_chart(3), K.record(2)])
    assert [(rows[("1", p)]["kind"], rows[("1", p)]["whose"], rows[("1", p)]["decision"]) for p in (2, 3)] == [
        ("firm_paper", "other", "leave_out_named")
    ] * 2


@pytest.mark.parametrize(
    "page, kind",
    [
        (K.fax_cover(), "cover"),
        (K.bare_fax_cover(), "cover"),
        (K.esign_authorization(), "authorization"),
        (K.titled_authorization(), "authorization"),
        (K.intentionally_blank(), "blank"),
        (K.word_index(1), "vendor_index"),
    ],
)
def test_each_narrow_rule_leaves_its_page_out(tmp_path, page, kind):
    """At the document's end: a blank page inside a kept document stays with it
    (``exhibits.inside_blanks``, tests/test_drafting_exhibits_inside_blanks.py)."""
    rows = _one(tmp_path, [K.record(1), K.record(2), page])
    assert rows[("1", 3)]["kind"] == kind and rows[("1", 3)]["decision"] == "leave_out", rows[("1", 3)]
    assert rows[("1", 1)]["decision"] == rows[("1", 2)]["decision"] == "keep"


@pytest.mark.parametrize(
    "page, what",
    [
        (K.letter_naming_a_fax(), "a letter whose body names a fax cover sheet (3 hand-kept pages)"),
        (K.letter_with_fax_label(), "a letter page whose letterhead labels its fax number (rehearsal 2)"),
        (K.authorization().replace(K.FIRM_NAME, "the requesting party"), "a release without the narrow title"),
        (K.typed_invoice(), "an invoice not billed to the firm"),
        (K.record(3) + "The rest of this page is intentionally left blank.\n", "a record ending in a blank notice"),
        (K.provider_letter(), "a provider's letter"),
    ],
)
def test_a_page_near_a_narrow_rule_is_kept(tmp_path, page, what):
    rows = _one(tmp_path, [K.record(1), page, K.record(2)])
    assert rows[("1", 2)]["decision"] in K.KEPT_EITHER_WAY, (what, rows[("1", 2)])


def test_a_blank_page_that_prints_only_its_footer_is_blank(tmp_path):
    """Rehearsal 2 (2026-12-02): a blank page carrying only the record's print
    footer (the client's name, a page counter) was confirmed the client's and
    kept unnamed. A one-line note with a header word and no counter is a page."""
    footer = f"Printed 05/02/2026 10:14  {K.CLIENT}  DOB {K.CLIENT_DOB}  Page 3 of 9\n"
    banner = "05/02/2026 10:14 FAX FROM: VALLEY ORTHO HIM  P.004/009\n"
    note = "Patient sent home at 10:14 with ice and rest.\n"
    rows = _one(tmp_path, [K.record(1), note, K.record(2), footer, banner + footer])  # blanks at the end
    for n in (4, 5):
        assert rows[("1", n)]["kind"] == "blank" and rows[("1", n)]["decision"] == "leave_out", rows[("1", n)]
    assert rows[("1", 2)]["kind"] != "blank" and rows[("1", 2)]["decision"] in K.KEPT_EITHER_WAY


def test_a_recorded_statement_is_left_out_whole_title_page_too(tmp_path):
    """Two pages of question-and-answer lines make the whole document a
    statement (15 pages, 0 kept by the hand); one such page in a record is kept."""
    m = K.make(tmp_path, [
        K.File("1", "Valley Ortho records.pdf", "/Medical/Valley Ortho", "medical_records",
               [K.record(1), K.statement_page(9), K.record(2)]),
        K.File("3", "Desert Imaging report.pdf", "/Medical/Desert Imaging", "medical_records",
               [K.statement_title(), K.statement_page(1), K.statement_page(2)]),
    ])  # fmt: skip
    rows = K.by_page(K.decided(m))
    assert all(rows[("3", n)]["kind"] == "recorded_statement" and rows[("3", n)]["decision"] == "leave_out"
               for n in (1, 2, 3))  # fmt: skip
    assert all(rows[("1", n)]["decision"] in K.KEPT_EITHER_WAY for n in (1, 2, 3))


# ---- a page with no usable text needs a paid read (PR 2) --------------------------------------------


@pytest.mark.parametrize(
    "spec, what",
    [
        ([K.record(1), K.garbled(), K.record(2)], "a garbled text layer"),
        ([K.record(1), K.SCANNED, K.record(2)], "a scanned page in the client's chart (example 4)"),
    ],
)
def test_a_page_without_usable_text_is_needs_read_never_kept_or_left_out(tmp_path, spec, what):
    m = K.make(tmp_path, [K.File("1", "Valley Ortho records.pdf", "/Medical/Valley Ortho", "medical_records", spec)])
    rows = K.by_page(K.decided(m))
    assert rows[("1", 2)]["decision"] == "needs_read", what
    assert rows[("1", 1)]["decision"] == rows[("1", 3)]["decision"] == "keep"


def test_an_image_file_is_needs_read(tmp_path):
    m = K.make(tmp_path, [K.File("9", "scene photo 1.jpg", "/Photos", "photographs", blob=K.jpg())])
    rows = K.by_page(K.decided(m))
    assert list(rows) == [("9", 1)] and rows[("9", 1)]["decision"] == "needs_read"


def test_a_blank_page_is_not_mistaken_for_a_scan(main):
    """No text and no picture is blank; no text over a picture is a read."""
    _m, rows = main
    assert rows[("1", 9)]["decision"] != "needs_read"


# ---- a second copy is a repeated file or a long repeated run, never repeated words ---------------------


def _form() -> str:
    """A provider's form whose printed words are the same at every visit."""
    return (
        "VALLEY ORTHOPAEDICS CLINIC - PAIN QUESTIONNAIRE\n"
        f"Patient: {K.CLIENT}   DOB: {K.CLIENT_DOB}   MRN: {K.CLIENT_MRN}\n"
        "Rate your pain today. Mark the areas that hurt. Describe what makes it better or worse.\n"
        "Patient signature ____________________   Date ____________\n"
    )


def _one(tmp_path: Path, pages: list) -> dict:
    chart = K.File("1", "Valley Ortho records.pdf", "/Medical/Valley Ortho", "medical_records", pages)
    return K.by_page(K.decided(K.make(tmp_path, [chart])))


def test_two_pages_with_the_same_form_words_and_different_values_are_both_kept(tmp_path):
    """Defect 1 (2026-12-01): a text-equality rule dropped 316 pages the hand key
    kept. Pages 3 and 9 print the same form; what was filled in differs."""
    pages: list = [K.record(n) for n in range(1, 11)]
    pages[2], pages[8] = K.Stamped(_form(), seed=3), K.Stamped(_form(), seed=9)
    rows = _one(tmp_path, pages)
    for n in (3, 9):
        assert rows[("1", n)]["kind"] == "record" and rows[("1", n)]["decision"] == "keep", rows[("1", n)]


def test_repeated_pages_inside_a_document_are_kept_however_long_the_run(tmp_path):
    """A run of identical pages took out 10 pages the hand kept (2026-12-02):
    repeated pages are the client's record."""
    run = [K.record(p) for p in range(1, 8)]
    rows = _one(tmp_path, [*run, K.record(40), *run])
    assert all(r["kind"] == "record" and r["decision"] == "keep" for r in rows.values()), rows


def test_a_whole_document_whose_pages_print_the_same_is_a_second_copy(tmp_path):
    """Different bytes (a later page differs nowhere in its picture), the same
    page fingerprints in the same order: the second whole file is left out."""
    pages = [K.record(7), K.record(8)]
    m = K.make(tmp_path, [
        K.File("3", "Desert Imaging report.pdf", "/Medical/Desert Imaging", "medical_records", pages),
        K.File("13", "Desert Imaging report (2).pdf", "/Medical/Desert Imaging", "medical_records",
               [*pages, K.BLANK][:2]),
        K.File("14", "Desert Imaging part.pdf", "/Medical/Desert Imaging", "medical_records", [K.record(7)]),
    ])  # fmt: skip
    rows = K.by_page(K.decided(m))
    assert [rows[("3", p)]["decision"] for p in (1, 2)] == ["keep", "keep"]
    assert all(rows[("13", p)]["kind"] == "duplicate" for p in (1, 2))
    assert rows[("14", 1)]["decision"] == "keep"  # part of a document is not a whole second copy


def test_a_byte_identical_rescan_of_a_file_is_left_out_and_the_first_file_kept(tmp_path):
    pages = [K.record(7), K.record(8)]
    m = K.make(tmp_path, [
        K.File("3", "Desert Imaging report.pdf", "/Medical/Desert Imaging", "medical_records", pages),
        K.File("13", "Desert Imaging report (2).pdf", "/Medical/Desert Imaging", "medical_records", pages),
    ])  # fmt: skip
    assert m.sha["3"] == m.sha["13"]
    rows = K.by_page(K.decided(m))
    assert [rows[("3", p)]["decision"] for p in (1, 2)] == ["keep", "keep"]
    assert all(rows[("13", p)]["kind"] == "duplicate" and rows[("13", p)]["decision"] in LEFT for p in (1, 2))


def test_a_scanned_rescan_needs_no_read(tmp_path):
    """A second copy of a scanned file is left out without a paid read; the first copy is still read."""
    pages = [K.SCANNED, K.record(8)]
    m = K.make(tmp_path, [
        K.File("3", "Desert Imaging scan.pdf", "/Medical/Desert Imaging", "medical_records", pages),
        K.File("13", "Desert Imaging scan (2).pdf", "/Medical/Desert Imaging", "medical_records", pages),
    ])  # fmt: skip
    rows = K.by_page(K.decided(m))
    assert rows[("3", 1)]["decision"] == "needs_read" and rows[("13", 1)]["decision"] == "leave_out"


def test_two_different_scans_drawn_as_forms_are_not_copies_of_each_other(tmp_path):
    """Rehearsal 2 (2026-12-02): a scanner that draws each page as a form
    wrapping its picture gave every page the same print, so a second scanned
    file of the same length was left out as a copy of the first (10 pages the
    hand kept). Different pictures are different pages; the same file's bytes
    are still a copy."""
    one, two = K.form_scan_pdf(1, 5), K.form_scan_pdf(2, 5)
    m = K.make(tmp_path, [
        K.File("3", "Desert Imaging scan.pdf", "/Medical/Desert Imaging", "medical_records", blob=one),
        K.File("13", "Desert Imaging scan B.pdf", "/Medical/Desert Imaging", "medical_records", blob=two),
        K.File("14", "Desert Imaging scan (2).pdf", "/Medical/Desert Imaging", "medical_records", blob=one),
    ])  # fmt: skip
    rows = K.by_page(K.decided(m))
    assert len([k for k in rows if k[0] == "13"]) == 5
    assert all(rows[("13", p)]["kind"] != "duplicate" for p in range(1, 6)), rows
    assert all(rows[("14", p)]["kind"] == "duplicate" for p in range(1, 6))


def test_a_low_text_page_equal_to_an_earlier_one_is_never_a_duplicate(tmp_path):
    sig = "Patient signature on file. Reviewed by front desk staff.\n"  # over the old rule's 40 characters
    rows = _one(tmp_path, [K.record(1), sig, K.record(2), sig, K.record(3)])
    for n in (2, 4):
        assert rows[("1", n)]["kind"] != "duplicate" and rows[("1", n)]["decision"] not in LEFT, rows[("1", n)]


def test_two_scans_whose_pictures_cannot_be_followed_are_never_copies_of_each_other(tmp_path):
    """Review round 8: a picture name that does not resolve printed as a shared
    "?", so two different damaged scans of the same length printed the same and
    the second was left out as a copy, silently. FALSIFIER: the old print
    leaves file 13 out as a duplicate."""
    from jobs.matter import pdf

    one, two = K.unresolved_scan_pdf("first", 2), K.unresolved_scan_pdf("second", 2)
    assert one != two
    a, b = tmp_path / "a.pdf", tmp_path / "b.pdf"
    a.write_bytes(one)
    b.write_bytes(two)
    assert not set(pdf.page_prints(a)) & set(pdf.page_prints(b))
    m = K.make(tmp_path / "m", [
        K.File("3", "Clinic scan.pdf", "/Medical/Clinic", "medical_records", blob=one),
        K.File("13", "Clinic scan B.pdf", "/Medical/Clinic", "medical_records", blob=two),
    ])  # fmt: skip
    rows = K.by_page(K.decided(m))
    assert all(rows[("13", p)]["kind"] != "duplicate" for p in (1, 2)), rows


def test_a_page_whose_form_draws_an_unresolved_name_prints_as_its_own(tmp_path):
    """Review round 8: a name that does not resolve INSIDE a drawn form gives
    the page a print no other page has, in the same file or another.
    FALSIFIER: hashed as a shared "?", every such page prints the same."""
    from jobs.matter import pdf

    a, b = tmp_path / "a.pdf", tmp_path / "b.pdf"
    a.write_bytes(K.unresolved_form_scan_pdf("first", 3))
    b.write_bytes(K.unresolved_form_scan_pdf("second", 3))
    prints = pdf.page_prints(a) + pdf.page_prints(b)
    assert len(set(prints)) == 6
