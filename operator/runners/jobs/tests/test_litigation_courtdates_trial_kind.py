"""Trial is the kind only when trial is the event (``litigation/courtdates.py``).

2026-12-03: any calendar entry containing "trial" read as the trial, so a
"Pre-Trial Conference", "Trial Readiness Conference", "Trial Call" or "Trial
continued to 3/1" printed as the case's trial date; and "Pretrial Conference",
"PTC", "TRC" and "FSC" read as no court date at all. The rule is the same for
every firm. Synthetic wordings only.
"""

from __future__ import annotations

import datetime as dt
import json

import pytest

from jobs.litigation import courtdates as cd

TODAY = dt.date(2026, 12, 3)


def ev(subject: str, *, all_day: bool = False, ltb: bool = False, start: str = "2027-01-12T08:30:00") -> dict:
    if all_day:
        start = start[:10] + "T00:00:00"
    return {"startTime": start, "allDay": all_day, "subject": subject, "isDeleted": False, "ltb": ltb}


#: Read as the trial before the fix.
WAS_TRIAL = (
    "Pre-Trial Conference",
    "Pre Trial Conference",
    "1/12 - Example. Pre-Trial Conference dept 9",
    "Trial Readiness Conference",
    "Trial Call",
    "Trial continued to 3/1",
    "Trial was continued to 3/1",
    "Continuance of Trial",
    "Jury Trial Readiness Conference",
)

#: No court date at all before the fix.
WAS_NONE = (
    "Pretrial Conference",
    "PTC",
    "1/12 - Example. PTC dept 9",
    "TRC",
    "FSC",
    "Readiness Conference",
)

#: Already a hearing by "status conference"; must stay so.
KEPT = ("Trial Status Conference", "Final Status Conference")


@pytest.mark.parametrize("subject", WAS_TRIAL + WAS_NONE + KEPT)
def test_a_court_date_that_names_trial_without_being_it_is_a_hearing(subject: str):
    assert cd.kind(ev(subject)) == "hearing"


@pytest.mark.parametrize(
    "subject",
    ("Trial", "TRIAL", "Jury Trial", "Bench Trial", "1/12 - Example. Trial Day 1 dept 9", "Jury Trial (5 days)"),
)
def test_the_trial_itself_stays_the_trial(subject: str):
    assert cd.kind(ev(subject)) == "trial"


def test_a_lawtoolbox_trial_entry_stays_the_trial_and_its_readiness_entry_is_a_hearing():
    assert cd.kind(ev("TRIAL- Trial date", all_day=True, ltb=True)) == "trial"
    assert cd.kind(ev("TRIAL- Trial Readiness Conference", all_day=True, ltb=True)) == "hearing"


def test_the_settlement_conference_before_trial_stays_the_settlement_conference():
    for subj in ("Pretrial MSC", "Pre-Trial Mandatory Settlement Conference"):
        assert cd.kind(ev(subj)) == "msc", subj


#: Reminders, deadlines and staff instructions about these events: still not a date.
NOT_A_DATE = (
    "RMDR - Pre-Trial Conference",
    "TWO WEEKS BEFORE TRIAL READINESS CONFERENCE",
    "File pretrial statement",
    "Pretrial Conference statement due",
    "Serve trial brief before FSC",
    "LD to submit PTC documents",
    "CANCELLED - Trial Call",
    "VACATED - FSC",
    "Prepare for Trial Readiness Conference",
)


@pytest.mark.parametrize("subject", NOT_A_DATE)
def test_a_reminder_or_instruction_about_them_is_still_excluded(subject: str):
    assert cd.kind(ev(subject)) is None


def test_the_trial_is_the_trial_entry_not_the_conference_before_it():
    """The shape the defect printed: a readiness conference a week before the
    trial was shown as the trial, a week early."""
    cal = [
        ev("Trial Readiness Conference", start="2027-03-01T08:30:00"),
        ev("Jury Trial", start="2027-03-08T08:30:00"),
        ev("PTC", start="2027-02-15T09:00:00"),
    ]
    got = cd.upcoming(cal, TODAY)
    assert got["trial"]["date"] == "2027-03-08"
    assert got["hearing"]["date"] == "2027-02-15"


def test_the_census_prints_counts_and_no_subject(tmp_path, capsys):
    from jobs.litigation import trial_kind_census as census

    cal = {"m1": [ev("Pre-Trial Conference"), ev("Jury Trial"), ev("PTC")], "m2": [ev("CMC"), ev("Trial Call")]}
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "calendar.json").write_text(json.dumps(cal), encoding="utf-8")
    assert census.main([str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "calendar files 1, matters 2, entries naming trial 4" in out
    assert "changed 3" in out
    assert not any(w in out for w in ("Pre-Trial", "Call", "PTC", "m1", "2027"))
