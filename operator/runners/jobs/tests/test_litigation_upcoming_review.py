"""The 2026-12-03 review of the Upcoming Dates values: each repro the review
found, as a test. Every matter, name and date is invented."""

from __future__ import annotations

import datetime as dt

from jobs.litigation import courtdays, depos, discsets, respdue, upcoming

TODAY = dt.date(2026, 11, 1)


def _m(**kw) -> dict:
    m = {"matter_id": "m1", "number": "1", "case_name": "Gamma Example v. Delta Example",
         "firm_role": "plaintiff", "defendants": [{"name": "Delta Example"}],
         "discovery_propounded": [], "discovery_served_on_client": []}  # fmt: skip
    m.update(kw)
    return m


def _ev(subject: str, day: str) -> dict:
    return {"subject": subject, "startTime": f"{day}T09:00:00", "isDeleted": False, "ltb": False}


def _received(name: str, date: str | None = None, fid: str = "f1") -> dict:
    return {"set": "Form Interrogatories Set One", "served_by": "Delta Example", "date": date,
            "source": {"file_id": fid, "name": name}}  # fmt: skip


MAILED = "PROOF OF SERVICE ... served by mail, deposited in the United States mail on 11/12/2026"


# ---- a due date takes the weaker tag of its inputs -----------------------------------------------
def test_a_due_from_a_file_name_served_date_is_computed_not_papers():
    m = _m(discovery_served_on_client=[_received("Form Interrogatories Set One - 11-17-2026.pdf")])
    got = discsets.discovery(m, [], [], lambda _m, _f: MAILED)["rows"][0]
    assert got["served"] == {"date": "2026-11-17", "tag": respdue.TAG_FILE_NAME,
                             "source": {"name": "Form Interrogatories Set One - 11-17-2026.pdf"}}  # fmt: skip
    assert got["due"]["date"] == "2026-12-22" and got["due"]["tag"] == respdue.TAG_COMPUTED


def test_a_due_from_a_screen_served_date_is_computed():
    m = _m(discovery_served_on_client=[_received("Form Interrogatories Set One.pdf")])
    row = {"tab": "Interrogatories", "description": "Set One", "party": "Delta Example", "issued": "11/12/2026"}
    got = discsets.discovery(m, [row], [], lambda _m, _f: MAILED)["rows"][0]
    assert got["served"]["tag"] == "Discovery Details" and got["due"]["tag"] == respdue.TAG_COMPUTED


def test_a_due_from_the_papers_date_and_method_stays_papers():
    m = _m(discovery_served_on_client=[_received("Form Interrogatories Set One.pdf", "2026-11-12")])
    got = discsets.discovery(m, [], [], lambda _m, _f: MAILED)["rows"][0]
    assert got["due"] == {**got["due"], "date": "2026-12-17", "tag": respdue.TAG_PAPERS}


# ---- the firm's own correct Due stays the firm's ---------------------------------------------------
def test_a_firm_row_whose_due_equals_smds_proposal_stays_the_firms():
    served = dt.date(2026, 11, 2)
    due, _ = respdue.due_from_service(served, "electronic")
    assert due is not None
    m = _m(discovery_served_on_client=[_received("Form Interrogatories Set One.pdf", served.isoformat())])
    row = {"tab": "Interrogatories", "description": "Form Interrogatories Set One", "party": "Delta Example",
           "due": due.isoformat(), "notes": "calendared by CS"}  # fmt: skip
    got = discsets.discovery(m, [row], [], lambda _m, _f: None)["rows"][0]
    assert got["due"]["tag"] == "Discovery Details" and "firm's entry" in got["due"]["basis"]["rule"]


def test_a_screen_due_names_the_date_served_only_when_worked_out_from_it():
    served = {"date": "2026-03-02", "tag": respdue.TAG_PAPERS, "source": {"name": "Set One POS.pdf"}}
    proposal = respdue.due_from_service(dt.date(2026, 3, 2), None)[0].isoformat()
    for notes in ("Due (computed)", "calendared by CS"):
        other = discsets._due({"due": "2026-05-15", "notes": notes}, served, None, "")
        assert other["date"] == "2026-05-15" and other["basis"]["served"] is None, notes
        same = discsets._due({"due": proposal, "notes": notes}, served, None, "")
        assert same["basis"]["served"] == "2026-03-02", notes


