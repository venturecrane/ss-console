"""The firm's recipe for the court-dates PDF (``litigation/layout.py``,
``printout`` in ``litigation-firm.yaml``). Invented data only.

The falsifier: with no recipe the PDF's text is the text the print-out made
before the recipe existed, captured from that code for the saved fixtures
(``fixtures/litigation_printout/today.json``)."""

from __future__ import annotations

import copy
import datetime as dt
import json
from pathlib import Path
from typing import Any

import pytest
import yaml

from tasks.litigation import firm, layout, printout, printpage, printreplay
from tasks.litigation.courtdates import STAFF
from litigation_testkit import firm_data

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "litigation_printout" / "today.json").read_text())
AS_OF = dt.date.fromisoformat(FIXTURE["as_of"])


def _case(name: str) -> dict[str, Any]:
    return copy.deepcopy(FIXTURE["cases"][name])


def _lay(**body: Any) -> layout.Layout:
    assert layout.validate(body) == []
    return layout.of({layout.KEY: body})


def _text(tmp_path: Path, shown: list[dict[str, Any]], lay: layout.Layout = layout.DEFAULT, note: str = "") -> str:
    out = tmp_path / "x.pdf"
    printout.build(shown, out, AS_OF, discovery_note=note, layout=lay)
    return "\f".join(printout.text_of(out))


def _page(text: str, number: str) -> str:
    """One case's text: every page whose heading is that case's."""
    pages = [p for p in text.split("\f") if p.startswith(f"{number} ")]
    assert pages, number
    return "\n".join(pages)


def _matter(shown: list[dict[str, Any]], number: str) -> dict[str, Any]:
    return next(m for m in shown if m["number"] == number)


# ---- the default is today's print-out ----------------------------------------------------------
@pytest.mark.parametrize("name", sorted(FIXTURE["cases"]))
@pytest.mark.parametrize("lay", [layout.DEFAULT, layout.of({}), layout.of({layout.KEY: {}})])
def test_no_recipe_prints_exactly_what_it_printed_before(tmp_path: Path, name: str, lay: layout.Layout):
    c = _case(name)
    out = tmp_path / "x.pdf"
    printout.build(c["shown"], out, AS_OF, discovery_note=c["discovery_note"], layout=lay)
    assert printout.text_of(out) == c["text"]
    assert printout.check(out, c["shown"], lay) == []


def test_the_fixture_holds_the_duplicate_rows_the_recipe_can_remove():
    """The falsifier can fail: today's text prints the next court date twice."""
    page = "\n".join(_case("merged")["text"])
    assert page.count("Next court date") >= 2 and page.count("1/4 - Example. MSC dept 59") >= 4


# ---- each setting changes the print-out as named -------------------------------------------------
def test_the_title_heads_the_court_dates(tmp_path: Path):
    text = _text(tmp_path, _case("merged")["shown"], _lay(title="Calendar"))
    assert "\nCalendar\n" in text and "\nCourt dates\n" not in text


def test_sections_are_reordered_and_a_dated_one_is_never_dropped(tmp_path: Path):
    """A recipe orders its sections and may leave out Case notes; every section
    carrying a date (court dates, defendants, discovery) still prints, after
    the recipe's own (re-review of #4357)."""
    shown = _case("merged")["shown"]
    text = _text(tmp_path, shown, _lay(sections=["defendants", "dates"]))
    page = _page(text, "1006")
    assert page.index("Defendants") < page.index("Court dates") < page.index("\nDiscovery\n")
    assert "Case notes" not in text
    only = _page(_text(tmp_path, shown, _lay(sections=["dates"])), "1006")
    assert only.index("Court dates") < only.index("Defendants") < only.index("\nDiscovery\n")
    assert layout.Layout(sections=("case_notes",)).sections_for({}) == ("case_notes", *layout.DATED)


def test_next_row_off_prints_each_calendar_event_once(tmp_path: Path):
    shown = _case("merged")["shown"]
    lay = _lay(dates={"next_row": False})
    for m in shown:
        keys = [(r[1], r[2]) for r in printout.court_rows(m, lay)]
        assert len(keys) == len(set(keys))
    text = _text(tmp_path, shown, lay)
    msc = _page(text, "1001")
    assert msc.count("1/4 - Example. MSC dept 59") == 1 and "Next court date" not in msc
    flagged = _page(text, "1005")  # the papers' date: once, as "Court papers say"
    assert flagged.count("Order.pdf, 2026-09-01") == 1 and "Next court date" not in flagged


