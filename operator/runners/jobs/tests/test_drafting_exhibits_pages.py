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
    "record", "request_letter", "authorization", "cover", "vendor_index", "correspondence",
    "recorded_statement", "firm_invoice", "blank", "duplicate",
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

    got = facts.from_client(Client(), "m1")
    assert got["client_dob"] == K.CLIENT_DOB_ISO and got["client_name"] == "Avery Testerman"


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


def test_leading_cover_request_letter_and_authorization_are_left_out(main):
    """Example 3: the exhibit starts at the first record page."""
    _m, rows = main
    assert [rows[("1", n)]["kind"] for n in (1, 2, 3)] == ["cover", "request_letter", "authorization"]
    assert all(rows[("1", n)]["decision"] in LEFT for n in (1, 2, 3))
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


def test_a_file_of_only_the_firms_own_paper_has_no_kept_page(main):
    _m, rows = main
    for fid in ("5", "8"):
        assert [rows[(fid, n)]["kind"] for n in (1, 2)] == ["request_letter", "authorization"]
        assert all(rows[(fid, n)]["decision"] in LEFT for n in (1, 2))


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


def test_a_short_repeated_form_packet_is_kept(tmp_path):
    """The same static pages given at two visits, shorter than DUPLICATE_RUN: kept."""
    from jobs.drafting import exhibit_pages_rules as P

    packet = [K.Stamped(_form(), seed=0)] * (P.DUPLICATE_RUN - 1)
    rows = _one(tmp_path, [K.record(1), *packet, K.record(2), *packet, K.record(3)])
    assert all(r["kind"] != "duplicate" and r["decision"] == "keep" for r in rows.values()), rows


def test_a_long_repeated_run_is_a_second_copy_and_the_first_copy_stays(tmp_path):
    from jobs.drafting import exhibit_pages_rules as P

    n = P.DUPLICATE_RUN
    run = [K.record(p) for p in range(1, n + 1)]
    rows = _one(tmp_path, [*run, K.record(40), *run])
    assert all(rows[("1", p)]["decision"] == "keep" for p in range(1, n + 2))
    assert all(rows[("1", p)]["kind"] == "duplicate" and rows[("1", p)]["decision"] in LEFT
               for p in range(n + 2, 2 * n + 2))  # fmt: skip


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


def test_a_low_text_page_equal_to_an_earlier_one_is_never_a_duplicate(tmp_path):
    sig = "Patient signature on file. Reviewed by front desk staff.\n"  # over the old rule's 40 characters
    rows = _one(tmp_path, [K.record(1), sig, K.record(2), sig, K.record(3)])
    for n in (2, 4):
        assert rows[("1", n)]["kind"] != "duplicate" and rows[("1", n)]["decision"] not in LEFT, rows[("1", n)]