# ---- mail outside California -----------------------------------------------------------------------
def test_mail_to_another_state_adds_ten_days_and_abroad_twenty():
    reno = "PROOF OF SERVICE I served by mail, deposited in the United States mail, addressed to: 1 Main St, Reno, NV 89501"
    named = "PROOF OF SERVICE by mail addressed to 1 Main St, Reno, Nevada 89501"
    abroad = "PROOF OF SERVICE by mail addressed to 1 Calle Uno, Tijuana, Baja California, Mexico"
    home = "PROOF OF SERVICE by mail at Los Angeles, CA 90012, addressed to 2 Elm St, San Diego, California 92101"
    assert [respdue.mail_place(t) for t in (reno, named, abroad, home)] == [
        respdue.PLACE_US,
        respdue.PLACE_US,
        respdue.PLACE_ABROAD,
        respdue.PLACE_CA,
    ]
    assert respdue.mail_place("PROOF OF SERVICE by mail to 9 Oak St, Santa Fe, New Mexico 87501") == respdue.PLACE_US
    # 11/12 + 30 + 10 = 12/22 (a Tuesday).
    assert respdue.due_from_service(dt.date(2026, 11, 12), "mail", respdue.PLACE_US)[0] == dt.date(2026, 12, 22)
    # 11/12 + 30 + 20 = 1/1/2027, New Year's Day: rolled to Monday 1/4.
    due, rule = respdue.due_from_service(dt.date(2026, 11, 12), "mail", respdue.PLACE_ABROAD)
    assert due == dt.date(2027, 1, 4) and "outside the United States" in rule and "+ 20 days" in rule
    m = _m(discovery_served_on_client=[_received("Form Interrogatories Set One.pdf", "2026-11-12")])
    got = discsets.discovery(m, [], [], lambda _m, _f: abroad)["rows"][0]
    assert got["due"]["date"] == "2027-01-04" and got["due"]["tag"] == respdue.TAG_PAPERS
    # Within California it stays +5: 11/12 + 35 = 12/17.
    assert respdue.due_from_service(dt.date(2026, 11, 12), "mail", respdue.PLACE_CA)[0] == dt.date(2026, 12, 17)


def test_a_country_word_inside_a_california_address_is_not_abroad():
    for addr in ("100 Foothill Blvd, La Canada Flintridge, CA 91011", "9 India St, San Diego, CA 92101",
                 "100 Foothill Blvd\nLa Canada Flintridge, California 91011", "9 India St\nSan Diego, CA 92101",
                 "1 Japan Way, Fresno, CA 93650", "2 Mexico Ave, Calexico, CA 92231",
                 "2 Rio St, Calexico, CA 92231, near Mexico"):  # fmt: skip
        assert respdue.mail_place(f"PROOF OF SERVICE\nI served by mail addressed to: Jane Roe, {addr}\n") == (
            respdue.PLACE_CA
        ), addr
    # A line with no US state and ZIP that ends in the country is abroad.
    assert respdue.mail_place("PROOF OF SERVICE\nby mail to: 1 Calle Uno\nTijuana, B.C.\nMexico\n") == (
        respdue.PLACE_ABROAD
    )


# ---- the holidays and the roll, from the statute text ----------------------------------------------
def test_admission_day_and_columbus_day_are_court_days():
    # CCP 135 excludes both; CCP 10 (cited by CCP 2016.060) takes the CCP 135 list.
    assert courtdays.is_court_day(dt.date(2026, 9, 9)) and courtdays.is_court_day(dt.date(2026, 10, 12))


def test_juneteenth_is_a_judicial_holiday_from_2023_only():
    assert courtdays.is_court_day(dt.date(2021, 6, 18))  # 2021: not yet a state holiday
    assert courtdays.is_court_day(dt.date(2022, 6, 20))  # 2022: AB 1655 not yet in effect
    assert not courtdays.is_court_day(dt.date(2023, 6, 19))
    assert not courtdays.is_court_day(dt.date(2027, 6, 18))  # Saturday 6/19/2027: observed the Friday


def test_native_american_day_replaced_columbus_day_in_2022():
    # AB 855, in effect 2022-01-01: before it, Columbus Day was a judicial holiday and Native
    # American Day was not.
    assert not courtdays.is_court_day(dt.date(2021, 10, 11)) and courtdays.is_court_day(dt.date(2021, 9, 24))
    assert courtdays.is_court_day(dt.date(2022, 10, 10)) and not courtdays.is_court_day(dt.date(2022, 9, 23))


