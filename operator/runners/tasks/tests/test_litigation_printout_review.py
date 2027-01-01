"""The court-dates recipe's review findings (PR #4357), each as the case that
showed it: the discovery task keeps its breakdown, the read-back reads each
case on its own pages, the firm's sections read the discovery the task holds,
sourced dates, one event one row, a recipe that never refuses a task, and the
no-suit line. Invented data only; each test failed on the first commit."""

from __future__ import annotations

import copy
import datetime as dt
import json
import re
from pathlib import Path
from typing import Any

import pytest

from tasks.litigation import courtdates, firm, layout, printout, printpage, upcomingpage
from tasks.litigation.courtdates import STAFF
from litigation_testkit import firm_data

FIX = Path(__file__).parent / "fixtures" / "litigation_printout" / "today.json"
FIXTURE = json.loads(FIX.read_text())
AS_OF = dt.date.fromisoformat(FIXTURE["as_of"])

#: The recipe the commit's own tests call the firm's (FIRM_RECIPE), verbatim.
FIRM_RECIPE: dict[str, Any] = {
    "title": "Upcoming Dates",
    "sections": ["dates", "defendants", "disc_responses_due", "depositions"],
    "sourced_dates": True,
    "no_suit": "No complaint filed (settled before suit)",
    "dates": {"next_row": False, "label_column": False, "kinds": ["trial", "msc", "cmc", "mediation", "hearing"]},
    "defendants": {"columns": ["Defendant", "FILED", "Sent out for service", "Served", "Answered"]},
}


def _lay(**body: Any) -> layout.Layout:
    assert layout.validate(body) == []
    return layout.of({layout.KEY: body})


def _shown(name: str) -> list[dict[str, Any]]:
    return copy.deepcopy(FIXTURE["cases"][name]["shown"])


def _build(tmp_path: Path, ms: list[dict[str, Any]], lay: layout.Layout) -> tuple[Path, str]:
    out = tmp_path / "x.pdf"
    printout.build(ms, out, AS_OF, layout=lay)
    return out, "\f".join(printout.text_of(out))


def _d12_case() -> dict[str, Any]:
    """A read 12-section discovery with one sourced due date and one deposition notice."""
    m = _shown("discovery12")[0]
    secs = m["discovery12"]["sections"]
    first = next(k for k, v in secs.items() if v)
    secs[first][0]["due"] = {"date": "2027-01-25", "source": {"name": "RFP.pdf"}}
    secs["depositions"] = [{
        "item": "Notice of deposition of plaintiff", "direction": "Served on client", "party": "Def",
        "served": {"date": "2026-11-20", "source": {"name": "Depo notice.pdf"}},
        "due": {"date": "2027-02-10", "source": {"name": "Depo notice.pdf"}},
        "response": {"date": None, "source": None}, "extension": {"date": None, "source": None}, "notes": "",
    }]  # fmt: skip
    return m


# ---- 1. one recipe governs both PDFs: the discovery task's PDF loses its discovery ----------------
def test_the_firm_recipe_does_not_strip_the_discovery_breakdown_from_the_discovery_task(tmp_path: Path):
    """discovery12/run.py builds its PDF with layout.for_firm(self.firm), the same
    recipe as the status list. The firm's recipe leaves out "discovery", so the
    discovery task's print-out has no discovery, and its read-back skips the check."""
    m = _d12_case()
    lay = _lay(**FIRM_RECIPE)
    out, text = _build(tmp_path, [m], lay)
    lost = "Discovery (12 sections)" not in text
    passed = printout.check(out, [m], lay) == []
    assert not (lost and passed), "the discovery breakdown is gone and the read-back passes"


