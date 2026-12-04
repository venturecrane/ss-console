"""The day and the facility a record page keys to, from what the page prints (``medchron/visits``), at $0.

Five classes of miss on a firm's hospital records, each fixed in code:

1. inside a stay of several days, a banner-only page keys to the day its own
   time stamps name (``stay.stamp_day``): signatures, MAR rows, "Performed"
   lines, weekday flowsheet headings; fax and print stamps never count;
2. two more date spellings (``signals.dates_in``): OCR's "8/ 16/ 2025" and a
   day-month-name date glued to its time ("14-Jun-202502:15 PM");
3. a stay the reader did not give is read off the page's banner (``stay.printed``);
4. a reader's date refused for any reason but lying outside the stay (a
   "(continued)" header) still lets the page key to its stay;
5. the facility: a firm alias on the letterhead, else the reader's facility
   where the page prints it, else the letterhead; two same-date visits whose
   facility keys are two edits apart join (an OCR "Northgaet").

(The file that is one visit is in ``test_visit_cut_undated_documents``.)
Every file, name and date here is invented.
"""

from __future__ import annotations

from typing import Any

from jobs.medchron.visits import cut as CUT, labels as L, signals as S, stay as ST

FAC = "MERIDIAN GENERAL HOSPITAL"
STAY4 = {"admit": "02/20/2026", "discharge": "02/23/2026"}
BANNER4 = f"{FAC}\nDOE, PAT  MRN 0004321  Adm: 02/20/2026  D/C: 02/23/2026"


def doc(*pages: str) -> str:
    return "".join(f"[p.{i + 1}]\n{body.strip()}\n" for i, body in enumerate(pages))


def d(printed: str, role: str) -> dict[str, str]:
    return {"d": printed, "r": role}


class Rows(L.Labeller):
    """A reader answering from {page: row} for every file; unlisted pages are not labelled."""

    def __init__(self, rows: dict[int, dict[str, Any]]) -> None:
        super().__init__(None)
        self.rows = rows

    def answers(self, f: dict[str, Any], batch: list[Any]) -> dict[int, dict[str, Any]]:
        return {pg.number: {"page": pg.number, **self.rows[pg.number]} for pg in batch if pg.number in self.rows}


def pages_of(c: CUT.Cut) -> dict[tuple[str, str], list[int]]:
    return {k: sorted({p for s in v.members for p in s.pages}) for k, v in c.visits.items()}


# ---------------------------------------------------------------------------
# 1. The day inside a stay from the page's own stamps
# ---------------------------------------------------------------------------


def test_a_banner_only_page_in_a_long_stay_keys_to_the_day_its_time_stamps_name():
    text = (f"{BANNER4}\nMedication administration record\n02/21/26 0800 acetaminophen 650 mg PO given\n"
            "02/21/2026 9:15 PM ondansetron 4 mg IV given\n"
            "Electronically signed by A. NURSE, RN on 02/21/26 2215")  # fmt: skip
    lab = L.page_label({"stay": STAY4, "dates": []}, text, None)
    assert (lab.date, lab.by_stamps, lab.by_stay) == ("2026-02-21", True, False)


def test_a_performed_line_and_a_weekday_flowsheet_heading_are_stamps():
    perf = f"{BANNER4}\nPortable chest radiograph\nPerformed 02/22/26\nNo acute findings."
    assert L.page_label({"stay": STAY4, "dates": []}, perf, None).date == "2026-02-22"
    sheet = f"{BANNER4}\nVital signs - Saturday February 21, 2026\nBP 128/76  HR 82  T 98.6"
    assert L.page_label({"stay": STAY4, "dates": []}, sheet, None).date == "2026-02-21"


STAY2 = {"admit": "02/20/2026", "discharge": "02/21/2026"}
BANNER2 = f"{FAC}\nDOE, PAT  MRN 0004321  Adm: 02/20/2026  D/C: 02/21/2026"