def test_a_weekend_holiday_moves_by_rule_1_11():
    # CCP 135 lets the Judicial Council designate the day; rule 1.11: Saturday to Friday, Sunday to Monday.
    assert not courtdays.is_court_day(dt.date(2026, 7, 3))  # July 4, 2026 is a Saturday
    assert not courtdays.is_court_day(dt.date(2027, 7, 5))  # July 4, 2027 is a Sunday


def test_the_roll_cites_ccp_2016_060():
    due, rule = respdue.due_from_service(dt.date(2026, 11, 20), "mail")
    assert due == dt.date(2026, 12, 28) and "CCP 2016.060" in rule  # 12/25 is a Friday holiday
    due, _ = respdue.due_from_service(dt.date(2026, 10, 27), "electronic")
    assert due == dt.date(2026, 12, 1)  # day 30 is Thanksgiving; two court days after it


# ---- depositions --------------------------------------------------------------------------------
def test_noticed_by_and_confirmed_entries_are_the_deposition():
    events = [_ev("Depo of Gamma Example, noticed by Defendant", "2026-11-20"),
              _ev("Deposition of Delta Example - CONFIRMED", "2026-11-25")]  # fmt: skip
    rows = {r["deponent"]: r for r in depos.depositions(_m(), events, [], [], TODAY)["rows"]}
    assert rows["Gamma Example"]["date_set"]["date"] == "2026-11-20"
    assert rows["Delta Example"]["date_set"]["date"] == "2026-11-25"


def test_a_notice_of_deposition_entry_is_not_the_deposition():
    events = [_ev("Notice of Depo of Gamma Example", "2026-10-01"), _ev("NOD - Depo of Gamma Example", "2026-10-02")]
    assert depos.depositions(_m(), events, [], [], TODAY)["rows"] == []


def test_a_cancelled_or_moved_deposition_sets_no_date():
    events = [_ev(s, "2026-10-15") for s in (
        "CANCELLED - Depo of Gamma Example", "Depo of Gamma Example VACATED", "Depo of Gamma Example - off calendar",
        "Depo of Gamma Example continued to 12/1", "Depo of Gamma Example rescheduled to 12/1",
        "Depo of Gamma Example reset to 12/1")]  # fmt: skip
    events += [_ev("Depo of Gamma Example cancelled", "2026-11-20")]
    assert depos.depositions(_m(), events, [], [], TODAY)["rows"] == []
    for words in ("Cancelled", "Vacated by stipulation", "Off calendar"):
        screen = [{"tab": "Depositions", "deponent": "Gamma Example", "description": words, "date": "10/15/2026"}]
        [row] = depos.depositions(_m(), [], screen, [], TODAY)["rows"]
        assert row["date_taken"]["date"] is None and row["date_set"]["date"] is None, words


def test_a_deposition_moved_from_another_day_keeps_its_date():
    for subject in ("Depo of Gamma Example (continued from 10/5)", "RESCHEDULED - Depo of Gamma Example",
                    "Depo of Gamma Example - reset from 10/5"):  # fmt: skip
        [row] = depos.depositions(_m(), [_ev(subject, "2026-12-10")], [], [], TODAY)["rows"]
        assert row["date_set"]["date"] == "2026-12-10", subject
    # On the screen only cancelled, vacated or off calendar clears the row's date.
    for words in ("Continued from 10/5 by stipulation", "Continued to 12/10 by stipulation"):
        screen = [{"tab": "Depositions", "deponent": "Gamma Example", "description": words, "date": "12/10/2026"}]
        [row] = depos.depositions(_m(), [], screen, [], TODAY)["rows"]
        assert row["date_set"]["date"] == "2026-12-10", words


def test_serving_or_sending_the_depo_notice_is_not_the_deposition():
    for subject in ("Depo notice served - Gamma Example", "Send depo notice to Gamma Example",
                    "Depo re-notice - Gamma Example", "Serve depo notice - Gamma Example",
                    "Depo of Gamma Example - served", "Send Depo of Gamma Example to reporter"):  # fmt: skip
        assert depos.depositions(_m(), [_ev(subject, "2026-10-20")], [], [], TODAY)["rows"] == [], subject
    [row] = depos.depositions(_m(), [_ev("Depo of Gamma Example, noticed by Defendant", "2026-10-20")], [], [], TODAY)[
        "rows"
    ]
    assert row["date_taken"]["date"] == "2026-10-20"