def test_next_row_off_still_prints_a_next_date_no_other_row_carries(tmp_path: Path):
    shown = _case("unread_calendar")["shown"]
    lay = _lay(dates={"next_row": False})
    assert [r[0] for r in printout.court_rows(shown[0], lay)] == ["Next court date"]
    papers_only = _matter(_case("merged")["shown"], "1004")
    assert [r[1] for r in printout.court_rows(papers_only, lay)] == ["2027-03-01"]
    trial_only = _lay(dates={"next_row": False, "kinds": ["trial"]})
    msc_next = _matter(_case("merged")["shown"], "1001")  # its next date is the MSC, filtered out
    assert [r[0] for r in printout.court_rows(msc_next, trial_only)] == ["Next court date", "Trial"]


def test_label_column_off_drops_the_row_names(tmp_path: Path):
    shown = _case("merged")["shown"]
    page = _page(_text(tmp_path, shown, _lay(dates={"label_column": False})), "1001")
    assert "Settlement conference" not in page and "Expert exchange" not in page
    assert "2027-01-11" in page


def test_date_order_runs_earliest_first(tmp_path: Path):
    m = _matter(_case("merged")["shown"], "1001")
    kind = [r[1] for r in printout.court_rows(m)[1:]]
    by_date = [r[1] for r in printout.court_rows(m, _lay(dates={"order": "date"}))[1:]]
    assert kind != by_date and by_date == sorted(by_date)
    page = _page(_text(tmp_path, [m], _lay(dates={"order": "date"})), "1001")
    assert page.index("MEDIATION EXAMPLE") < page.index("2/9 - Example. Trial Day 1")


def test_a_timed_event_sorts_before_an_all_day_one_on_its_day():
    m = {"court_dates": {"rows": [
        ["Discovery cutoff", {"date": "2027-01-04", "time": "", "what": "a", "source": STAFF}],
        ["Mediation", {"date": "2027-01-04", "time": "1:00 PM", "what": "b", "source": STAFF}],
        ["Trial", {"date": "2027-01-04", "time": "9:30 AM", "what": "c", "source": STAFF}],
    ]}}  # fmt: skip
    assert [r[3] for r in printout.court_rows(m, _lay(dates={"order": "date"}))] == ["c", "b", "a"]


def test_kinds_keep_only_the_named_calendar_rows(tmp_path: Path):
    shown = _case("merged")["shown"]
    page = _page(_text(tmp_path, shown, _lay(dates={"kinds": ["trial", "mediation"]})), "1001")
    assert "Trial" in page and "Mediation" in page
    assert "Discovery cutoff" not in page and "Expert exchange" not in page


def test_defendant_columns_are_filtered_and_ordered(tmp_path: Path):
    shown = _case("merged")["shown"]
    page = _page(_text(tmp_path, shown, _lay(defendants={"columns": ["Served", "Defendant"]})), "1001")
    assert "Sent out for" not in page and "Not read yet" not in page
    assert "Served\nDefendant" in page and "Def Two" in page and "2026-02-03" in page


# ---- a bad recipe prints the default and tells SMD; it never refuses the firm file ----------------
@pytest.mark.parametrize(
    "body, says",
    [
        ({"colour": "blue"}, "printout.colour: unknown key"),
        ({"sections": ["dates", "exhibits"]}, "printout.sections: unknown value 'exhibits'"),
        ({"sourced_dates": "yes"}, "printout.sourced_dates: expected true or false"),
        ({"no_suit": ""}, "printout.no_suit: expected a line of text"),
        ({"sections": ["dates", "dates"]}, "printout.sections: a value is listed twice"),
        ({"sections": []}, "printout.sections: expected a non-empty list"),
        ({"title": ""}, "printout.title: expected a line of text"),
        ({"dates": {"next_row": "no"}}, "printout.dates.next_row: expected true or false"),
        ({"dates": {"order": "time"}}, "printout.dates.order: expected one of"),
        ({"dates": {"kinds": ["trial", "deposition"]}}, "printout.dates.kinds: unknown value 'deposition'"),
        ({"dates": {"rows": 3}}, "printout.dates.rows: unknown key"),
        ({"defendants": {"columns": ["Defendant", "Phone"]}}, "printout.defendants.columns: unknown value 'Phone'"),
        ({"defendants": []}, "printout.defendants: expected a map"),
        ("all", "printout: expected a map"),
    ],
)
def test_a_bad_recipe_prints_the_default_and_names_its_problem(body: Any, says: str):
    data = firm_data(printout=body)
    problems = layout.refused(data)
    assert any(p.startswith(says) for p in problems), problems
    assert firm.validate(data) == []  # the status list still runs
    assert layout.of(data) == layout.DEFAULT


