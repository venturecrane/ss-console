"""The Upcoming Dates values (2026-12-03 spec): discovery responses due, both
sides, from the firm's Discovery Details screen, then the served papers, then
30 days, never a set served over 33 days ago; depositions, a plaintiff row and a
defendants row, from the calendar, the screen and the file's transcripts; and
the values that held the whole list, now cleared to print "Not in file".

Every matter, name, number and date is invented."""

from __future__ import annotations

import copy
import datetime as dt
import json
from pathlib import Path

import pytest

from tasks.litigation import courtdates, courtdays, dd_owner, depos, discdetails as dd, discsets, notinfile, respdue
from tasks.litigation import upcoming, vocab
from tasks.arrivals import ArrivalsError
from litigation_testkit import read_as

TODAY = dt.date(2026, 10, 7)
CASE = "Gamma Example v. Delta Example"


def src(fid: str, name: str) -> dict:
    return {"file_id": fid, "name": name, "doc_date": None}


def matter(**kw) -> dict:
    m = {
        "matter_id": "m1",
        "number": "100001",
        "case_name": CASE,
        "firm_role": "plaintiff",
        "defendants": [{"name": "Delta Example"}],
        "discovery_propounded": [],
        "discovery_served_on_client": [],
    }
    m.update(kw)
    return m


POS = {
    "f-mail": "RESPONSES DUE ... PROOF OF SERVICE I served the document by mail, depositing it in the United States mail.",
    "f-e": "PROOF OF ELECTRONIC SERVICE I caused the document to be served by electronic service.",
    "f-none": "Special interrogatories, set one. No proof attached.",
    # A printed form with every box: no one method.
    "f-boxes": "PROOF OF SERVICE [ ] by mail [ ] by personal service [ ] by fax",
}


def text_of(_mid: str, fid: str) -> str | None:
    return POS.get(fid)


# ---- court days ----------------------------------------------------------------------------------
def test_court_days_skip_weekends_and_judicial_holidays():
    h = courtdays.holidays(2026)
    assert dt.date(2026, 7, 3) in h  # July 4 on a Saturday: observed the Friday before
    # Thanksgiving and the day after, Native American Day, Cesar Chavez Day, Juneteenth.
    assert {dt.date(2026, 11, 26), dt.date(2026, 11, 27), dt.date(2026, 9, 25), dt.date(2026, 3, 31)} <= h
    assert dt.date(2026, 6, 19) in h
    assert dt.date(2026, 10, 12) not in h  # Columbus Day is not a judicial holiday (CCP 135)
    assert courtdays.add_court_days(dt.date(2026, 11, 25), 1) == dt.date(2026, 11, 30)
    assert courtdays.roll_forward(dt.date(2026, 10, 4)) == dt.date(2026, 10, 5)  # a Sunday


# ---- the Discovery Details screen ----------------------------------------------------------------
def test_the_screen_keys_become_rows_by_tab():
    got = dd.rows(
        {
            "Matter/DiscoveryDetails/Interrogatories[0]/Party": "Delta Example",
            "Matter/DiscoveryDetails/Interrogatories[0]/Due": "10/20/2026",
            "Matter/DiscoveryDetails/Requests for Admission[1]/Issued": "2026-09-20T00:00:00",
            "Matter/DiscoveryDetails/Depositions[0]/Court Reporter": "Example Reporting",
            "Matter/DiscoveryDetails/Interrogatories[0]/Notes": "",
            "Matter/Other/Field": "x",
        }
    )
    assert got == [
        {"tab": dd.DEPOSITIONS, "index": 0, "courtreporter": "Example Reporting"},
        {"tab": dd.INTERROGATORIES, "index": 0, "party": "Delta Example", "due": "10/20/2026"},
        {"tab": dd.ADMISSIONS, "index": 1, "issued": "2026-09-20T00:00:00"},
    ]
    assert (
        dd.to_iso("5/1/26") == "2026-05-01" and dd.to_iso("May 1, 2026") == "2026-05-01" and dd.to_iso("soon") is None
    )