# ---- 2. the read-back passes while the PDF is wrong ---------------------------------------------
def test_the_read_back_catches_a_dropped_discovery_table(tmp_path: Path, monkeypatch):
    """The Discovery table's dates are the 12-section dates, which the
    discovery section also prints; the check searches the whole document, so the
    table can vanish and the check still passes. (Its heading is missed.)"""
    m = _d12_case()
    lay = _lay(sections=["dates", "discovery", "disc_responses_due"])
    monkeypatch.setattr(upcomingpage, "discovery_html", lambda *_a: "")  # a build that drops the table
    out, _text = _build(tmp_path, [m], lay)
    assert printout.check(out, [m], lay) != []


def test_the_read_back_reads_a_case_on_its_own_pages(tmp_path: Path):
    """check() docstring: "printed on that case's pages". It tests ``str(d) in whole``."""
    shown = _shown("merged")
    lay = layout.DEFAULT
    out, text = _build(tmp_path, shown, lay)
    other = next(m for m in shown if m["number"] == "1001")
    planted = copy.deepcopy(shown)
    tgt = next(m for m in planted if m["number"] != "1001" and (m.get("court_dates") or {}).get("rows") is not None)
    date_only_on_1001 = other["court_dates"]["rows"][0][1]["date"]
    tgt["court_dates"]["rows"].append(
        ["Hearing", {"date": date_only_on_1001, "time": "", "what": "x", "source": STAFF}]
    )
    assert printout.check(out, planted, lay) != [], "a date missing from its case passes because another case prints it"


# ---- 3. "Not in file" printed where the task holds the value ------------------------------------
def test_depositions_read_the_depositions_the_task_holds(tmp_path: Path):
    """No code writes m["depositions"]; the 12-section read has a depositions
    section, printed on the same page. The Depositions table says Not in file
    in all six cells regardless."""
    m = _d12_case()
    cells = [c for r in upcomingpage.depo_rows(m) for c in r[1:3]]
    assert cells and set(cells) != {layout.NOT_IN_FILE}


def test_disc_responses_due_reads_the_status_list_block(tmp_path: Path):
    """d12_held() reads status_rows; the Discovery table must too, or a due date
    the discovery section prints is reported as Not in file."""
    m = _shown("discovery12")[0]
    m["discovery12"]["status_rows"] = [{
        "item": "Form Interrogatories Set One", "direction": "Served on client", "party": "Def",
        "served": {"date": None, "source": None}, "due": {"date": "2027-01-30", "source": {"name": "FROG.pdf"}},
        "response": {"date": None, "source": None}, "extension": {"date": None, "source": None}, "notes": "",
    }]  # fmt: skip
    assert any("2027-01-30" in r[4] for r in upcomingpage.disc_rows(m)[0])


def test_an_unread_discovery_is_not_reported_as_not_in_file():
    """A declined or unread 12-section read prints Not in file under Disc
    Responses Due: a finding that nothing was due, from a read that never happened."""
    m = _shown("discovery12")[0]
    m["discovery12"] = {"declined": True, "read": False, "sections": {}}
    html = upcomingpage.discovery_html(m, printpage.esc, printpage.table)
    assert layout.NOT_IN_FILE not in html


def test_a_served_date_with_no_named_paper_is_not_called_not_in_file(tmp_path: Path):
    """The fixture's own defendants carry a Served date with no source; under
    sourced_dates the cell reads Not in file, i.e. "no service" to the reader."""
    m = next(x for x in _shown("merged") if x["number"] == "1001")
    lay = _lay(sourced_dates=True, defendants={"columns": ["Defendant", "Served"]})
    _out, text = _build(tmp_path, [m], lay)
    assert "2026-02-01" in text  # Def One served 2026-02-01 (no source in the data)


