"""Every gate can fail: one passing matter, then one planted violation per rule."""

from __future__ import annotations

import copy
import datetime as dt

import pytest

from litigation_testkit import make_inputs
from tasks.litigation import gates, vocab
from tasks.litigation.firm import load

TODAY = dt.date(2026, 10, 7)


def src(fid: str = "f1", name: str = "POS Delta.pdf") -> dict:
    return {"file_id": fid, "name": name, "doc_date": None}


def good() -> dict:
    return {
        "matter_id": "m1",
        "number": "100001",
        "responsible": "Alpha Example",
        "case_status": {"value": vocab.ACTIVE, "source": src("f0", "Complaint.pdf")},
        "complaint_filed": {"date": "2026-03-02", "source": src("f0", "Complaint.pdf")},
        "next_court_date": {"date": "2026-11-20", "event": "CMC", "source": src("f2", "Notice of CMC.pdf")},
        "defendants": [
            {
                "name": "Delta Example",
                "status": vocab.ANSWERED,
                "served": {"date": "2026-04-10", "method": "personal", "source": src()},
                "answered": {"date": "2026-04-30", "source": src("f3", "Answer.pdf")},
                "sent_for_service": {"date": "2026-03-20", "source": src("f6", "Service request.pdf")},
                "flags": [],
            }
        ],
        "discovery_propounded": [
            {
                "set": "Form interrogatories, set one",
                "served_on": "Delta Example",
                "date": "2026-06-01",
                "source": src("f4", "FROGS.pdf"),
            }
        ],
        "discovery_served_on_client": [],
        "matter_flags": [],
        "integrity": [],
        "settlement_reviewed": [],
    }


FILES = {"m1": {"f0", "f1", "f2", "f3", "f4", "f5", "f6"}}
TEXTS = {
    "f6": "Please serve the summons and complaint on Delta Example. Sent March 20, 2026",
    "f0": "COMPLAINT filed 03/02/2026",
    "f1": "served on April 10, 2026",
    "f2": "CMC set for 11/20/2026",
    "f3": "Answer filed 4/30/2026",
    "f4": "served 06/01/2026",
}


def run(ms, saved=None, hits=None, discovery=True):
    return gates.run(
        ms,
        today=TODAY,
        files=FILES,
        saved=saved or {"m1": {}},
        text_of=lambda mid, fid: TEXTS.get(fid),
        hits=hits or {},
        discovery=discovery,
    )


def test_a_clean_matter_passes():
    assert run([good()]) == {"passed": True, "issues": {}, "notes": {}}


def _set(m, path, value):
    *head, last = path
    cur = m
    for k in head:
        cur = cur[k]
    cur[last] = value
    return m


CASES = [
    ("case status not normalized", ("case_status", "value"), "Open-ish"),
    ("no responsible person", ("responsible",), ""),
    ("future date", ("defendants", 0, "served", "date"), "2027-01-01"),
    ("date not YYYY-MM-DD", ("complaint_filed", "date"), "3/2/2026"),
    ("next court date is in the past (active case)", ("next_court_date", "date"), "2026-09-01"),
    ("defendant status not normalized", ("defendants", 0, "status"), "Answered (probably)"),
    ("date without source", ("defendants", 0, "answered", "source"), None),
    ("case status without source", ("case_status", "source"), None),
    ("answer date but status says no answer", ("defendants", 0, "status"), vocab.SERVED_NO_ANSWER),
    ("served date but status says not served", ("defendants", 0, "status"), vocab.NOT_SERVED),
    # 2026-11-02: "Served, no answer in file" beside its own "default entered" note.
    (
        gates.NOTE_RULE,
        ("defendants", 0),
        {
            "name": "Delta Example",
            "status": vocab.SERVED_NO_ANSWER,
            "served": {"date": "2026-04-10", "method": "personal", "source": src()},
            "answered": {"date": None, "source": None},
            "sent_for_service": {"date": "2026-03-20", "source": src("f6", "Service request.pdf")},
            "flags": ["Default entered 2026-06-01."],
        },
    ),
    ("em dash in text", ("matter_flags",), ["served — no answer"]),
    ("source is not a file on the matter", ("complaint_filed", "source"), src("zz", "Elsewhere.pdf")),
    ("future date", ("discovery_propounded", 0, "date"), "2026-12-01"),
    # The sent-out-for-service date is judged like every other date (2026-10-24).
    ("future date", ("defendants", 0, "sent_for_service", "date"), "2027-01-01"),
    ("date not YYYY-MM-DD", ("defendants", 0, "sent_for_service", "date"), "3/20/2026"),
    ("date without source", ("defendants", 0, "sent_for_service", "source"), None),
    ("source is not a file on the matter", ("defendants", 0, "sent_for_service", "source"), src("zz", "Else.pdf")),
    # A status marked derived must be what its events give (2026-11-05).
    (
        gates.DERIVED_RULE,
        ("defendants", 0),
        {
            "name": "Delta Example",
            "status": vocab.D_DISMISSED,
            "status_from": vocab.FROM_DERIVED,
            "served": {"date": "2026-04-10", "method": "personal", "source": src()},
            "answered": {"date": "2026-04-30", "source": src("f3", "Answer.pdf")},
            "flags": [],
        },
    ),
    # Every dated event is judged like every other date (2026-11-05).
    ("future date", ("defendants", 0, "dismissed"), {"date": "2027-01-01", "source": src()}),
    ("date not YYYY-MM-DD", ("defendants", 0, "settled"), {"date": "3/20/2026", "source": src()}),
    ("date without source", ("defendants", 0, "default_entered"), {"date": "2026-05-01", "source": None}),
    ("source is not a file on the matter", ("defendants", 0, "dropped"), {"date": "2026-05-01", "source": src("zz")}),
]


