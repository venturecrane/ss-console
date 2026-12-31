"""The firm's Upcoming Dates page, as its second markup (2026-12-03) lays it
out (``layout.py``, ``upcomingpage.py``): the court dates with their Source,
a Discovery table of every written set both ways, Depositions one row per
deponent by name, and the Defendants' FILED, Sent out for service, Served and
Answered. Read from the values the status list holds (``upcoming.py``). These
tables have no Source column, so each date carries its paper inline (the
re-review of #4357). Invented data only."""

from __future__ import annotations

import copy
import datetime as dt
import json
from pathlib import Path
from typing import Any

from tasks.litigation import firm, layout, printout, printpage, upcoming, upcomingpage as up
from litigation_testkit import firm_data

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "litigation_printout" / "today.json").read_text())
AS_OF = dt.date.fromisoformat(FIXTURE["as_of"])

#: The firm's recipe (invented here): its kinds in its order, no "Next court
#: date" label, the defendants' five columns, and its two sections.
FIRM_RECIPE: dict[str, Any] = {
    "title": "Upcoming Dates",
    "sections": ["dates", "defendants", "disc_responses_due", "depositions"],
    "sourced_dates": True,
    "no_suit": "No complaint filed (settled before suit)",
    "dates": {"next_row": False, "label_column": False, "kinds": ["trial", "msc", "cmc", "mediation", "hearing"]},
    "defendants": {"columns": ["Defendant", "FILED", "Sent out for service", "Served", "Answered"]},
}
NONE: dict[str, Any] = {"date": None, "tag": None, "source": None}


def _lay(**body: Any) -> layout.Layout:
    assert layout.validate(body) == []
    return layout.of({layout.KEY: body})


def _v(date: str, tag: str = "papers", name: str = "Paper.pdf") -> dict[str, Any]:
    return {"date": date, "tag": tag, "source": {"name": name}}


def _shown(name: str) -> list[dict[str, Any]]:
    return copy.deepcopy(FIXTURE["cases"][name]["shown"])


def _m1001() -> dict[str, Any]:
    return next(m for m in _shown("merged") if m["number"] == "1001")


def _set(direction: str, set_: str, party: str, served: Any, due: Any, done: Any, kind: str = "") -> dict[str, Any]:
    return {"direction": direction, "kind": kind, "set": set_, "party": party, "served": served, "due": due,
            "responses_served": done}  # fmt: skip


def _upcoming() -> dict[str, Any]:
    """Case 1001 with the three values the status list adds (``upcoming.add``)."""
    m = _m1001()
    computed = {**_v("2026-12-31", "computed", "FROG.pdf"),
                "basis": {"served": "2026-12-01", "method": None, "rule": "30 days from service"}}  # fmt: skip
    by_mail = {**_v("2027-01-12", "papers", "RFP.pdf"),
               "basis": {"served": "2026-12-08", "method": "mail", "rule": "served by mail: 30 days + 5 days"}}  # fmt: skip
    firms = {**_v("2027-01-20", "Discovery Details", "Discovery Details"),
             "basis": {"served": "2026-12-10", "method": None, "rule": "the firm's entry on Discovery Details"}}  # fmt: skip
    m["discovery"] = {"details_read": True, "rows": [
        _set("received", "Form Interrogatories Set One", "Def One", _v("2026-12-01", "file name"), computed, NONE),
        _set("propounded", "Set Two", "Def Two", _v("2026-12-08"), by_mail, _v("2027-01-10"), kind="Document Production"),
        _set("received", "Special Interrogatories Set One", "Def Two", _v("2026-12-10", "Discovery Details"), firms,
             NONE),
    ]}  # fmt: skip
    m["depositions"] = {"calendar_read": True, "details_read": True, "rows": [
        {"deponent": "Pat Plaintiff", "role": "plaintiff", "date_set": _v("2027-02-02", "calendar"),
         "date_taken": NONE, "transcript_in": NONE},
        {"deponent": "Def One", "role": "defendant", "date_set": NONE, "date_taken": _v("2026-11-15", "calendar"),
         "transcript_in": _v("2026-11-30", "file saved date")},
        {"deponent": "Wes Witness", "role": "witness", "date_set": _v("2027-03-03", "calendar"),
         "date_taken": NONE, "transcript_in": NONE},
    ]}  # fmt: skip
    m["defendant_dates"] = [
        {"name": "Def One", "filed": _v("2026-01-02"), "sent_for_service": _v("2026-01-20"), "served": _v("2026-02-01"),
         "answered": NONE},
        {"name": "Def Two", "filed": _v("2026-01-02"), "sent_for_service": NONE, "served": _v("2026-02-03"),
         "answered": _v("2026-03-01")},
    ]  # fmt: skip
    return m