class _Seat:
    def __init__(self, layouts: dict, errors: dict | None = None) -> None:
        self.layouts, self.errors, self.reads = layouts, errors or {}, []

        seat = self

        class Client:
            def get(self, path: str, **_kw):
                parts = path.split("/")
                seat.reads.append(path)
                if parts[2] in seat.errors:
                    raise seat.errors[parts[2]]
                items = seat.layouts.get(parts[2], {})
                if len(parts) == 4:
                    return {"value": [{"id": k} for k in items]}
                return {"values": [{"key": k, "value": v} for k, v in items[parts[4]].items()]}

        self.client = Client()


def test_the_screen_read_is_cached_and_one_failure_falls_back(tmp_path: Path):
    seat = _Seat({"m1": {"L1": {"Matter/DiscoveryDetails/Interrogatories[0]/Due": "10/20/2026"}}}, {"m2": OSError()})
    got = dd.pull(seat, ["m1", "m2"], tmp_path, lambda _m: None)
    assert got == {"m1": [{"tab": dd.INTERROGATORIES, "index": 0, "due": "10/20/2026"}]}
    n = len(seat.reads)
    seat.errors = {}
    seat.layouts["m2"] = {}
    assert dd.pull(seat, ["m1", "m2"], tmp_path, lambda _m: None)["m2"] == []
    assert not any(r.startswith("/matters/m1") for r in seat.reads[n:])  # m1 is not read again


def test_every_screen_read_failing_fails_the_list(tmp_path: Path):
    seat = _Seat({}, {"m1": OSError(), "m2": OSError()})
    with pytest.raises(ArrivalsError):
        dd.pull(seat, ["m1", "m2"], tmp_path, lambda _m: None)


# ---- every discovery set, both directions --------------------------------------------------------
def _set(kind_name: str, date: str | None, fid: str | None, name: str = "", **kw) -> dict:
    return {"set": kind_name, "date": date, "source": src(fid, name or f"{kind_name}.pdf") if fid else None, **kw}


def _rows(got: dict) -> list[tuple]:
    return [
        (r["direction"], r["kind"], r["party"], r["served"]["date"], r["due"]["date"], r["due"]["tag"])
        for r in got["rows"]
    ]


def test_every_set_both_directions_with_its_due_and_basis():
    m = matter(
        discovery_served_on_client=[
            _set("Form interrogatories, set one", "2026-09-15", "f-mail", served_by="Delta Example"),  # +35: 10/20
            _set("Requests for production, set one", "2026-09-15", "f-e", served_by="Delta Example"),  # 10/15 +2cd
            _set("Requests for admission, set one", "2026-09-15", "f-none", served_by="Delta Example"),  # 30 days
        ],
        discovery_propounded=[
            # Served long ago and answered: still listed (every set in the case).
            _set("Special interrogatories, set two", "2025-01-06", "f-mail", served_on="Delta Example"),
        ],
    )
    got = discsets.discovery(m, None, [], text_of)
    assert got["details_read"] is False
    assert _rows(got) == [
        ("propounded", dd.INTERROGATORIES, "Delta Example", "2025-01-06", "2025-02-10", "papers"),
        ("received", dd.ADMISSIONS, "Delta Example", "2026-09-15", "2026-10-15", "computed"),
        ("received", dd.DOCUMENTS, "Delta Example", "2026-09-15", "2026-10-19", "papers"),
        ("received", dd.INTERROGATORIES, "Delta Example", "2026-09-15", "2026-10-20", "papers"),
    ]
    mail = got["rows"][3]["due"]["basis"]
    assert mail["served"] == "2026-09-15" and mail["method"] == "mail" and "CCP 1013(a)" in mail["rule"]
    assert (
        got["rows"][2]["due"]["basis"]["method"] == "electronic" and "1010.6" in got["rows"][2]["due"]["basis"]["rule"]
    )
    assert got["rows"][1]["due"]["basis"]["method"] is None
    assert got["rows"][3]["served"] == {
        "date": "2026-09-15",
        "tag": "papers",
        "source": {"name": "Form interrogatories, set one.pdf"},
    }