@pytest.mark.parametrize("rule,path,value", CASES)
def test_each_rule_refuses_its_violation(rule, path, value):
    m = _set(copy.deepcopy(good()), path, value)
    g = run([m])
    assert not g["passed"] and rule in g["issues"], g


#: Absences (2026-12-03 Upcoming Dates spec): each held the whole list; each now
#: passes, named under the note that it printed as "Not in file".
ABSENT = [
    ("filed case with no complaint date", ("complaint_filed", "date"), None),
    ("no defendants", ("defendants",), []),
    ("answered but no answer date", ("defendants", 0, "answered"), {"date": None, "source": None}),
]


@pytest.mark.parametrize("rule,path,value", ABSENT)
def test_an_absence_prints_not_in_file_and_does_not_hold(rule, path, value):
    m = _set(copy.deepcopy(good()), path, value)
    g = run([m])
    assert g["passed"] and rule not in g["issues"], g
    assert g["notes"][gates.PRINTED_NOT_IN_FILE][rule], g
    assert set(gates.ABSENT_RULES) == {r for r, _p, _v in ABSENT}


def test_a_duplicate_matter_is_refused():
    assert "duplicate matter" in run([good(), good()])["issues"]


def test_a_uim_only_matter_needs_no_complaint_date():
    m = good()
    m["complaint_filed"] = {"date": None, "source": None}
    m["defendants"][0].update(
        status=vocab.UIM, answered={"date": None, "source": None}, served={"date": None, "source": None}
    )
    assert "filed case with no complaint date" not in run([m])["issues"]


def test_an_unclear_case_status_is_not_a_filed_case():
    """2026-10-14 A&P proof: a minor's-compromise matter with no complaint was
    read "Unclear" and the whole 16-matter list was held for a complaint date.
    Unclear reaches the firm as unclear; a status that claims filing still
    needs its date."""
    m = good()
    m["complaint_filed"] = {"date": None, "source": None}
    m["case_status"] = {"value": vocab.UNCLEAR, "detail": "no complaint in the file", "source": None}
    assert "filed case with no complaint date" not in run([m])["notes"].get(gates.PRINTED_NOT_IN_FILE, {})
    m["case_status"] = {"value": vocab.SETTLED_OWED, "source": src("f0", "Complaint.pdf")}
    # A status that claims filing, with no complaint date: the date prints "Not in file".
    assert "filed case with no complaint date" in run([m])["notes"][gates.PRINTED_NOT_IN_FILE]


def test_a_save_date_the_document_does_not_carry_is_refused():
    m = good()
    m["defendants"][0]["served"]["date"] = "2026-04-11"  # the day Smokeball saved the POS
    g = run([m], saved={"m1": {"f1": {"2026-04-11"}}})
    assert "date is the Smokeball save date, not in the document" in g["issues"]
    # the same date is fine when the document itself carries it
    TEXTS["f1b"] = "served on 04/11/2026"
    FILES["m1"].add("f1b")
    m["defendants"][0]["served"]["source"] = src("f1b")
    assert run([m], saved={"m1": {"f1b": {"2026-04-11"}}})["passed"]


def test_an_unreadable_file_must_be_named_on_the_matter():
    m = good()
    m["integrity"] = [{"file_id": "f5", "name": "Old answer.doc", "problem": "doc_unreadable"}]
    assert "unreadable or missing file not named on the matter" in run([m])["issues"]
    m["matter_flags"] = ["The file 'Old answer.doc' could not be read; it could not be checked."]
    assert run([m])["passed"]


def test_an_unresolved_settlement_hit_is_refused_on_an_open_matter(tmp_path):
    firm = load(make_inputs(tmp_path / "in"))
    hits = {"m1": gates.settlement_hits({"f5": "Good news: the case has settled for the policy limit."}, firm)}
    assert hits == {"m1": ["f5"]}
    assert "settlement-scan hit not resolved" in run([good()], hits=hits)["issues"]
    m = good()
    m["settlement_reviewed"] = [{"file_id": "f5", "finding": "a different case"}]
    assert run([m], hits=hits)["passed"]
    closed = good()
    closed["case_status"]["value"] = vocab.DISMISSED
    assert "settlement-scan hit not resolved" not in run([closed], hits=hits)["issues"]