def test_a_refused_recipe_is_logged_and_raises_smds_alert():
    logged: list[str] = []
    bad = firm.LitigationFirm(root=Path("."), data=firm_data(printout={"sections": ["dates", "exhibits"]}))
    stats = printout.refused_note(bad, logged.append)
    assert stats["recipe_refused"] and "exhibits" in logged[0]
    assert printout.alerts(stats) == ["stage_refused"]
    good = firm.LitigationFirm(root=Path("."), data=firm_data(printout={"title": "Dates"}))
    assert printout.refused_note(good, logged.append) == {} and printout.alerts({}) == [] and len(logged) == 1


def test_a_kind_split_out_of_a_listed_one_prints_under_it():
    """``pretrial`` (PR #4350) is accepted with or without the code that
    makes it, and an older recipe listing only ``hearing`` keeps it."""
    assert layout.validate({"dates": {"kinds": ["trial", "pretrial"]}}) == []
    old = layout.Layout(kinds=("trial", "hearing"))
    assert old.kind_kept("pretrial") and old.kind_rank("pretrial") == old.kind_rank("hearing") == 1
    assert not layout.Layout(kinds=("trial",)).kind_kept("pretrial")
    assert layout.Layout(kinds=("pretrial", "hearing")).kind_rank("pretrial") == 0


def test_a_good_recipe_passes_the_firm_file():
    body = {"title": "Dates", "sections": ["dates", "defendants"],
            "dates": {"next_row": False, "label_column": False, "order": "date", "kinds": ["trial"]},
            "defendants": {"columns": ["Defendant"]}}  # fmt: skip
    assert firm.validate(firm_data(printout=body)) == []
    got = layout.for_firm(firm.LitigationFirm(root=Path("."), data=firm_data(printout=body)))
    assert got.sections == ("dates", "defendants") and got.kinds == ("trial",) and not got.next_row


# ---- the read-back follows the recipe ---------------------------------------------------------
def test_the_read_back_passes_under_a_recipe_and_fails_on_a_missing_date(tmp_path: Path):
    shown = _case("merged")["shown"]
    lay = _lay(
        sections=["dates", "case_notes"],
        dates={"next_row": False, "label_column": False, "order": "date", "kinds": ["trial", "msc", "mediation"]},
    )
    out = tmp_path / "x.pdf"
    printout.build(shown, out, AS_OF, layout=lay)
    assert printout.check(out, shown, lay) == [] and printout.scan(out) == []
    assert printout.check(out, shown) != []  # the default recipe's rows: kinds this one leaves out
    planted = copy.deepcopy(shown)
    _matter(planted, "1001")["court_dates"]["rows"].append(
        ["Trial", {"date": "2027-05-05", "time": "", "what": "x", "source": STAFF}]
    )
    assert any("dates are not printed on its pages" in p for p in printout.check(out, planted, lay))


def test_the_read_back_does_not_ask_for_a_section_the_recipe_leaves_out(tmp_path: Path):
    """Case notes, the one section carrying no date, may be left out."""
    shown = _case("merged")["shown"]
    lay = _lay(sections=["dates"])
    out = tmp_path / "x.pdf"
    printout.build(shown, out, AS_OF, layout=lay)
    assert printout.check(out, shown, lay) == []
    assert any("sections are not printed (Case notes" in p for p in printout.check(out, shown))


def test_the_discovery_task_keeps_its_breakdown_under_any_recipe(tmp_path: Path):
    c = _case("discovery12")
    lay = _lay(sections=["dates"])
    out = tmp_path / "x.pdf"
    printout.build(c["shown"], out, AS_OF, layout=lay)
    text = "\n".join(printout.text_of(out))
    assert "Discovery (12 sections)" in text and "twelve sections" in text
    assert printout.check(out, c["shown"], lay) == []


def test_the_read_back_catches_a_date_printed_twice_with_next_row_off(tmp_path: Path):
    m = _matter(_case("merged")["shown"], "1001")
    on, off = _lay(dates={"next_row": True}), _lay(dates={"next_row": False})
    out = tmp_path / "x.pdf"
    printout.build([m], out, AS_OF, layout=on)  # the Next row repeats the MSC row
    assert printout.check(out, [m], on) == []
    assert any("printed more than once" in p for p in printout.check(out, [m], off))