def test_a_flowsheet_page_headed_with_a_short_weekday_keys_to_its_day_not_the_running_section():
    files = {"stay.pdf": doc(
        f"{BANNER2}\nED provider note\nDate of service: 02/20/2026\nNeck pain after a collision; admitted.",
        f"{BANNER2}\nVital Signs Flowsheet - Sat February 21, 2026\n0800  BP 128/76  HR 82\n1200  BP 124/74  HR 78",
    )}  # fmt: skip
    rows = {2: {"facility": FAC, "starts": False, "stay": STAY2, "dates": []}}
    lab = L.page_label(rows[2], files["stay.pdf"].split("[p.2]")[1], None)
    assert (lab.date, lab.by_stamps) == ("2026-02-21", True)
    assert pages_of(CUT.cut(files, labels=Rows(rows))) == {("2026-02-20", FAC): [1], ("2026-02-21", FAC): [2]}
    for heading in ("Tue. February 17, 2026", "THURS, February 19, 2026", "wed 02/18/2026", "Thur February 19, 2026"):
        assert ST.stamps(f"Flowsheet - {heading}", ("2026-02-16", "2026-02-20")), heading


def test_a_word_that_starts_like_a_weekday_is_not_a_stamp():
    text = f"{BANNER2}\nCondition: Satisfactory February 21, 2026\nResting comfortably."
    assert ST.stamps(text, ("2026-02-20", "2026-02-21")) == []
    assert not ST.WEEKDAY_BEFORE.search("Condition: Satisfactory ")
    assert ST.stamps("Flowsheet - Saturday, February 21, 2026", ("2026-02-20", "2026-02-21")), "full names still count"


def test_mixed_stamps_and_fax_or_print_stamps_leave_the_page_on_the_discharge_day():
    mixed = f"{BANNER4}\nNursing notes\n02/21/26 0800 up to chair\n02/22/26 0800 walked the hall"
    lab = L.page_label({"stay": STAY4, "dates": []}, mixed, None)
    assert (lab.date, lab.by_stay, lab.by_stamps) == ("2026-02-23", True, False), "one of two is under two thirds"
    furniture = (f"02/22/2026 14:10  FROM: (555) 555-0100  RECORDS  P. 004/012\n{BANNER4}\n"
                 "Consent for treatment\nPrinted at 02/22/2026 1405\nI consent to examination and treatment.")  # fmt: skip
    assert ST.stamps(furniture, ("2026-02-20", "2026-02-23")) == []
    assert L.page_label({"stay": STAY4, "dates": []}, furniture, None).date == "2026-02-23"


def test_the_stays_own_admit_time_is_not_a_stamp_and_a_one_day_stay_needs_none():
    admit = f"{FAC}\nDOE, PAT  Adm: 02/20/2026 2215  D/C: 02/23/2026\nInpatient face sheet"
    assert ST.stamps(admit, ("2026-02-20", "2026-02-23")) == []
    one = f"{FAC}\nAdm: 02/20/2026  D/C: 02/20/2026\nSigned by A. NURSE, RN on 02/20/26 0915"
    lab = L.page_label({"stay": {"admit": "02/20/2026", "discharge": "02/20/2026"}, "dates": []}, one, None)
    assert (lab.date, lab.by_stay) == ("2026-02-20", True)


def test_in_the_cut_a_stamped_page_opens_its_day_and_an_unstamped_page_continues_it():
    files = {"stay.pdf": doc(
        f"{BANNER4}\nED provider note\nDate of service: 02/20/2026\nNeck pain after a collision; admitted.",
        f"{BANNER4}\nProgress note\nPain improved overnight.\nSigned by B. DOCTOR, MD on 02/21/26 1030",
        f"{BANNER4}\nPlan: advance diet, physical therapy to evaluate.",
    )}  # fmt: skip
    rows = {2: {"facility": FAC, "starts": True, "stay": STAY4, "dates": []},
            3: {"facility": FAC, "starts": False, "stay": STAY4, "dates": []}}  # fmt: skip
    c = CUT.cut(files, labels=Rows(rows))
    assert pages_of(c) == {("2026-02-20", FAC): [1], ("2026-02-21", FAC): [2, 3]}
    assert CUT.partition_problems(c.files, c) == [] and CUT.date_problems(c) == []


# ---------------------------------------------------------------------------
# 2. Two more date spellings
# ---------------------------------------------------------------------------


def test_an_ocr_spaced_slash_date_is_read():
    assert S.dates_in("Time in: 8/ 16/ 2025 0915") == ["2025-08-16"]
    assert S.dates_in("8/ 16/ 25") == ["2025-08-16"]


def test_a_day_month_name_date_glued_to_its_time_is_read():
    assert S.dates_in("Collected 14-Jun-202502:15 PM") == ["2025-06-14"]
    assert S.dates_in("Collected 14Jun20259:05 AM") == ["2025-06-14"]


