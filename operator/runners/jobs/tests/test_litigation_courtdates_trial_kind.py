"""An entry's kind is its lead event's (``litigation/courtdates.py``).

2026-12-03: any calendar entry containing "trial" read as the trial, so a
"Pre-Trial Conference", "Trial Readiness Conference" or "Trial Call" printed as
the case's trial date; and "Pretrial Conference", "PTC", "TRC" and "FSC" read
as no court date at all. The kind now comes from the event the entry leads
with, by whole event phrases, the same for every firm; the pretrial conference
is its own kind (the firm's spec), and a heading that names the trial with
another event keeps the trial. Synthetic wordings only.
"""

from __future__ import annotations

import datetime as dt
import importlib.util
import json
from pathlib import Path
from types import ModuleType

import pytest

from jobs.litigation import courtdates as cd

TODAY = dt.date(2026, 12, 3)


def ev(subject: str, *, all_day: bool = False, ltb: bool = False, start: str = "2027-01-12T08:30:00") -> dict:
    if all_day:
        start = start[:10] + "T00:00:00"
    return {"startTime": start, "allDay": all_day, "subject": subject, "isDeleted": False, "ltb": ltb}


#: The pretrial conference: read as the trial, or as no court date, before the fix.
PRETRIAL = (
    "Pre-Trial Conference",
    "Pre Trial Conference",
    "Pre trial conf",
    "1/12 - Example. Pre-Trial Conference dept 9",
    "Trial Readiness Conference",
    "Jury Trial Readiness Conference",
    "Trial readiness",
    "Trial Rdns Conf",
    "Trial Call",
    "Trial-call",
    "Pretrial Conference",
    "Pre-Trial Hearing",
    "Readiness Conference",
    "Final Status Conference",
    "PTC",
    "PTC - Dept 12",
    "PTC dept 10",
    "1/12 - Example. PTC dept 9",
    "TRC",
    "FSC",
    "FSC 9:00",
    "Final Status Conference (bring exhibits)",
)


@pytest.mark.parametrize("subject", PRETRIAL)
def test_the_pretrial_conference_is_its_own_kind(subject: str):
    assert cd.kind(ev(subject)) == "pretrial"


@pytest.mark.parametrize("subject", ("Trial Status Conference", "Status Conference", "Trial Setting Conference"))
def test_a_status_or_setting_conference_is_a_hearing(subject: str):
    assert cd.kind(ev(subject)) == "hearing"


#: The trial itself, including a trial day's own notes and a heading that
#: names the trial with another event (the trial date is never lost).
TRIALS = (
    "Trial",
    "TRIAL",
    "Jury Trial",
    "Bench Trial",
    "Jury Trial (5 days)",
    "1/12 - Example. Trial Day 1 dept 9",
    "Trial confirmed",
    "Trial (confirmed)",
    "Trial continues",
    "Continued Trial",
    "Continued Jury Trial",
    "Trial Conference",
    "Trial Status",
    "Trial - Final Status",
    "Jury Trial; FSC 2/1",
    "Jury trial - day 1 of 5 (trial readiness 9am)",
    "Trial Day 2 (Trial Call)",
    "Jury Trial - FSC held 2/1",
    "PTC & Jury Trial",
    "Trial Readiness / Jury Trial",
    "FSC/Trial",
    "Trial / TRC",
    "Final Status Conf / Trial",
    "Trial, Readiness Call",
    "Case 21STCV0FSC1 trial",
    "FSC1234 Trial",
)


@pytest.mark.parametrize("subject", TRIALS)
def test_the_trial_itself_stays_the_trial(subject: str):
    assert cd.kind(ev(subject)) == "trial"


def test_a_pretrial_conference_under_a_lawtoolbox_trial_heading_is_pretrial():
    assert cd.kind(ev("TRIAL- Trial Readiness Conference", all_day=True, ltb=True)) == "pretrial"
    assert cd.kind(ev("TRIAL- PTC", all_day=True, ltb=True)) == "pretrial"


def test_a_lawtoolbox_heading_otherwise_wins():
    assert cd.kind(ev("TRIAL- Trial date", all_day=True, ltb=True)) == "trial"
    assert cd.kind(ev("TRIAL- Jury trial (ptc 2/1)", all_day=True, ltb=True)) == "trial"
    assert cd.kind(ev("TRIAL- Final Status Conference", all_day=True, ltb=True)) == "pretrial"


@pytest.mark.parametrize("subject", ("Pretrial Mediation", "Pre-trial mediation w/ Judge X", "Mediation pre-trial"))
def test_a_pretrial_mediation_is_the_mediation(subject: str):
    assert cd.kind(ev(subject)) == "mediation"


def test_the_settlement_conference_before_trial_stays_the_settlement_conference():
    for subj in (
        "Pretrial MSC",
        "Pre-Trial Mandatory Settlement Conference",
        "Settlement Conference / Trial Readiness",
    ):
        assert cd.kind(ev(subj)) == "msc", subj