def test_the_served_date_is_read_from_the_sets_own_file_name():
    s = _set("Form interrogatories, set one", None, "f-mail", "Form Interrogatories Set One - 11-17-2026.pdf")
    [row] = discsets.discovery(matter(discovery_served_on_client=[{**s, "served_by": "Delta"}]), None, [], text_of)[
        "rows"
    ]
    assert row["served"] == {"date": "2026-11-17", "tag": "file name", "source": {"name": s["source"]["name"]}}
    # 11/17 + 30 + 5 (mail) = Tue 12/22.
    assert (row["due"]["date"], row["due"]["basis"]["served"]) == ("2026-12-22", "2026-11-17")
    # No date anywhere in the set's own papers: another file naming the same set carries it.
    s2 = _set("Requests for admission, set two", None, None)
    files = [{"name": "Plaintiff RFA Set Two - 10-01-2026.pdf"}, {"name": "RFA Set One - 09-01-2026.pdf"}]
    [r2] = discsets.discovery(matter(discovery_propounded=[{**s2, "served_on": "Delta"}]), None, files, text_of)["rows"]
    assert (r2["served"]["date"], r2["served"]["tag"], r2["due"]["tag"]) == ("2026-10-01", "file name", "computed")
    # Nothing anywhere: every date prints "Not in file".
    [r3] = discsets.discovery(matter(discovery_propounded=[{**s2, "served_on": "Delta"}]), None, [], text_of)["rows"]
    assert r3["served"]["date"] is None and r3["due"]["date"] is None and r3["responses_served"]["date"] is None


def test_the_screens_entry_wins_the_due_and_gives_the_answered_date():
    m = matter(
        discovery_propounded=[
            _set("Special interrogatories, set one", "2026-09-15", "f-mail", served_on="Delta Example"),
            _set("Special interrogatories, set one", "2026-09-16", "f-mail", served_on="Echo Example"),
        ]
    )
    details = [
        {"tab": dd.INTERROGATORIES, "index": 0, "party": "Delta Example", "description": "SROGS Set One",
         "due": "10/01/2026", "answered": "10/02/2026"},
        {"tab": dd.ADMISSIONS, "index": 0, "party": "Foxtrot", "issued": "09/20/2026"},  # no set matches
        {"tab": dd.DEPOSITIONS, "index": 0, "date": "10/20/2026"},
    ]  # fmt: skip
    rows = {(r["kind"], r["party"]): r for r in discsets.discovery(m, details, [], text_of)["rows"]}
    delta = rows[(dd.INTERROGATORIES, "Delta Example")]
    assert (delta["due"]["date"], delta["due"]["tag"]) == ("2026-10-01", "Discovery Details")
    # 10/01 is not worked out from 9/15, so the basis names no date served.
    assert delta["due"]["basis"]["served"] is None and "firm's entry" in delta["due"]["basis"]["rule"]
    assert delta["responses_served"] == {
        "date": "2026-10-02",
        "tag": "Discovery Details",
        "source": {"name": "Discovery Details"},
    }
    echo = rows[(dd.INTERROGATORIES, "Echo Example")]  # the row named Delta: Echo keeps its papers
    assert (echo["due"]["date"], echo["due"]["tag"]) == ("2026-10-21", "papers")
    loose = rows[(dd.ADMISSIONS, "Foxtrot")]  # a screen row of its own: 30 days from Issued, computed
    assert loose["direction"] == "" and (loose["due"]["date"], loose["due"]["tag"]) == ("2026-10-20", "computed")
    assert loose["served"]["tag"] == "Discovery Details"  # fmt: skip


def test_a_screen_row_two_sets_could_be_stands_as_its_own_row():
    m = matter(
        discovery_propounded=[
            _set("Requests for production, set one", "2026-09-15", "f-mail", served_on="Delta Example"),
            _set("Requests for production, set one", "2026-09-16", "f-mail", served_on="Echo Example"),
        ]
    )
    # Its Party names a word both parties share: either set could be the one.
    row = {"tab": dd.DOCUMENTS, "index": 0, "description": "RFP Set One", "party": "Example", "due": "10/30/2026"}
    rows = discsets.discovery(m, [row], [], text_of)["rows"]
    assert sorted((r["direction"], r["due"]["date"]) for r in rows) == [
        ("", "2026-10-30"),
        ("propounded", "2026-10-20"),
        ("propounded", "2026-10-21"),
    ]