@pytest.mark.parametrize(
    "text,what",
    [
        ("served, see 4de824d4 for proof", "hex id"),
        ("confirmed on second read", "internal process wording"),
        ("the verifier disagreed", "internal process wording"),
        ("download returns NoSuchKey", "storage error"),
        ("see results.json", "internal file name"),
        ("per [doc 12]", "doc reference"),
        ("body was cp1252", "encoding jargon"),
        ("Normalized status note: x", "status-note jargon"),
        ("served — no answer", "em dash"),
        ("id 11111111-1111-4111-8111-111111111111", "uuid"),
    ],
)
def test_the_leak_scan_finds_each_kind_in_a_built_workbook(tmp_path, text, what):
    from openpyxl import Workbook

    wb = Workbook()
    wb.active.append(["Notes"])
    wb.active.append([text])
    p = tmp_path / "w.xlsx"
    wb.save(p)
    assert what in [w for _c, w, _m in gates.leak_scan(p)]


def test_the_leak_scan_passes_plain_client_copy(tmp_path):
    from openpyxl import Workbook

    wb = Workbook()
    wb.active.append(["Served 2026-04-10 (personal), Case No. CV-0001, CMC 11/20/2026"])
    p = tmp_path / "w.xlsx"
    wb.save(p)
    assert gates.leak_scan(p) == []


# ---- the sent-out date (2026-10-24) and the court-only gates (2026-10-23) ---------------
def test_a_sent_date_that_is_the_save_date_and_not_in_its_document_is_refused():
    m = good()
    m["defendants"][0]["sent_for_service"]["date"] = "2026-03-21"
    g = run([m], saved={"m1": {"f6": {"2026-03-21"}}})
    assert ("100001", "Delta Example: sent for service", "2026-03-21") in g["issues"][
        "date is the Smokeball save date, not in the document"
    ]


def test_sent_after_served_is_a_note_never_a_hold():
    """Re-service makes papers going out after a service date legitimate."""
    m = good()
    m["defendants"][0]["sent_for_service"]["date"] = "2026-05-01"
    TEXTS["f6r"] = "Please re-serve Delta Example. Sent May 1, 2026"
    FILES["m1"].add("f6r")
    m["defendants"][0]["sent_for_service"]["source"] = src("f6r")
    g = run([m])
    assert g["passed"], g
    assert g["notes"] == {
        "sent out for service after the service date (re-service?)": [
            ("100001", "Delta Example", "2026-05-01", "2026-04-10")
        ]
    }


def test_a_defendant_never_read_for_its_sent_date_passes():
    m = good()
    del m["defendants"][0]["sent_for_service"]
    assert run([m])["passed"]


def test_a_court_only_list_does_not_judge_discovery_it_did_not_read():
    """2026-10-23: most items holding a court-only list were discovery values
    the run did not read and the list did not show."""
    m = good()
    m["discovery_propounded"][0]["date"] = "2026-12-01"  # future
    m["discovery_propounded"].append({"set": "RFP", "served_on": "Delta", "date": "2026-06-02", "source": None})
    full = run([m])
    assert {"future date", "date without source"} <= set(full["issues"])
    assert run([m], discovery=False)["passed"]
    # A discovery source off the matter is not judged either; a court value still is.
    m["discovery_propounded"][1]["source"] = src("zz", "Else.pdf")
    assert run([m], discovery=False)["passed"]
    m["complaint_filed"]["date"] = "2027-01-01"
    assert "future date" in run([m], discovery=False)["issues"]


@pytest.mark.parametrize(
    "text,iso,expected",
    [
        ("Executed on January __12__, 2026 at Exampletown", "2026-01-12", True),  # a blank filled by hand
        ("Executed on April 21 2026", "2026-04-21", True),  # a comma the OCR dropped
        ("Dated: 4/21/2026", "2026-04-21", True),
        ("Executed on January 12 20261", "2026-01-12", False),  # a digit runs on: not this date
        ("Executed on January 13, 2026", "2026-01-12", False),
        ("Date: Mon, 12 Jan 2026 09:14:03 -0800", "2026-01-12", True),  # an email header
        ("Sent: 05 Mar 2026", "2026-03-05", True),
        ("Received 12-Jan-2026 by the server", "2026-01-12", True),
        ("Date: Mon, 12 Jan 2027", "2026-01-12", False),
        # A different day never passes as the cited one: no digit may touch a match.
        ("Date: Wed, 21 Jan 2026", "2026-01-01", False),
        ("Received 21-Jan-2026", "2026-01-01", False),
        ("Filed 11/2/2026", "2026-01-02", False),
        ("Filed 1 1 / 2 / 2 0 2 6", "2026-01-02", False),  # spaced characters, squeezed
        ("Date: Thu, 1 Jan 2026", "2026-01-01", True),
    ],
)
def test_text_carries_a_hand_filled_or_comma_dropped_date(text, iso, expected):
    assert gates.text_carries(text, iso) is expected