# ---- 4. sourced_dates on: every held date prints, never bare ----------------------------------------
@pytest.mark.parametrize(
    "where, patch",
    [
        ("complaint filed", lambda m: m.update(complaint_filed={"date": "2026-01-07"})),
        ("sent out for service", lambda m: m["defendants"][0].update(sent_for_service={"date": "2026-01-08"})),
        (
            "status-list discovery",
            lambda m: m.update(discovery_propounded=[{"set": "One", "served_on": "Def", "date": "2026-01-09"}]),
        ),
    ],
)
def test_sourced_dates_print_every_held_date_with_its_source_or_say_none(tmp_path: Path, where: str, patch):
    """Changed by the lead's ruling (option B): a held date is never hidden. It
    prints, and under sourced_dates never bare. Changed again by the re-review:
    a date with a Source column of its own (sent out for service, discovery)
    says it there, once; one without (complaint filed) says it inline."""
    m = copy.deepcopy(next(x for x in _shown("merged") if x["number"] == "1001"))
    patch(m)
    want = {
        "complaint filed": "2026-01-07",
        "sent out for service": "2026-01-08",
        "status-list discovery": "2026-01-09",
    }
    lay = _lay(sourced_dates=True, sections=["dates", "defendants", "discovery"])
    _out, text = _build(tmp_path, [m], lay)
    d = want[where]
    text = " ".join(text.split())
    said = rf"{d}\s*\(?source not recorded"
    assert re.search(said, text), f"{where}: the held date is hidden or unlabelled"
    assert len(re.findall(d, text)) == len(re.findall(said, text)), f"{where}: a bare date printed under sourced_dates"


# ---- 5. next_row off: an untimed next date swallowed by another event's all-day row ---------------
def test_next_row_off_keeps_the_papers_trial_when_an_all_day_mediation_shares_its_day(tmp_path: Path):
    """The dedupe keys on (date, time). A papers-only next date has time "" and
    is dropped against ANY all-day row on its day; here an all-day mediation
    (which also clears the disagreement flag, so no "Court papers say" row)."""
    m = copy.deepcopy(next(x for x in _shown("merged") if x["number"] == "1001"))
    m.pop("court_dates", None)
    m["next_court_date"] = {"date": "2027-03-01", "event": "Jury trial", "source": {"name": "Minute order.pdf"}}
    events = [{"startTime": "2027-03-01T00:00:00", "allDay": True, "subject": "MEDIATION", "isDeleted": False,
               "ltb": False, "reading": {"is": "mediation", "itself": True, "off": False, "moved": False, "who": ""}}]  # fmt: skip
    shown = courtdates.shown([m], {str(m["matter_id"]): events}, AS_OF)
    assert not shown[0]["court_dates"]["flag"]
    lay = _lay(dates={"next_row": False})
    _out, text = _build(tmp_path, shown, lay)
    assert "Jury trial" in text, "the next court date (the trial) is gone; only the mediation row prints"


# ---- 6. layout validation -------------------------------------------------------------------------
def test_a_bad_printout_recipe_does_not_refuse_every_litigation_task():
    """A recipe problem is a config_missing failure of every status list and
    discovery task (__main__.py, litigation_work_kind._inputs_error), not a printout
    that falls back to the default."""
    assert firm.validate(firm_data(printout={"title": ""})) == []


def test_an_empty_printout_key_is_the_default():
    """``printout:`` with nothing under it is YAML null: refused, and the kind of work with it."""
    assert firm.validate(firm_data(printout=None)) == []


def test_the_firm_recipe_survives_the_pretrial_kind():
    """PR #4350 moves pretrial/readiness conferences out of "hearing" into a new
    "pretrial" kind. A kinds list is an allow-list, so the firm recipe (no
    "pretrial") then drops every pretrial conference row, and the read-back agrees.
    Today a recipe that names "pretrial" refuses the whole firm file instead."""
    assert layout.validate({"dates": {"kinds": ["trial", "pretrial"]}}) == []


# ---- 7. no_suit: firm text asserted of every Not filed case ---------------------------------------
def test_the_no_suit_line_does_not_say_settled_of_a_case_still_open(tmp_path: Path):
    m = copy.deepcopy(next(x for x in _shown("merged") if x["number"] == "1006"))
    assert m["case_status"]["value"] == "Not filed"
    m["notes"] = "Demand out; negotiating with the carrier."
    _out, text = _build(tmp_path, [m], _lay(no_suit=FIRM_RECIPE["no_suit"]))
    assert "settled before suit" not in text