def test_a_screen_row_smd_wrote_reads_computed_by_its_marker_only():
    s = _set("Form interrogatories, set one", "2026-09-15", "f-mail", served_by="Delta Example")
    m = matter(discovery_served_on_client=[s])

    def due_of(row: dict) -> tuple:
        [r] = discsets.discovery(
            m, [{"tab": dd.INTERROGATORIES, "index": 0, "description": "Set One", **row}], [], text_of
        )["rows"]
        return r["due"]["date"], r["due"]["tag"]

    # The marker: SMD's, whatever the date.
    assert due_of({"due": "10/23/2026", "notes": "Due (computed)"}) == ("2026-10-23", "computed")
    # No marker, and the Due is exactly what SMD would propose (9/15 by mail: 10/20): still the
    # firm's correct entry, never claimed (the filler would overwrite it).
    assert due_of({"due": "10/20/2026", "notes": "calendared"}) == ("2026-10-20", "Discovery Details")
    assert dd_owner.owner({"due": "10/20/2026"}) == dd_owner.FIRM
    # A Due the firm set to something else is the firm's.
    assert due_of({"due": "10/30/2026", "notes": "extended per meet and confer"}) == ("2026-10-30", "Discovery Details")
    assert dd_owner.owner({"due": "10/30/2026", "notes": "Due (computed)"}) == dd_owner.OPERATOR


def test_responses_served_from_the_read_or_the_responses_own_file_name():
    rs = {"value": "yes", "date": "2026-10-14", "source": src("f-r", "Responses.pdf")}
    got = discsets.discovery(
        matter(discovery_served_on_client=[_set("Form interrogatories, set one", "2026-09-15", "f-mail",
                                                served_by="Delta Example", responses_served=rs)]),
        None, [], text_of)["rows"][0]  # fmt: skip
    assert got["responses_served"] == {"date": "2026-10-14", "tag": "papers", "source": {"name": "Responses.pdf"}}
    m = matter(
        discovery_propounded=[_set("Form interrogatories, set one", "2026-09-15", "f-mail", served_on="Delta Example")],
        discovery_served_on_client=[
            _set("Form interrogatories, set one", "2026-09-16", "f-mail", served_by="Delta Example")
        ],
    )
    files = [
        {"name": "Defendant Delta's Responses to Form Interrogatories Set One - 10-20-2026.pdf"},
        {"name": "Plaintiff's Responses to Form Interrogatories Set One - 10-21-2026.pdf"},
        {"name": "Responses to Form Interrogatories Set One - 10-22-2026.pdf"},  # whose? two sets could own it
    ]
    rows = {r["direction"]: r for r in discsets.discovery(m, None, files, text_of)["rows"]}
    assert rows["propounded"]["responses_served"]["date"] == "2026-10-20"
    assert rows["received"]["responses_served"]["date"] == "2026-10-21"
    assert rows["received"]["responses_served"]["tag"] == "file name"
    only = matter(
        discovery_propounded=[_set("Form interrogatories, set one", "2026-09-15", "f-mail", served_on="Delta")]
    )
    [one] = discsets.discovery(only, None, files[2:], text_of)["rows"]
    assert one["responses_served"]["date"] == "2026-10-22"  # one set: a bare responses file is its
    both = discsets.discovery(m, None, files[2:], text_of)["rows"]
    assert [r["responses_served"]["date"] for r in both] == [None, None]  # two sets could own it: neither claims it


def test_set_numbers_and_name_dates():
    assert [respdue.set_no(s) for s in ("Set One", "SET NO. 2", "Second Set of RFAs", "3rd set", "RFAs")] == [
        1,
        2,
        2,
        3,
        None,
    ]
    assert respdue.name_date("Form Rogs Set One - 11-17-2026.pdf") == "2026-11-17"
    assert respdue.name_date("RFA 2026-01-05 set 2.pdf") == "2026-01-05" and respdue.name_date("Set 2.pdf") is None