def test_the_read_back_reads_the_defendants_dates(tmp_path: Path):
    m = _matter(_case("merged")["shown"], "1001")
    lay = _lay(defendants={"columns": ["Defendant", "Served", "Answered"]})
    out = tmp_path / "x.pdf"
    printout.build([m], out, AS_OF, layout=lay)
    assert printout.check(out, [m], lay) == []
    planted = copy.deepcopy(m)
    planted["defendants"][1]["answered"] = {"date": "2026-04-04"}
    assert any("dates are not printed on its pages" in p for p in printout.check(out, [planted], lay))


# ---- the replay ---------------------------------------------------------------------------------
def test_the_replay_prints_counts_only(tmp_path: Path, capsys):
    shown = _case("merged")["shown"]
    data = tmp_path / "data"
    data.mkdir()
    (data / "shown.json").write_text(json.dumps(shown))
    (data / "book-printout.json").write_text(json.dumps({"as_of": AS_OF.isoformat()}))
    recipe = tmp_path / "recipe.yaml"
    recipe.write_text(yaml.safe_dump({"printout": {"dates": {"next_row": False}}}))
    rc = printout.main([str(data), "--layout", str(recipe), "--out", str(tmp_path / "out.pdf")])
    said = capsys.readouterr().out
    assert rc == 0 and (tmp_path / "out.pdf").is_file()
    got = dict(line.split(": ", 1) for line in said.strip().splitlines())
    assert got["cases"] == "7" and int(got["twice_before_once_now"]) == 4 and got["check"].startswith("ok")
    assert "v. Co" not in said and "Example" not in said


def test_the_replay_refuses_a_bad_recipe(tmp_path: Path):
    recipe = tmp_path / "recipe.yaml"
    recipe.write_text(yaml.safe_dump({"sections": ["dates", "exhibits"]}))
    with pytest.raises(SystemExit, match="unknown value 'exhibits'"):
        printreplay.load_layout(recipe)


def test_the_replay_merges_the_calendar_again_on_the_tasks_own_day():
    """The calendar is merged again with today frozen to the task's as-of day;
    a case with no final papers' date keeps the dates it printed."""
    shown = _case("merged")["shown"]
    finals = [{"matter_id": "m1", "next_court_date": {"date": None, "event": None, "source": None}}]
    cal = {"m1": [{"startTime": "2026-12-01T09:00:00", "allDay": False, "subject": "CMC", "isDeleted": False,
                   "ltb": False, "reading": {"is": "cmc", "itself": True, "off": False, "moved": False, "who": ""}}]}  # fmt: skip
    now = printreplay.remerged(shown, finals, cal, AS_OF)
    assert [r[1] for r in printout.court_rows(_matter(now, "1001"))] == ["2026-12-01", "2026-12-01"]
    assert _matter(now, "1003") == _matter(shown, "1003")
    assert printreplay.remerged(shown, finals, None, AS_OF) is shown


# ---- the firm's own layout: Upcoming Dates ------------------------------------------------------
#: The recipe a firm wrote (invented here): its kinds in its order, no "Next
#: court date" label, a FILED column, dates only with their source, and its own
#: two sections (``upcomingpage.py``; tested in test_litigation_printout_upcoming.py).
FIRM_RECIPE: dict[str, Any] = {
    "title": "Upcoming Dates",
    "sections": ["dates", "defendants", "disc_responses_due", "depositions"],
    "sourced_dates": True,
    "no_suit": "No complaint filed (settled before suit)",
    "dates": {"next_row": False, "label_column": False, "kinds": ["trial", "msc", "cmc", "mediation", "hearing"]},
    "defendants": {"columns": ["Defendant", "FILED", "Sent out for service", "Served", "Answered"]},
}


def _sourced_case(**kw: Any) -> dict[str, Any]:
    m = copy.deepcopy(_matter(_case("merged")["shown"], "1001"))
    m["defendants"] = [
        {"name": "Def One", "status": "Answered", "served": {"date": "2026-02-01", "source": {"name": "POS.pdf"}},
         "answered": {"date": "2026-03-01", "source": {"name": "Answer.pdf"}}},
        {"name": "Def Two", "status": "Served", "served": {"date": "2026-02-03"}, "answered": {}},
    ]  # fmt: skip
    return {**m, **kw}


def test_the_firms_recipe_is_a_valid_firm_file():
    assert firm.validate(firm_data(printout=FIRM_RECIPE)) == []