def test_a_surname_only_entry_beside_two_screen_deponents_dates_neither():
    rows = [{"tab": "Depositions", "deponent": "Alice Quillon"}, {"tab": "Depositions", "deponent": "Bob Quillon"}]
    got = depos.depositions(_m(), [_ev("Deposition of Quillon", "2027-01-10")], rows, [], TODAY)["rows"]
    by = {r["deponent"]: r for r in got}
    assert by["Alice Quillon"]["date_set"] == depos.NONE and by["Bob Quillon"]["date_set"] == depos.NONE
    assert by["Quillon"]["date_set"] == depos.NONE and by["Quillon"]["note"] == depos.AMBIGUOUS


def test_a_surname_only_entry_that_fits_two_deponents_joins_neither():
    events = [_ev("Depo of Jane Smith", "2026-10-01"), _ev("Depo of Robert Smith", "2026-10-02"),
              _ev("Depo of Dr. Smith", "2026-11-20")]  # fmt: skip
    for order in (events, events[::-1]):
        rows = {r["deponent"]: r for r in depos.depositions(_m(), order, [], [], TODAY)["rows"]}
        assert rows["Jane Smith"]["date_set"]["date"] is None and rows["Robert Smith"]["date_set"]["date"] is None
        assert rows["Jane Smith"]["date_taken"]["date"] == "2026-10-01"
        assert rows["Dr. Smith"]["date_set"] == depos.NONE and rows["Dr. Smith"]["note"] == depos.AMBIGUOUS
    # One deponent with that surname: the short name is that person.
    one = [_ev("Depo of Jane Smith", "2026-10-01"), _ev("Depo of Smith", "2026-11-20")]
    [row] = depos.depositions(_m(), one, [], [], TODAY)["rows"]
    assert row["deponent"] == "Jane Smith" and row["date_set"]["date"] == "2026-11-20"
    # The unplaced row takes no side-only entry: "Depo of Plaintiff" goes to the one plaintiff named.
    sides = [_ev("Depo of Plaintiff Jane Smith", "2026-10-01"), _ev("Depo of Robert Smith", "2026-10-02"),
             _ev("Depo of Plaintiff Smith", "2026-11-20"), _ev("Depo of Plaintiff", "2026-11-25")]  # fmt: skip
    rows = {r["deponent"]: r for r in depos.depositions(_m(), sides, [], [], TODAY)["rows"]}
    assert rows["Jane Smith"]["date_set"]["date"] == "2026-11-25" and rows["Smith"]["note"] == depos.AMBIGUOUS


# ---- every shown value passes the gates' date rules ------------------------------------------------
def test_a_future_served_or_response_date_is_refused_before_it_is_shown():
    rs = {"value": "yes", "date": "2026-12-01", "source": {"file_id": "f2", "name": "Responses.pdf"}}
    s = {**_received("Form Interrogatories Set One.pdf", "2026-11-20"), "responses_served": rs}
    shown = [_m(discovery_served_on_client=[s])]
    events = [_ev("Depo of Gamma Example", "2026-11-20")]
    upcoming.add(shown, {"m1": events}, {}, lambda _mid: [], lambda _m, _f: MAILED, TODAY)
    row = shown[0]["discovery"]["rows"][0]
    assert row["served"]["date"] is None and row["served"]["refused"] == "future date"
    assert row["served"]["refused_date"] == "2026-11-20"
    assert row["responses_served"]["date"] is None and row["responses_served"]["refused"] == "future date"
    # A due date and a Date Set may be ahead.
    [depo] = shown[0]["depositions"]["rows"]
    assert depo["date_set"]["date"] == "2026-11-20" and "refused" not in depo["date_set"]
    assert upcoming.gate({"date": "2026-12-22", "tag": "computed", "source": {"name": "x"}}, TODAY, True)["date"]
    # A date with no source is refused everywhere.
    assert upcoming.gate({"date": "2026-10-01", "tag": "papers", "source": None}, TODAY)["refused"] == (
        "date without source"
    )


def test_a_future_defendant_date_is_refused():
    m = _m(defendants=[{"name": "Delta Example",
                        "served": {"date": "2026-12-01", "source": {"file_id": "f", "name": "POS.pdf"}}}])  # fmt: skip
    upcoming.add([m], None, {}, lambda _mid: [], lambda _m, _f: None, TODAY)
    assert m["defendant_dates"][0]["served"]["refused"] == "future date"