def test_a_proof_naming_every_method_is_computed():
    assert respdue.method_in(POS["f-boxes"]) is None
    assert respdue.method_in(POS["f-mail"]) == "mail" and respdue.method_in(POS["f-e"]) == "electronic"


# ---- depositions, one row per deponent ---------------------------------------------------------------
def ev(who: str, day: str, itself: bool = True, **kw) -> dict:
    return {"subject": f"Depo of {who}", "startTime": f"{day}T09:00:00", "allDay": False, "isDeleted": False,
            "ltb": False, "reading": read_as("deposition", itself=itself, who=who), **kw}  # fmt: skip


EVENTS = [
    ev("Plaintiff Gamma", "2026-09-10"),
    ev("Plaintiff Gamma", "2026-09-20", itself=False),  # its notice
    ev("Delta Example", "2026-10-20", ltb=True),
    ev("Dr. Foxtrot", "2026-10-12"),  # a witness
    {**ev("", "2026-10-13"), "subject": "MSC", "reading": read_as("msc")},
]
FILES = [
    {"name": "Gamma Depo Transcript.pdf", "ext": ".pdf", "created": "2026-09-30T10:00:00", "modified": "2026-09-30T10:00:00"},
    {"name": "Gamma depo transcript (old).pdf", "ext": ".pdf", "created": "2026-08-01T10:00:00"},
    {"name": "RE: Gamma depo transcript", "ext": ".msg", "created": "2026-09-20T10:00:00"},
    {"name": "Gamma depo transcript", "ext": ".msg", "created": "2026-09-21T10:00:00"},  # an email about it
    {"name": "Delta depo notice.pdf", "ext": ".pdf", "created": "2026-09-21T10:00:00"},
]  # fmt: skip


def _people(got: dict) -> dict:
    return {r["deponent"]: (r["role"], *((r[f]["date"], r[f]["tag"]) for f in depos.FIELDS)) for r in got["rows"]}


def test_one_row_per_deponent_with_role_leaving_out_prep_notice_and_subpoena():
    got = depos.depositions(matter(), EVENTS, None, FILES, TODAY)
    assert got["calendar_read"] is True and got["details_read"] is False
    assert _people(got) == {
        "Gamma": ("plaintiff", (None, None), ("2026-09-10", "calendar"), ("2026-09-30", "file saved date")),
        "Delta Example": ("defendant", ("2026-10-20", "calendar"), (None, None), (None, None)),
        "Dr. Foxtrot": ("witness", ("2026-10-12", "calendar"), (None, None), (None, None)),
    }
    assert [r["role"] for r in got["rows"]] == ["plaintiff", "defendant", "witness"]
    assert got["rows"][1]["date_set"]["source"] == {"name": courtdates.LTB}
    assert got["rows"][0]["transcript_in"]["source"] == {"name": "Gamma Depo Transcript.pdf"}


def test_the_screen_names_the_deponent_and_its_transcript_note_wins():
    details = [
        {"tab": dd.DEPOSITIONS, "index": 0, "party": "Plaintiff", "deponent": "Gamma Example",
         "notes": "Taken. Transcript rec'd 10/1/26."},
        {"tab": dd.DEPOSITIONS, "index": 1, "party": "Defendant", "deponent": "Delta Example", "date": "09/22/2026"},
        {"tab": dd.DEPOSITIONS, "index": 2, "party": "Defendant", "deponent": "Hotel Example", "date": "11/02/2026"},
    ]  # fmt: skip
    got = _people(depos.depositions(matter(), EVENTS, details, FILES, TODAY))
    assert got["Gamma Example"][3] == ("2026-10-01", "Discovery Details")  # over the file's 9/30
    assert got["Gamma Example"][2] == ("2026-09-10", "calendar")  # the calendar's "Plaintiff Gamma" is the same person
    assert got["Delta Example"][1:3] == (("2026-10-20", "calendar"), ("2026-09-22", "Discovery Details"))
    assert got["Hotel Example"][0] == "witness" and got["Hotel Example"][1] == ("2026-11-02", "Discovery Details")


