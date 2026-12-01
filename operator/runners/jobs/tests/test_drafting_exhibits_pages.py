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


def test_an_interior_vendor_index_run_a_blank_and_a_duplicate_scan_are_left_out(main):
    _m, rows = main
    assert rows[("1", 6)]["kind"] == "duplicate" and rows[("1", 5)]["kind"] == "record"  # the first copy stays
    assert rows[("1", 7)]["kind"] == rows[("1", 8)]["kind"] == "vendor_index"
    assert rows[("1", 9)]["kind"] == "blank"
    assert all(rows[("1", n)]["decision"] in LEFT for n in (6, 7, 8, 9))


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