def test_spaced_and_glued_look_alikes_are_not_dates():
    assert S.dates_in("8 / 16 / 2025") == [], "a space before the slash"
    assert S.dates_in("1/ 2/ 3") == []
    assert S.dates_in("14-Jun-2025021") == [] and S.dates_in("14-Jun-20250215") == [], "no colon: no time"
    assert S.dates_in("x8/ 16/ 2025") == ["2025-08-16"] and S.dates_in("98/ 16/ 2025") == []


# ---------------------------------------------------------------------------
# 3. A stay read off the page's banner
# ---------------------------------------------------------------------------


def test_a_stay_the_reader_left_out_is_read_off_the_banner():
    assert ST.printed("DOE, PAT  Adm: 02/20/2026, D/C: 02/20/2026") == ("2026-02-20", "2026-02-20")
    assert ST.printed("Admission Date: 02/20/2026\nDischarge Date: 02/23/2026") == ("2026-02-20", "2026-02-23")
    assert ST.printed("Admitted to observation for pain control.") is None
    consent = f"{FAC}\nDOE, PAT  MRN 0004321  Adm: 02/20/2026  D/C: 02/20/2026\nConsent to treat\nI agree to care."
    lab = L.page_label({"stay": None, "dates": []}, consent, None)
    assert (lab.date, lab.by_stay, lab.stay) == ("2026-02-20", True, ("2026-02-20", "2026-02-20"))


def test_a_banner_stay_bounds_the_readers_dates_like_a_readers_stay():
    page = f"{FAC}\nAdm: 02/20/2026  D/C: 02/20/2026\nSeen 03/01/2026 in clinic."
    lab = L.page_label({"dates": [d("03/01/2026", "service")]}, page, None)
    assert lab.date is None, "outside the stay the banner prints: refused, and never the stay"


# ---------------------------------------------------------------------------
# 4. The stay key after a reader's date was refused for another reason
# ---------------------------------------------------------------------------


def test_a_continued_header_date_refused_still_keys_the_page_to_its_stay_day():
    text = (f"{BANNER4}\nED provider note (continued) 02/21/2026\nReassessed, pain controlled.\n"
            "Electronically signed by B. DOCTOR, MD on 02/20/26 2340")  # fmt: skip
    lab = L.page_label({"stay": STAY4, "dates": [d("02/21/2026", "service")]}, text, None)
    assert (lab.date, lab.by_stamps) == ("2026-02-20", True), "the header is refused; its stamp names the day"


def test_a_date_outside_the_stay_never_falls_back_to_the_stay():
    text = f"{BANNER4}\nClinic visit 03/02/2026\nFollow-up after discharge."
    lab = L.page_label({"stay": STAY4, "dates": [d("03/02/2026", "service")]}, text, None)
    assert lab.date is None and not lab.by_stay


# ---------------------------------------------------------------------------
# 5. The facility a page keys to
# ---------------------------------------------------------------------------

SMC = "NORTHGATE MEDICAL CENTER"


def test_the_readers_facility_printed_on_the_page_beats_a_letterhead_tagline():
    text = f"Clear Answers Imaging Since 1952\n{SMC}\nProgress note\nDate of service: 05/02/2026\nStable."
    lab = L.page_label({"facility": "Northgate Medical Center", "dates": [d("05/02/2026", "service")]}, text, None)
    assert lab.facility_printed
    c = CUT.cut({"n.pdf": doc(text)}, labels=Rows({1: {"facility": "Northgate Medical Center",
                                                       "dates": [d("05/02/2026", "service")]}}))  # fmt: skip
    assert [v.facility for v in c.visits.values()] == ["Northgate Medical Center"]


def test_a_firm_alias_on_the_letterhead_beats_the_readers_facility():
    text = f"{SMC}\nProgress note\nRadiology department\nDate of service: 05/02/2026\nStable."
    rows = {1: {"facility": "Radiology department", "dates": [d("05/02/2026", "service")]}}
    c = CUT.cut(
        {"n.pdf": doc(text)}, firm_aliases={"Northgate Medical Center": ["Northgate Med Ctr"]}, labels=Rows(rows)
    )
    assert [v.facility for v in c.visits.values()] == ["Northgate Medical Center"]