def test_an_entry_naming_only_a_side_joins_that_sides_one_deponent():
    events = [
        ev("Plaintiff", "2026-09-01"),
        ev("PMQ", "2026-11-01"),
        {**ev("", "2026-11-09"), "subject": "Deposition - Zoom"},  # no one and no side: a row in its own words
        {**ev("", "2026-11-12"), "subject": "Deposition - Zoom"},
        {**ev("", "2026-11-10"), "subject": "Smith depo 9am"},
        ev("J. L.", "2026-11-11"),
    ]
    got = _people(depos.depositions(matter(), [*events, ev("Gamma", "2026-11-05")], None, [], TODAY))
    assert got["Gamma"][1:3] == (("2026-11-05", "calendar"), ("2026-09-01", "calendar"))
    assert got["PMQ"][0] == "defendant"  # no named defendant deponent: its own row, as written
    assert set(got) == {"Gamma", "PMQ", "Deposition - Zoom", "Smith 9am", "J. L."}
    assert got["Smith 9am"][1] == ("2026-11-10", "calendar") and got["J. L."][1] == ("2026-11-11", "calendar")
    rows = depos.depositions(matter(), events, None, [], TODAY)["rows"]
    zoom = [r["date_set"]["date"] for r in rows if r["deponent"] == "Deposition - Zoom"]
    assert zoom == ["2026-11-09", "2026-11-12"]


def test_an_entry_whose_name_was_not_read_is_named_by_its_words_after_of():
    first = {**ev("", "2026-11-01"), "subject": "Depo of Smith, Pat noticed by Jones"}
    got = _people(depos.depositions(matter(), [first, ev("Jones", "2026-12-01")], None, [], TODAY))
    assert {who: v[1][0] for who, v in got.items()} == {"Smith": "2026-11-01", "Jones": "2026-12-01"}


def test_two_sessions_under_one_name_print_the_earlier_one_moved_or_not():
    was = ev("PMQ of Acme", "2026-11-01")
    was["reading"] = {**was["reading"], "moved": True}
    [row] = depos.depositions(matter(), [was, ev("PMQ of Acme", "2026-12-01")], None, [], TODAY)["rows"]
    assert row["date_set"]["date"] == "2026-11-01"


def test_a_deposition_that_moved_is_on_the_day_its_entry_states():
    moved = ev("Gamma Example", "2026-11-01")
    moved["reading"] = {**moved["reading"], "day": "2026-12-01"}
    [row] = depos.depositions(matter(), [moved], None, [], TODAY)["rows"]
    assert (row["date_set"]["date"], row["date_taken"]["date"]) == ("2026-12-01", None)


def test_two_letter_words_name_no_one_who_has_a_longer_name():
    m = matter(case_name="Maria De Example v. Acme Co", defendants=[])
    [row] = depos.depositions(m, [ev("Dr. Ana de Souza", "2026-11-01")], None, [], TODAY)["rows"]
    assert (row["deponent"], row["role"]) == ("Dr. Ana de Souza", "witness")
    m = matter(discovery_served_on_client=[
        _set("Form Interrogatories, Set One", "2026-09-20", "f-none", served_by=p) for p in ("Acme USA", "Echo Group")
    ])  # fmt: skip
    screen = [{"tab": dd.INTERROGATORIES, "index": 0, "description": "Form Interrogatories, Set One",
               "party": "Acme CA", "due": "2026-11-20"}]  # fmt: skip
    rows = discsets.discovery(m, screen, [], text_of)["rows"]
    assert sorted((r["party"], r["due"]["date"]) for r in rows) == [
        ("Acme USA", "2026-11-20"),
        ("Echo Group", "2026-10-20"),
    ]


def test_nothing_read_is_no_rows():
    got = depos.depositions(matter(), None, None, [], TODAY)
    assert got == {"calendar_read": False, "calendar_partly_read": False, "details_read": False, "rows": []}