def _page(tmp_path: Path, ms: list[dict[str, Any]], lay: layout.Layout) -> tuple[Path, str]:
    out = tmp_path / "x.pdf"
    printout.build(ms, out, AS_OF, layout=lay)
    return out, " ".join("\n".join(printout.text_of(out)).split())


def _flat(t: str) -> str:
    return "".join(t.split())


def test_the_firms_recipe_is_a_valid_firm_file():
    assert firm.validate(firm_data(printout=FIRM_RECIPE)) == []


def test_kinds_print_in_the_recipes_order(tmp_path: Path):
    m = _m1001()
    lay = _lay(dates={"kinds": ["mediation", "trial", "msc"]})
    assert [r[0] for r in printout.court_rows(m, lay)[1:]] == ["Mediation", "Trial", "Settlement conference"]


# ---- Discovery ------------------------------------------------------------------------------------
def test_the_discovery_table_lists_every_set_both_ways():
    rows, rules = up.disc_rows(_upcoming())
    assert rows == [
        ["Received", "Form Interrogatories Set One", "Def One", "2026-12-01 (Paper.pdf)",
         "2026-12-31 (from served 2026-12-01; FROG.pdf)", "Not in file"],
        ["Propounded", "Document Production Set Two", "Def Two", "2026-12-08 (Paper.pdf)",
         "2027-01-12 (from served 2026-12-08; RFP.pdf)", "2027-01-10 (Paper.pdf)"],
        ["Received", "Special Interrogatories Set One", "Def Two", "2026-12-10 (Paper.pdf)",
         "2027-01-20 (Discovery Details)", "Not in file"],
    ]  # fmt: skip
    assert rules == ["30 days from service", "served by mail: 30 days + 5 days"]  # the firm's own entry: no rule


def test_the_discovery_table_has_no_source_column_and_one_footnote(tmp_path: Path):
    _out, text = _page(tmp_path, [_upcoming()], _lay(sections=["disc_responses_due"]))
    assert "Direction Set Party Date served Due Served" in text
    assert "2026-12-31(fromserved2026-12-01;FROG.pdf)" in _flat(text)
    note = f"{up.DUE_NOTE}: 30 days from service; served by mail: 30 days + 5 days."
    assert text.count(note) == 1


def test_a_due_date_the_task_does_not_hold_prints_not_in_file():
    m = _upcoming()
    m["discovery"]["rows"] = [_set("received", "Set One", "Def One", NONE, {**NONE, "basis": {}}, NONE)]
    assert up.disc_rows(m) == ([["Received", "Set One", "Def One", "Not in file", "Not in file", "Not in file"]], [])
    m["discovery"]["rows"] = []
    assert up.NOT_IN_FILE in up.discovery_html(m, printpage.esc, printpage.table)


# ---- Depositions ----------------------------------------------------------------------------------
def test_depositions_print_one_row_per_deponent_by_name(tmp_path: Path):
    assert up.depo_rows(_upcoming()) == [
        ["Pat Plaintiff", "2027-02-02 (Paper.pdf)", "Not in file", "Not in file"],
        ["Def One", "Not in file", "2026-11-15 (Paper.pdf)", "2026-11-30 (Paper.pdf)"],
        ["Wes Witness", "2027-03-03 (Paper.pdf)", "Not in file", "Not in file"],
    ]
    _out, text = _page(tmp_path, [_upcoming()], _lay(sections=["depositions"]))
    assert "Name Date Set Date Taken Transcript in" in text and "Plaintiff Not in file" not in text