def test_the_readers_facility_not_printed_on_the_page_is_not_used():
    text = f"{SMC}\nProgress note\nDate of service: 05/02/2026\nStable."
    lab = L.page_label({"facility": "Lakeview Imaging", "dates": [d("05/02/2026", "service")]}, text, None)
    assert not lab.facility_printed


def test_two_same_date_visits_whose_facilities_are_two_edits_apart_join():
    a = f"{SMC}\nED provider note\nDate of service: 05/02/2026\nNeck pain after a collision."
    b = "NORTHGAET MEDICAL CENTER\nNursing notes\nDate of service: 05/02/2026\nIce applied, resting."
    c = CUT.cut({"a.pdf": doc(a), "b.pdf": doc(b)})
    assert len(c.visits) == 1
    far = "NORTHGATE HEALTH CLINIC\nNursing notes\nDate of service: 05/02/2026\nIce applied, resting."
    assert len(CUT.cut({"a.pdf": doc(a), "b.pdf": doc(far)}).visits) == 2, "another facility stays apart"
    assert S.near("northgaet medical center", "northgate medical center") and not S.near("abc clinic", "xyz clinic")


MVH = "MESA VERDE HOSPITAL GILBERT"


def test_a_visit_named_with_its_department_joins_the_same_date_visit_of_its_hospital():
    a = f"{MVH}\nED provider note\nDate of service: 05/02/2026\nNeck pain after a collision."
    b = f"{MVH} EMERGENCY DEPARTMENT\nTriage record\nDate of service: 05/02/2026\nArrived by ambulance, collar on."
    (v,) = CUT.cut({"a.pdf": doc(a), "b.pdf": doc(b)}).visits.values()
    assert sorted({s.file_id for s in v.members}) == ["a.pdf", "b.pdf"]
    assert CUT.same_place("mesa verde hospital gilbert", "mesa verde hospital gilbert emergency department")


def test_department_words_never_join_two_places_that_share_only_a_name():
    a = "LAKESIDE URGENT CARE\nOffice visit\nDate of service: 05/02/2026\nLow back pain, lifting injury."
    b = "LAKESIDE IMAGING ASSOCIATES\nX-ray lumbar spine\nDate of service: 05/02/2026\nNo fracture seen."
    assert len(CUT.cut({"a.pdf": doc(a), "b.pdf": doc(b)}).visits) == 2
    assert not CUT.same_place("lakeside urgent care", "lakeside imaging associates")
    assert not CUT.same_place("lakeside clinic", "lakeside clinic radiology"), "one word left: never joins this way"


GARBLED_MRI = "~~ #@ RVW 4& ~~\nMRI lumbar spine without contrast\nExam date: 05/02/2026\nL4-5 disc protrusion."
LAKEVIEW = "LAKEVIEW IMAGING\nReport addendum\nDate of service: 05/02/2026\nCompared with prior radiographs."
NORTHGATE = f"{SMC}\nOffice visit\nDate of service: 05/02/2026\nLow back pain, seen after the MRI."
MRI_ROW = {1: {"facility": "Lakeview Imaging", "dates": [d("05/02/2026", "performed")]}}


class MriOnly(Rows):
    """The reader labels only the MRI file's page."""

    def answers(self, f: dict[str, Any], batch: list[Any]) -> dict[int, dict[str, Any]]:
        return super().answers(f, batch) if f["id"] == "mri.pdf" else {}


def test_a_visit_with_no_facility_joins_the_same_date_visit_the_reader_named_on_its_pages():
    files = {"mri.pdf": doc(GARBLED_MRI), "lv.pdf": doc(LAKEVIEW), "ng.pdf": doc(NORTHGATE)}
    c = CUT.cut(files, labels=MriOnly(MRI_ROW))
    assert c.files[0].labels[1].facility_printed is False, "the garbled letterhead does not print it"
    by_file = {s.file_id: k for k, v in c.visits.items() for s in v.members}
    assert by_file["mri.pdf"] == by_file["lv.pdf"] != by_file["ng.pdf"]


def test_a_visit_with_no_facility_whose_reader_name_matches_no_visit_stays_apart():
    files = {"mri.pdf": doc(GARBLED_MRI), "ng.pdf": doc(NORTHGATE)}
    c = CUT.cut(files, labels=MriOnly(MRI_ROW))
    assert len(c.visits) == 2