def test_side_of_reads_who_is_deposed():
    assert depos.side_of("Gamma / Delta depo", depos.names(matter())) is None
    assert depos.side_of("Gamma", depos.names(matter())) == "plaintiff"
    assert depos.side_of("PMQ", depos.names(matter())) == "defendants"


# ---- the shown list carries all three -----------------------------------------------------------------
def test_upcoming_puts_discovery_depositions_and_defendant_dates_on_each_shown_matter():
    m = matter(
        complaint_filed={"date": "2026-03-02", "source": src("f0", "Complaint.pdf")},
        defendants=[
            {
                "name": "Delta Example",
                "sent_for_service": {"date": "2026-03-20", "source": src("f1", "POS.pdf")},
                "served": {"date": "2026-04-10", "method": "personal", "source": src("f1", "POS.pdf")},
                "answered": {"date": None, "source": None},
            }
        ],
    )
    shown = [m]
    upcoming.add(shown, {"m1": EVENTS}, {}, lambda _mid: FILES, text_of, TODAY)
    assert shown[0]["discovery"] == {"details_read": False, "rows": []}
    assert shown[0]["depositions"]["rows"][0]["date_taken"]["tag"] in upcoming.TAGS
    [d] = shown[0]["defendant_dates"]
    assert d["name"] == "Delta Example"
    assert d["filed"] == {"date": "2026-03-02", "tag": "papers", "source": {"name": "Complaint.pdf"}}
    assert d["served"]["date"] == "2026-04-10" and d["sent_for_service"]["date"] == "2026-03-20"
    assert d["answered"] == depos.NONE


# ---- values that held the whole list now print "Not in file" ----------------------------------------
def _settle(m: dict, saved: dict | None = None, texts: dict | None = None) -> list[dict]:
    t = texts or {}
    return notinfile.settle_one(
        m, today=TODAY, files={"m1": {"f0", "f1"}}, saved=saved or {"m1": {}}, text_of=lambda _mid, fid: t.get(fid)
    )


def _filed() -> dict:
    return {
        "matter_id": "m1",
        "responsible": "",
        "case_status": {"value": vocab.ACTIVE, "source": src("f0", "Complaint.pdf")},
        "complaint_filed": {"date": "2026-03-02", "source": src("f0", "Complaint.pdf")},
        "next_court_date": {"date": None, "event": None, "source": None},
        "defendants": [],
        "discovery_propounded": [],
        "discovery_served_on_client": [],
    }


def test_a_date_with_no_source_and_a_save_date_are_cleared():
    m = _filed()
    m["complaint_filed"] = {"date": "2026-03-03", "source": src("f1", "Complaint.pdf")}  # the day Smokeball saved it
    got = _settle(m, saved={"m1": {"f1": {"2026-03-03"}}}, texts={"f1": "COMPLAINT"})
    assert m["complaint_filed"] == {"date": None, "source": None}
    assert got[0]["rules"] == ["date is the Smokeball save date, not in the document"] and got[0]["was"] == "2026-03-03"
    m2 = _filed()
    m2["complaint_filed"]["source"] = None
    assert _settle(m2)[0]["rules"] == ["date without source"] and m2["complaint_filed"]["date"] is None


def test_a_case_status_with_no_source_is_unclear_and_no_responsible_is_not_in_file():
    m = _filed()
    m["case_status"] = {"value": vocab.ACTIVE, "source": None}
    got = _settle(m, texts={"f0": "COMPLAINT filed 03/02/2026"})
    assert m["case_status"] == {"value": vocab.UNCLEAR, "source": None}
    assert m["responsible"] == notinfile.NOT_IN_FILE
    assert {r["path"] for r in got} == {"case_status", "responsible"}


def test_a_clean_matter_is_unchanged():
    m = _filed()
    m["responsible"] = "Alpha Example"
    before = copy.deepcopy(m)
    assert _settle(m, texts={"f0": "COMPLAINT filed 03/02/2026"}) == [] and m == before


def test_the_tags_name_every_source_the_spec_lists():
    assert set(upcoming.TAGS) == {"calendar", "Discovery Details", "papers", "computed", "file name", "file saved date"}
    assert json.dumps(upcoming.TAGS)  # plain strings, as the layout prints them
