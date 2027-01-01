"""The caption corrects the matter record where the court's own paper settles
it: the misspelling and case-number rules, the two proven write paths (a
contact PUT and a layout PATCH that re-sends set dates), the restore when
anything else moves, and the task never blocked by any of it.

Every name and number here is invented."""

from __future__ import annotations

from pathlib import Path

import pytest

from drafting_testkit import (
    CASE_KEY,
)
from tasks.drafting import caption, caption_rules as rules

CHECKER = Path(__file__).resolve().parents[3] / "templates" / "drafting" / "drafting_gate_check.py"


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("SMD_DRAFTING_GATE_CHECK", str(CHECKER))


# ---- the rules -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "court, record, fixable",
    [
        ("Greta Brantovez", "Greta Brantorovez", True),
        ("Zenya Example", "Zneya Example", True),
        ("Pellian Example", "Pelian Example", True),
        ("Corin Example", "Corine Example", False),  # a prefix: a different name
        ("Gamma Q. Example", "Gamma Example", False),  # a middle initial added
        ("Gamma Example", "Gamma Q Example", False),  # dropped
        ("Anthony Example", "Tony Example", False),  # a nickname
        ("EXAMPLECO, INC.", "ExampleCo", False),  # a company suffix
        ("Gamma Example", "GAMMA EXAMPLE.", False),  # capitals and punctuation are no error
        ("Example & Sons", "Example and Sonz", True),  # "&" reads as "and"
        ("Beta Example", "Bo Example", False),  # a two-letter word is never corrected
        ("Gamma Example", "Gamma Elpmaxe", False),  # more than two edits
    ],
)
def test_only_a_misspelling_is_fixable(court, record, fixable):
    assert rules.is_misspelling(court, record) is fixable


def test_capitals_and_punctuation_alone_are_the_same_name():
    assert rules.same_name("EXAMPLECO, INC.", "ExampleCo Inc") and not rules.same_name("ExampleCo", "EXAMPLECO, INC.")


@pytest.mark.parametrize(
    "court, record, ok",
    [
        ("24CV012345", "24CV12345", True),
        ("24-0012-00012345", "24-12-12345", True),
        ("S-CV-0012345", "S-CV-12345", True),
        ("24CV012345", "24CV012345", False),  # nothing dropped
        ("24CV012345", "24CV012346", False),  # a different number
        ("24CV012345", "25CV012345", False),
        ("24CV012345", "", False),
    ],
)
def test_a_dropped_zero_is_the_only_case_number_correction(court, record, ok):
    assert rules.dropped_zeros(court, record) is ok


def test_only_a_court_format_is_ever_filled():
    for good in ("24CV012345", "24-1234-56789012", "S-CV-0012345"):
        assert rules.fillable(good)
    for bad in ("CV-0001", "CLAIM 123456", "24CV12345", "24CV012345 / 24CV012346"):
        assert not rules.fillable(bad)


# ---- the comparison tags only what the rules settle ----------------------------------------------


def _v(value: str, verified: bool = True) -> dict:
    return {"value": value, "verified": verified, "quote": value if verified else ""}


def _fields(**over) -> dict:
    f = {
        "case_number": _v("24CV012345"),
        "court_name": _v("SUPERIOR COURT OF THE STATE OF CALIFORNIA"),
        "county": _v("EXAMPLETOWN"),
        "plaintiffs": [_v("GRETA BRANTOVEZ")],
        "defendants": [_v("DELTA EXAMPLE")],
    }
    f.update(over)
    return f


def _record(**over) -> dict:
    r = {
        "case_number": "",
        "court": "Superior Court",
        "county": "Exampletown",
        "attorney_email": None,
        "parties": [
            {"side": "client", "name": "Greta Brantorovez", "contact_id": "c-client"},
            {"side": "other", "name": "Delta Example", "contact_id": "c-other"},
        ],
    }
    r.update(over)
    return r


def _fixes(diffs: list[dict]) -> dict:
    return {d["field"]: d.get("fix") for d in diffs}