# ---- Defendants -----------------------------------------------------------------------------------
def test_the_defendants_print_filed_sent_served_and_answered(tmp_path: Path):
    _out, text = _page(tmp_path, [_upcoming()], _lay(defendants=FIRM_RECIPE["defendants"]))
    assert "Defendant FILED Sent out for service Served Answered" in text
    flat = _flat(text)
    assert "DefOne2026-01-02(Paper.pdf)2026-01-20(Paper.pdf)2026-02-01(Paper.pdf)Notinfile" in flat
    assert "DefTwo2026-01-02(Paper.pdf)Notinfile2026-02-03(Paper.pdf)2026-03-01(Paper.pdf)" in flat


def test_a_case_without_the_status_lists_values_prints_its_own_reads(tmp_path: Path):
    """A list built before ``defendant_dates`` existed: the defendant's own values, the complaint's date for FILED."""
    _out, text = _page(tmp_path, [_m1001()], _lay(defendants=FIRM_RECIPE["defendants"]))
    flat = _flat(text)
    assert "DefOne2026-01-02(Complaint.pdf)" in flat and "2026-02-01Notinfile" in flat
    assert "DefTwo2026-01-02(Complaint.pdf)" in flat and "2026-02-032026-03-01" in flat


# ---- sources ------------------------------------------------------------------------------------
def test_every_firm_section_date_carries_its_source_under_sourced_dates(tmp_path: Path):
    """``sourced_dates``: a court date naming no paper says so in its Source
    column; every other held date carries its paper inline, or says it names
    none; none is hidden, and the read-back finds each with its source."""
    m = _upcoming()
    m["court_dates"]["rows"].append(["Hearing", {"date": "2027-06-06", "time": "", "what": "x", "source": ""}])
    m["depositions"]["rows"][0]["date_set"] = {"date": "2027-02-02", "tag": "calendar", "source": None}
    lay = _lay(**FIRM_RECIPE)
    out, text = _page(tmp_path, [m], lay)
    flat = _flat(text)
    assert "2027-02-02(sourcenotrecorded)" in flat and "2026-01-02(Complaint.pdf)" in flat
    assert "2026-11-30(Paper.pdf)" in flat and printout.check(out, [m], lay) == []


# ---- not read, and the discovery task's own read ---------------------------------------------------
def test_the_firms_sections_say_when_no_discovery_was_read(tmp_path: Path):
    lay = _lay(sections=["disc_responses_due", "depositions"])
    _out, text = _page(tmp_path, [_m1001()], lay)  # a list holding none of the values: no discovery read
    assert text.count(up.DISC_UNREAD) == 2 and "Not in file" not in text and "Date Set" not in text
    d12 = _shown("discovery12")[0]
    d12["discovery12"].update(declined=True, read=False)
    assert up.D12_DECLINED in up.discovery_html(d12, printpage.esc, printpage.table)


def test_the_firms_sections_fall_back_to_the_discovery_read():
    m = _shown("discovery12")[0]
    secs = m["discovery12"]["sections"]
    first = next(k for k, v in secs.items() if v)
    secs[first][0]["due"] = {"date": "2027-01-25", "source": {"name": "RFP.pdf"}}
    secs["depositions"] = [{"item": "Deposition of Def One", "direction": "propounded", "party": "Def One",
                            "due": {"date": "2027-02-09"}, "response": {"value": "yes", "date": "2027-02-09"}}]  # fmt: skip
    rows, _rules = up.disc_rows(m)
    assert any(r[4] == "2027-01-25 (RFP.pdf)" for r in rows)  # read from the paper, with it inline
    assert up.depo_rows(m) == [["Deposition of Def One", "2027-02-09", "2027-02-09", "Not read yet"]]


# ---- the read-back --------------------------------------------------------------------------------
def test_a_case_holding_the_values_prints_them_whatever_the_recipe(tmp_path: Path):
    """A recipe that leaves out the firm's sections: a case holding their values prints them anyway."""
    m = _upcoming()
    lay = _lay(sections=["dates"], defendants=FIRM_RECIPE["defendants"])
    assert lay.sections_for(m)[-2:] == ("disc_responses_due", "depositions")
    assert lay.sections_for(_m1001()) == ("dates", *layout.DATED[1:])
    out, _text = _page(tmp_path, [m], lay)
    assert printout.check(out, [m], lay) == []