def test_kinds_print_in_the_recipes_order(tmp_path: Path):
    m = _matter(_case("merged")["shown"], "1001")
    lay = _lay(dates={"kinds": ["mediation", "trial", "msc"]})
    assert [r[0] for r in printout.court_rows(m, lay)[1:]] == ["Mediation", "Trial", "Settlement conference"]
    page = _page(_text(tmp_path, [m], lay), "1001")
    assert (
        page.index("MEDIATION EXAMPLE") < page.index("2/9 - Example. Trial Day 1") < page.rindex("1/4 - Example. MSC")
    )


def test_the_filed_column_is_the_complaints_filing_date(tmp_path: Path):
    """The firm's second markup (2026-12-03): FILED is the complaint's filing date."""
    m = _sourced_case()
    page = _page(_text(tmp_path, [m], _lay(defendants={"columns": ["Defendant", "FILED"]})), "1001")
    assert "FILED" in page and page.count("2026-01-02 (Complaint.pdf)") >= 2 and "Defendant\nstatus" not in page
    bare = _page(_text(tmp_path, [{**m, "complaint_filed": {}}], _lay(defendants={"columns": ["Defendant", "FILED"]})),
                 "1001")  # fmt: skip
    assert "Def One\nNot in file\nDef Two\nNot in file" in bare  # the task holds no filing date


def test_a_date_prints_only_with_its_source(tmp_path: Path):
    """A held date always prints: with its paper, or saying none is named."""
    m = _sourced_case(complaint_filed={"date": "2026-01-02"})
    m["court_dates"]["rows"].append(["Hearing", {"date": "2027-06-06", "time": "", "what": "x", "source": ""}])
    lay = _lay(sourced_dates=True, defendants={"columns": ["Defendant", "Served"]})
    rows = printout.court_rows(m, lay)
    assert [r[1::3] for r in rows if r[0] == "Hearing"] == [["2027-06-06", "source not recorded"]]
    page = _page(_text(tmp_path, [m], lay), "1001")
    assert "2026-02-01 (POS.pdf)" in page and "2026-02-03 (source not recorded)" in page
    assert "2026-01-02 (source not recorded)" in page  # Complaint filed, no paper named: still printed
    assert "Not in file" not in page


def _not_filed(notes: str, settled: bool = False) -> dict[str, Any]:
    m = copy.deepcopy(_matter(_case("merged")["shown"], "1006"))
    if settled:  # a recorded settlement: each defendant's status
        m["defendants"] = [{**d, "status": "Settled"} for d in m["defendants"]] or [
            {"name": "Def", "status": "Settled"}
        ]
    return {**m, "complaint_filed": {}, "notes": notes}


def test_the_no_suit_line_prints_only_for_a_case_settled_before_suit(tmp_path: Path):
    line = FIRM_RECIPE["no_suit"]
    lay = _lay(no_suit=line)
    settled, open_ = _not_filed("Release signed.", settled=True), _not_filed("Demand out to the carrier.")
    assert printpage.suit_line(settled, lay) == line
    assert printpage.suit_line(open_, lay) == "No complaint filed"
    # Words in the notes never make the line (re-review of #4357): only a recorded settlement does.
    assert printpage.suit_line(_not_filed("Settled before suit; release signed."), lay) == "No complaint filed"
    assert printpage.suit_line(_not_filed("Not settled yet."), lay) == "No complaint filed"
    assert printpage.suit_line(settled, layout.DEFAULT) == ""  # no recipe: nothing new
    filed = _matter(_case("merged")["shown"], "1006")  # a complaint date: no line
    assert printpage.suit_line(filed, lay) == ""
    assert _text(tmp_path, [settled], lay).count(line) == 1


def test_the_firms_recipe_prints_and_reads_back(tmp_path: Path):
    shown = _case("merged")["shown"]
    lay = _lay(**FIRM_RECIPE)
    out = tmp_path / "x.pdf"
    printout.build(shown, out, AS_OF, layout=lay)
    text = "\f".join(printout.text_of(out))
    assert "Upcoming Dates" in text and "Next court date" not in text and "Court papers say" not in text
    assert "Defendant\nstatus" not in text and "Case notes" not in text
    assert "\nDiscovery\n" in text  # it carries dates: no recipe drops it (re-review of #4357)
    assert "2027-01-11" not in _page(text, "1001")  # a discovery cutoff: not one of the firm's kinds
    assert printout.check(out, shown, lay) == [] and printout.scan(out) == []