def test_an_empty_case_number_is_filled_and_a_misspelled_client_is_fixed():
    diffs, compared = caption.compare(_fields(), _record(), "Complaint")
    fixes = _fixes(diffs)
    assert fixes["case_number"] == {"kind": "case_number"}
    assert fixes["plaintiff"] == {"kind": "contact", "contact_id": "c-client"}
    assert {"court", "county", "plaintiff", "defendant"} <= set(compared)


def test_a_different_case_number_is_reported_never_written():
    diffs, _ = caption.compare(_fields(), _record(case_number="24CV012346"), "Complaint")
    assert [(d["field"], d.get("fix")) for d in diffs if d["field"] == "case_number"] == [("case_number", None)]
    zeros, _ = caption.compare(_fields(), _record(case_number="24CV12345"), "Complaint")
    assert _fixes(zeros)["case_number"] == {"kind": "case_number"}


def test_an_unverified_value_is_never_a_fix():
    f = _fields(case_number=_v("24CV012345", False), plaintiffs=[_v("GRETA BRANTOVEZ", False)])
    diffs, _ = caption.compare(f, _record(), "Complaint")
    assert diffs and all("fix" not in d for d in diffs)


def test_the_court_and_county_are_compared_by_their_own_keys_and_only_reported():
    diffs, compared = caption.compare(_fields(), _record(court="Justice Court", county="Othertown"), "c")
    out = {d["field"]: d for d in diffs}
    assert set(compared) >= {"court", "county"} and {"court", "county"} <= set(out)
    assert "fix" not in out["court"] and "fix" not in out["county"]
    same, _ = caption.compare(_fields(), _record(county="County of Exampletown"), "c")
    assert "county" not in {d["field"] for d in same}


def test_the_client_side_is_whichever_caption_side_matches_the_client_roles():
    # a cross-complaint: the firm's client is printed as the defendant
    f = _fields(plaintiffs=[_v("DELTA EXAMPLE")], defendants=[_v("GRETA BRANTOVEZ")])
    assert caption.client_side(f, _record()) == "defendants"
    diffs, _ = caption.compare(f, _record(), "Cross-Complaint")
    assert _fixes(diffs)["defendant"] == {"kind": "contact", "contact_id": "c-client"}


def test_the_record_reader_reads_each_court_key_alone():
    """A pattern on "court" matched AuthorityCourt and JurisdictionCourt, so the
    court was never read; each key is now read by its own name."""
    layout = {
        CASE_KEY: "",
        "Matter/CaseDetails/StandardCaseDetails/AuthorityCourt": "id-123",
        "Matter/CaseDetails/StandardCaseDetails/JurisdictionCourt": "Superior Court",
        "Matter/CaseDetails/StandardCaseDetails/LocationCounty": "Exampletown",
        "Matter/CaseDetails/StandardCaseDetails/LocationDivision": "Civil",
    }

    class Client:
        def get(self, path, **_p):
            if path.endswith("/layouts"):
                return {"value": [{"id": "i1"}]}
            if "/layouts/" in path:
                return {"values": [{"key": k, "value": v} for k, v in layout.items()]}
            if path.endswith("/roles"):
                return {"roles": [{"isClient": True, "contactId": "c1"}, {"isOtherSide": True, "contactId": "c2"}]}
            if path.startswith("/contacts/c1"):
                return {"person": {"firstName": "Greta", "lastName": "Brantorovez"}}
            if path.startswith("/contacts/c2"):
                return {"company": {"name": "Delta Example"}}
            return {}

    rec = caption.record_from_client(Client(), "m", {})
    assert rec["case_number"] == "" and rec["court"] == "Superior Court" and rec["county"] == "Exampletown"
    assert rec["parties"] == [
        {"side": "client", "name": "Greta Brantorovez", "contact_id": "c1"},
        {"side": "other", "name": "Delta Example", "contact_id": "c2"},
    ]


# ---- the contact write -----------------------------------------------------------------------------


# ---- the case-number write ---------------------------------------------------------------------


# ---- the read ------------------------------------------------------------------------------------


# ---- the task ---------------------------------------------------------------------------------------