#: A short spelling inside a name is not the event.
NAMES = ("Depo of TRC Construction PMK", "IME at FSC Medical", "Call PTC adjuster re offer", "Zoom w/ FSC Insurance")


@pytest.mark.parametrize("subject", NAMES)
def test_a_short_spelling_inside_a_name_is_no_court_date(subject: str):
    assert cd.kind(ev(subject)) is None


#: Reminders, deadlines, instructions and a trial date going away: not a date.
NOT_A_DATE = (
    "Trial continued to 4/5",
    "Trial continued",
    "Trial was continued to 3/1",
    "RMDR - Pre-Trial Conference",
    "TWO WEEKS BEFORE TRIAL READINESS CONFERENCE",
    "File pretrial statement",
    "Pretrial Conference statement due",
    "Serve trial brief before FSC",
    "LD to submit PTC documents",
    "PTC Brief",
    "CANCELLED - Trial Call",
    "VACATED - FSC",
    "Prepare for Trial Readiness Conference",
)


@pytest.mark.parametrize("subject", NOT_A_DATE)
def test_a_reminder_instruction_or_continuance_is_excluded(subject: str):
    assert cd.kind(ev(subject)) is None


def test_the_trial_is_the_trial_entry_not_the_conference_before_it():
    cal = [
        ev("Trial Readiness Conference", start="2027-03-01T08:30:00"),
        ev("Jury Trial", start="2027-03-08T08:30:00"),
        ev("PTC", start="2027-02-15T09:00:00"),
    ]
    got = cd.upcoming(cal, TODAY)
    assert got["trial"]["date"] == "2027-03-08"
    assert got["pretrial"]["date"] == "2027-02-15"


def test_the_pretrial_conference_is_a_court_date_and_prints_after_the_trial():
    cal = [
        ev("Hearing on Motion to Compel", start="2027-03-20T09:00:00"),
        ev("Mediation", start="2027-03-05T09:00:00"),
        ev("CMC", start="2027-03-04T09:00:00"),
        ev("MSC", start="2027-03-03T09:00:00"),
        ev("Jury Trial", start="2027-04-01T08:30:00"),
        ev("FSC", start="2027-03-02T09:00:00"),
    ]
    got = cd.merge({}, cal, TODAY)
    assert got["next"]["date"] == "2027-03-02" and "FSC" in got["next"]["event"]
    assert [label for label, _r in got["rows"]] == [
        "Trial", "Pre-trial", "Settlement conference", "Case management conference", "Mediation", "Hearing",
    ]  # fmt: skip


@pytest.mark.parametrize("later", ("PTC", "Trial Readiness Conference", "MTC"))
@pytest.mark.parametrize("earlier", ("Hearing on Motion to Compel", "Demurrer"))
def test_a_timed_hearing_later_does_not_hide_an_all_day_hearing_earlier(earlier: str, later: str):
    cal = [ev(earlier, all_day=True, start="2027-02-01"), ev(later, start="2027-03-01T09:00:00")]
    got = cd.merge({}, cal, TODAY)
    assert got["next"]["date"] == "2027-02-01"


def test_a_timed_hearing_still_outranks_an_all_day_one_on_its_own_day():
    cal = [ev("Hearing on Motion to Compel", all_day=True, start="2027-02-01"), ev("MTC", start="2027-02-01T09:00:00")]
    assert cd.upcoming(cal, TODAY)["hearing"]["time"] == "9:00 AM"


def _census() -> ModuleType:
    path = Path(__file__).parent / "tools" / "trial_kind_census.py"
    spec = importlib.util.spec_from_file_location("trial_kind_census", path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_census_prints_counts_and_no_subject(tmp_path, capsys):
    census = _census()
    cal = {"m1": [ev("Pre-Trial Conference"), ev("Jury Trial"), ev("PTC")], "m2": [ev("CMC"), ev("Trial Call")]}
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "calendar.json").write_text(json.dumps(cal), encoding="utf-8")
    assert census.main([str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "calendar files 1, matters 2, entries naming trial 4" in out
    assert "changed 3" in out
    assert not any(w in out for w in ("Pre-Trial", "Call", "PTC", "m1", "2027"))


def test_the_census_old_kind_is_the_rule_before_the_change():
    census = _census()
    assert census.OLD_SKIP.pattern != cd._SKIP.pattern  # pyright: ignore[reportPrivateUsage]
    assert census.old_kind(ev("Trial continued to 4/5")) == "trial"
    assert census.old_kind(ev("Pre-Trial Conference")) == "trial"
    assert census.old_kind(ev("PTC")) is None


def test_a_timed_pretrial_conference_later_does_not_hide_an_all_day_one_earlier():
    cal = [ev("Final Status Conference", all_day=True, start="2027-02-01"), ev("PTC", start="2027-03-01T09:00:00")]
    assert cd.upcoming(cal, TODAY)["pretrial"]["date"] == "2027-02-01"
    same = [ev("Final Status Conference", all_day=True, start="2027-02-01"), ev("FSC", start="2027-02-01T09:00:00")]
    assert cd.upcoming(same, TODAY)["pretrial"]["time"] == "9:00 AM"
