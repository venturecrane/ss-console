"""A date of service is judged by the words that label it, a bill's file is cut page by page, and a care
page that prints its charges is care. $0, no model.

Three ways a record's visit went missing or was filed under another date:

* a date of service on a line that also printed a date of birth, a next appointment or a follow-up was
  refused with the whole line, and a patient banner line ("Patient ... DOB ... DOS ...") was dropped before
  its date of service was looked for, so the page joined the visit above it or was left undated;
* a file the sorter called a bill was never cut into visits, whatever care pages it held;
* a care page that also printed a charges block (a therapy daily note, an ambulance report) was a bill.

Every name, number and date here is invented.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from packs.law_ca.chronology import visit_steps
from packs.law_ca.chronology.cut import api as CUT, billing, labels as L, sessions as SN, signals as S
from packs.law_ca.tests.cut_support import Rows, all_placed, cut, d, doc

CLINIC = "JUNIPER RIDGE THERAPY"


def test_a_visit_date_keys_its_page_and_a_birth_date_on_the_same_line_never_does():
    for line in (
        "Name: Kit Arden  MRN 123  Visit Date: 05/06/2024  Birth date: 02/03/1975",
        "Name: Kit Arden MRN 123 Visit Date: 05/06/2024 Birth date: 02/03/1975",  # one space between fields
        "Birth date: 02/03/1975 | Seen: 05/06/2024 | Room 4",  # the birth date first, bars between fields
    ):
        row = {"dates": [d("05/06/2024", "service"), d("02/03/1975", "service")]}  # a reader that misread one
        lab = L.page_label(row, f"{line}\nKnee pain after a fall, swelling improving.", None)
        assert lab.date == "2024-05-06" and lab.dates == ("2024-05-06",), (line, lab)


def test_a_date_its_own_words_name_as_another_visit_never_keys():
    for line in ("Next appointment: 06/01/2024", "Follow-up appt 06/01/2024", "Seen 05/06/2024, return 06/01/2024"):
        lab = L.page_label({"dates": [d("06/01/2024", "service")]}, f"{line}\nHome exercises reviewed.", None)
        assert lab.date is None and lab.dates == (), line


def test_a_signature_line_still_keys_nothing():
    lab = L.page_label({"dates": [d("05/07/2024", "service")]},
                       "Electronically signed by Pat Vane, PT on 05/07/2024\nEnd of note.", None)  # fmt: skip
    assert lab.date is None


DAYS = ("05/06/2024", "05/13/2024", "05/20/2024")


def _sessions(top: str) -> dict[str, str]:
    return {"pt.pdf": doc(*(f"{CLINIC}\n{top.format(day=day)}\nDaily note\nTherapeutic exercise 30 min, "
                            "manual therapy 15 min. Lumbar flexion improving." for day in DAYS))}  # fmt: skip


def test_three_weekly_sessions_whose_dated_line_prints_the_birth_date_are_three_visits():
    files = _sessions("Patient: Kit Arden   DOB: 02/03/1975   DOS: {day}")
    rows = {("pt.pdf", n): {"facility": CLINIC, "starts": True, "dates": [d(day, "service")]}
            for n, day in enumerate(DAYS, 1)}  # fmt: skip
    c = cut(files, labels=Rows(rows, dob="1975-02-03"))
    assert sorted(day for day, _ in c.visits) == ["2024-05-06", "2024-05-13", "2024-05-20"]
    assert c.residual == []
    all_placed(c)


def test_a_note_date_heading_that_also_prints_the_birth_date_opens_its_own_note_with_no_reader():
    files = _sessions("Date of service: {day}    DOB: 02/03/1975    Acct 88123")
    c = cut(files)
    assert sorted(day for day, _ in c.visits) == ["2024-05-06", "2024-05-13", "2024-05-20"]
    all_placed(c)


def test_a_page_of_sessions_whose_headings_print_the_birth_date_is_cut_at_each_heading():
    page = (f"{CLINIC}\nCumulative treatment record\nSession 3 - 05/20/2024   DOB 02/03/1975\n"
            "Ther ex 20 min, gait training 10 min.\nSession 4 - 05/27/2024   DOB 02/03/1975\n"
            "Ther ex 25 min, balance work 10 min.")  # fmt: skip
    assert SN.heading("Session 3 - 05/20/2024   DOB 02/03/1975") == (
        "2024-05-20",
        "Session 3 - 05/20/2024   DOB 02/03/1975",
    )
    assert (
        SN.heading("Next session 06/03/2024") is None and SN.heading("Session 5 signed by P. Vane 06/03/2024") is None
    )
    row = {"facility": CLINIC, "starts": True, "dates": [d("05/20/2024", "service"), d("05/27/2024", "service")]}
    c = cut({"pt.pdf": doc(page)}, labels=Rows({("pt.pdf", 1): row}, dob="1975-02-03"))
    assert sorted(day for day, _ in c.visits) == ["2024-05-20", "2024-05-27"]
    all_placed(c)


def test_a_heading_naming_the_next_visit_still_opens_nothing():
    assert S.opening("Date: 06/01/2024 next appointment") is None
    assert S.opening("Next visit date: 06/01/2024") is None
    got = S.opening("Date: 05/06/2024   Next appointment: 06/01/2024")
    assert got is not None and got.date == "2024-05-06"


STATEMENT = ("LAKEVIEW ORTHOPEDIC GROUP\nPatient: Kit Arden   Account 55-1201\nITEMIZED STATEMENT\n"
             "05/06/2024  99204  New patient visit        $310.00\n"
             "05/06/2024  73562  X-ray knee, 3 views       $140.00\nTotal charges  $450.00\nBalance due  $450.00")  # fmt: skip
ACCOUNT = "LAKEVIEW ORTHOPEDIC GROUP\nAccount summary\nInsurance: Mesa Mutual, member 0001\nStatement date: 06/30/2024"
NOTE = ("LAKEVIEW ORTHOPEDIC GROUP\nOffice visit\nDate of service: 05/06/2024\nChief complaint: right knee pain.\n"
        "Assessment: medial meniscus strain. Plan: home exercise program, recheck in 4 weeks.")  # fmt: skip
RECHECK = ("LAKEVIEW ORTHOPEDIC GROUP\nOffice visit\nDate of service: 06/03/2024\nChief complaint: knee recheck.\n"
           "Assessment: improving. Plan: continue home exercise program.")  # fmt: skip
PT_NOTE = ("DESERT BLOOM PHYSICAL THERAPY\nDaily treatment note\nTreatment provided: therapeutic exercise, gait "
           "training.\nPatient tolerated session without increase in symptoms.\nCharges\n97110 x2   $96.00\n"
           "97116 x1   $48.00\nTotal charges $144.00   Balance $144.00")  # fmt: skip
AMBULANCE = ("COPPER CANYON AMBULANCE\nPatient care report\nNarrative: Responded to a two-vehicle collision. Patient "
             "found seated in the driver seat, alert, complaining of neck pain. C-collar applied, transported to "
             "Mesa General without change.\nBilling\nA0427 ALS emergency  $1,250.00\nA0425 mileage 9 mi  $171.00\n"
             "Total charges $1,421.00   Amount due $1,421.00")  # fmt: skip
CHIRO = ("SAGE POINT CHIROPRACTIC\nVisit record\nProcedures performed: spinal manipulation C5-C7, electrical "
         "stimulation 15 min\nResponse to treatment: reports less stiffness on rotation.\nFee schedule\n98940  $55.00\n"
         "97014  $25.00\nPayment received  $80.00   Balance $0.00")  # fmt: skip


def test_a_care_page_that_prints_its_charges_is_care_and_a_bare_statement_is_billing():
    for page in (PT_NOTE, AMBULANCE, CHIRO):
        assert not billing.is_billing(page), page.splitlines()[0]
        assert S.residual_page(page, (), bill=True) is None, page.splitlines()[0]
    assert billing.is_billing(STATEMENT)
    assert S.residual_page(STATEMENT, ()) == "billing"


def test_a_bills_file_is_cut_page_by_page_its_bare_pages_billing_and_its_care_page_a_visit():
    pages = [{"file": "lakeview.pdf", "page": n, "text": t, "bill": True}
             for n, t in enumerate((STATEMENT, ACCOUNT, NOTE), 1)]  # fmt: skip
    got = CUT.cut_records(pages, {}, None)
    assert [v.date for v in got.visits] == ["2024-05-06"]
    assert got.visits[0].pages == (("lakeview.pdf", 3),)
    assert got.residual == {("lakeview.pdf", 1): "billing", ("lakeview.pdf", 2): "billing"}


class _Ctx:
    """The results ``visits_step`` and ``left_out`` read, as a job holds them."""

    def __init__(self, texts: dict[str, dict[int, str]], bills: list[str]) -> None:
        self.blobs: dict[str, bytes] = {}
        files = [{"file": f, "pages": [{"file": f, "page": p, "has_text": True, "text": None, "image": None}
                                       for p in ps]} for f, ps in texts.items()]  # fmt: skip
        keyed = {f"{f}#{p}": t for f, ps in texts.items() for p, t in ps.items()}
        self.results: dict[str, Any] = {
            "pages": {"files": files, "bills": bills},
            "whose": {"verdicts": {k: {"verdict": "client"} for k in keyed}},
            "labels": {"texts": self.keep("texts.json", json.dumps(keyed).encode()), "labels": {}, "failed_pages": []},
        }

    def result_of(self, step: str) -> Any:
        return self.results[step]

    def inputs(self) -> dict[str, Any]:
        return {"matter": "m-1"}

    def keep(self, name: str, data: bytes) -> dict[str, Any]:
        sha = hashlib.sha256(data).hexdigest()
        self.blobs[sha] = data
        return {"name": name, "sha256": sha, "size": len(data)}

    def kept(self, ref: dict[str, Any]) -> bytes:
        return self.blobs[ref["sha256"]]


def test_the_job_cuts_a_bills_care_page_into_a_visit_and_names_a_records_billing_page_in_the_notes():
    ctx = _Ctx({"lakeview.pdf": {1: STATEMENT, 2: ACCOUNT, 3: NOTE}, "records.pdf": {1: STATEMENT, 2: RECHECK}},
               bills=["lakeview.pdf"])  # fmt: skip
    done = visit_steps.visits_step(ctx)
    ctx.results["visits"] = done.result
    visits = done.result["visits"]
    assert sorted({tuple(p) for v in visits for p in v["pages"]}) == [("lakeview.pdf", 3), ("records.pdf", 2)]
    notes = visit_steps.left_out(ctx)
    assert {"file": "records.pdf", "page": 1, "code": "billing"} in notes, "a record's bill page is named"
    assert not [n for n in notes if n["file"] == "lakeview.pdf"], "a bill's own bill pages are not"


def _keyed(line: str, day: str, dob: str | None = None) -> str | None:
    """The date the page whose first line is `line` keys to, when a reader calls `day` its service date."""
    return L.page_label({"dates": [d(day, "service")]}, f"{line}\nKnee pain, improving.", dob).date


def test_a_label_set_apart_from_its_date_by_columns_a_tab_or_a_bar_still_labels_it():
    for line, day in (
        ("Next Appt:     06/10/2024", "06/10/2024"),
        ("Next appointment:\t06/10/2024", "06/10/2024"),
        ("Date of Injury:    04/01/2024", "04/01/2024"),
        ("DOI    04/01/2024    DOS 05/06/2024", "04/01/2024"),
        ("Follow-up:  06/10/2024", "06/10/2024"),
        ("Printed:   07/01/2024", "07/01/2024"),
        ("Date of accident | 04/01/2024 | Seen 05/06/2024", "04/01/2024"),
        ("DOB:    02/03/1975", "02/03/1975"),
        ("Next visit\t\t06/17/2024\tRoom 2", "06/17/2024"),  # a label with no colon, two tabs off
        ("Injury date ;  03/30/2024 ;  Visit 05/06/2024", "03/30/2024"),
    ):
        assert _keyed(line, day) is None, line
    assert _keyed("DOI    04/01/2024    DOS 05/06/2024", "05/06/2024") == "2024-05-06"
    assert _keyed("Date of accident | 04/01/2024 | Seen 05/06/2024", "05/06/2024") == "2024-05-06"
    assert _keyed("DOS:      05/06/2024", "05/06/2024") == "2024-05-06", "a service label far off its date"


def test_a_visit_its_own_label_calls_a_follow_up_return_or_last_name_still_keys():
    for line in (
        "Follow-up visit 05/06/2024",
        "Return visit 05/06/2024",
        "Date: 05/06/2024 Follow-up visit",
        "Last Name: ROE First Name: JANE DOS: 05/06/2024",
        "DOS 05/06/2024 Prior auth #A123",
        "Post-op follow up exam 05/06/2024",
        "Prior authorization: approved   DOS: 05/06/2024",
    ):
        assert _keyed(line, "05/06/2024") == "2024-05-06", line
    for line in ("Follow-up appointment 05/06/2024", "Return in 2 weeks, 05/06/2024", "Last seen 05/06/2024",
                 "Return to clinic on 05/06/2024", "Previous visit: 05/06/2024"):  # fmt: skip
        assert _keyed(line, "05/06/2024") is None, line


def test_an_unlabelled_date_in_a_patient_banner_is_never_the_date_of_service_on_its_own():
    for line in ("ROE, JANE   02/03/1975   F", "Arden, Kit  02/03/1975  Female  Age 49"):
        assert _keyed(line, "02/03/1975") is None, line
    assert _keyed("ROE, JANE   F   DOS 05/06/2024", "05/06/2024") == "2024-05-06"
    assert _keyed("ROE, JANE   F\nSeen 05/06/2024 for knee pain.", "05/06/2024") == "2024-05-06"


LEDGER = "LAKEVIEW ORTHOPEDIC GROUP\nPatient statement\n{extra}\n05/06/2024  99213  Office visit  $165.00\n" \
         "05/20/2024  99213  Office visit  $165.00\nPayments  $0.00\nBalance due  $330.00"  # fmt: skip
NOT_CARE = {
    "an insurance plan": LEDGER.format(extra="Plan: Blue Shield PPO"),
    "a bare diagnosis header": LEDGER.format(extra="Diagnosis:\nM25.561"),
    "a follow-up appointment": LEDGER.format(extra="Follow-up appointment 06/10/2024"),
    "a pharmacy statement": "MESA PHARMACY\nPrescription statement\nMedications:\nAllergies: NKDA\n"
    "05/06/2024  Ibuprofen 800 mg #30  $12.00\n05/20/2024  Cyclobenzaprine 10 mg #20  $9.00\n"
    "Insurance paid  $15.00\nBalance  $6.00",
    "a lien letter": "NOTICE OF LIEN\nRe: Kit Arden\nPatient was seen and treated at our office for injuries "
    "from the accident.\nThe patient reports ongoing pain.\nOur charges total $1,240.00 and remain unpaid.",
    "a primary plan and a dx line": LEDGER.format(extra="Primary plan: Mesa Mutual HMO\nDx: M54.5 Low back pain"),
}


def test_a_statement_with_one_care_looking_line_is_still_billing_in_a_bill_and_in_a_record():
    for why, page in NOT_CARE.items():
        assert S.residual_page(page, (), bill=True) == "billing", why
        assert not billing.clinical(page), why
    assert billing.is_billing(NOT_CARE["a pharmacy statement"]), "a pharmacy statement in a record file too"
    for page in (PT_NOTE, AMBULANCE, CHIRO, NOTE):
        assert S.residual_page(page, (), bill=True) is None, page.splitlines()[0]


CARE_ON_A_BILL = {
    "a SOAP note": "S: neck pain improved\nO: decreased cervical motion\nA: cervical sprain\nP: continue 3x/wk\n"
    "98941 $65.00\n97140 $45.00",
    "a daily note": "Daily Note 05/06/2024\nPatient tolerated treatment well.\n97110 x2 $90.00\n97140 $45.00\n"
    "Total charges $135.00",
    "an adjustment line with a pain score": "DOS 05/06/2024 Adj C/T/L Pain 5/10\n98941 $65.00\n97014 $25.00",
    "a visit with a blood pressure": "Office visit 05/13/2024\nBP 128/82, recheck shoulder\n99213 $110.00\n"
    "Balance due $110.00",  # a variation: a labelled value alone, on a ledger
}


def test_one_strong_sign_of_care_keeps_a_page_with_charges_as_care_even_in_a_bill():
    for why, page in CARE_ON_A_BILL.items():
        assert S.residual_page(page, (), bill=True) is None, why
        assert billing.clinical(page), why


def test_a_date_after_a_report_title_or_a_name_with_a_middle_initial_keys():
    for line in (
        "MRI, CERVICAL SPINE W/O CONTRAST    05/06/2024",
        "XR, LUMBAR SPINE 3 VIEWS   05/06/2024",
        "Therapist: John F. Kennedy PT   05/06/2024",
        "Provider: Dr. M. Lee    05/06/2024",
        "SMITH, MARY  F  Appt: 05/06/2024",
        "ROE, JANE   02/03/1975   F   Reported 05/06/2024",
        "Sex: F   Arrival 05/06/2024",
        "CT, HEAD WITHOUT CONTRAST\t05/06/2024\tM. Ortiz, MD",  # a variation: tab fields, an initial after
    ):
        assert _keyed(line, "05/06/2024") == "2024-05-06", line
    for line in ("Sex: F   05/06/2024", "F  Age 49   05/06/2024"):  # a banner's bare date still never keys
        assert _keyed(line, "05/06/2024") is None, line


def test_a_follow_up_visit_type_in_the_field_before_a_date_does_not_refuse_it():
    for line in (
        "Visit Type: Follow-up    05/06/2024",
        "Encounter: Follow-up\t05/06/2024",
        "Reason: Follow up    05/06/2024",
        "Appointment type: Return | 05/06/2024",  # a variation: a bar, "return" as the type
    ):
        assert _keyed(line, "05/06/2024") == "2024-05-06", line
    for line in ("Visit Type: Follow-up appointment    05/06/2024", "Follow-up:  05/06/2024",
                 "Note: last seen    05/06/2024"):  # fmt: skip
        assert _keyed(line, "05/06/2024") is None, line