def test_the_read_back_reads_the_firms_sections(tmp_path: Path):
    m = _upcoming()
    lay = _lay(**FIRM_RECIPE)
    out, _text = _page(tmp_path, [m], lay)
    assert printout.check(out, [m], lay) == []
    a, b, c = copy.deepcopy(m), copy.deepcopy(m), copy.deepcopy(m)
    a["discovery"]["rows"][2]["responses_served"] = _v("2027-04-04")
    b["depositions"]["rows"][0]["transcript_in"] = _v("2027-04-05")
    c["defendant_dates"][0]["answered"] = _v("2027-04-06")
    for planted in (a, b, c):
        assert any("not printed" in p for p in printout.check(out, [planted], lay)), planted["number"]


def test_the_firms_recipe_prints_and_reads_back(tmp_path: Path):
    shown = [_upcoming() if m["number"] == "1001" else m for m in _shown("merged")]
    lay = _lay(**FIRM_RECIPE)
    out = tmp_path / "x.pdf"
    printout.build(shown, out, AS_OF, layout=lay)
    text = "\f".join(printout.text_of(out))
    assert "Upcoming Dates" in text and "Next court date" not in text and "Court papers say" not in text
    assert "Defendant\nstatus" not in text and "Case notes" not in text and "Disc Responses Due" not in text
    assert printout.check(out, shown, lay) == [] and printout.scan(out) == []


# ---- the review of #4367 --------------------------------------------------------------------------
def _with_upcoming(m: dict[str, Any]) -> dict[str, Any]:
    """What the status list does to every shown matter (``upcoming.add``), with nothing read."""
    mid = str(m["matter_id"])
    upcoming.add([m], {mid: []}, {mid: []}, lambda _mid: [], lambda *_a: "", AS_OF)
    return m


def test_a_held_date_naming_no_paper_survives_the_status_list(tmp_path: Path):
    m = _m1001()
    m["defendants"] = [
        {"name": "Acme Corp", "status": "Served", "served": {"date": "2026-02-10", "method": "personal"}}
    ]
    m = _with_upcoming(m)
    assert m["defendant_dates"][0]["served"]["date"] == "2026-02-10"
    for lay in (layout.DEFAULT, _lay(**FIRM_RECIPE)):
        out, text = _page(tmp_path, [m], lay)
        assert "2026-02-10" in text and printout.check(out, [m], lay) == []
    assert "2026-02-10 (personal; source not recorded)" in _page(tmp_path, [m], _lay(**FIRM_RECIPE))[1]


def test_the_page_before_any_recipe_is_unchanged_by_the_status_lists_values(tmp_path: Path):
    m = _m1001()
    _o, before = _page(tmp_path, [copy.deepcopy(m)], layout.DEFAULT)
    after_m = _with_upcoming(m)
    out, after = _page(tmp_path, [after_m], layout.DEFAULT)
    assert after == before and printout.check(out, [after_m], layout.DEFAULT) == []
    assert layout.DEFAULT.sections_for(_upcoming()) == (*layout.DEFAULT_SECTIONS,)
    empty = {**_upcoming(), "discovery": {"rows": []}, "depositions": {"rows": []}}
    assert "depositions" not in _lay(sections=["dates"]).sections_for(empty)


def test_a_recipe_naming_the_filed_column_is_still_read():
    """A recipe written for #4357 names the column "Filed": it is read as FILED, not refused."""
    body = {"title": "Upcoming Dates", "defendants": {"columns": ["Defendant", "Served", "Filed"]}}
    assert layout.validate(body) == []
    assert _lay(**body).columns == ("Defendant", "Served", "FILED")


def test_a_due_not_worked_out_from_the_served_date_does_not_name_it():
    m = _upcoming()
    m["discovery"]["rows"][0]["due"] = {**_v("2027-02-15", "computed", "Discovery Details"),
                                        "basis": {"served": "2026-12-01", "method": None, "rule": "x"}}  # fmt: skip
    rows, rules = up.disc_rows(m)
    assert rows[0][4] == "2027-02-15 (Discovery Details)" and "x" not in rules
