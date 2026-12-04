"""Page labels over the line cutter (``medchron/visits/labels``, ``sections.cut_file``), at $0.

A reader states each page's dates with their roles, its facility, whether a
document starts on it and a stay's admit and discharge dates; code accepts a
date only by its role, a line of the page that prints it and names no
signature, loss, print or fax, the date of birth, and the stay. One test per
risk row of the design, and the date-of-birth refusal. Every file and name
here is invented.
"""

from __future__ import annotations

from typing import Any

from jobs.medchron.visits import cut as CUT, labels as L, signals as S

FAC = "MERIDIAN GENERAL HOSPITAL"
CLINIC = "BRIGHTWATER FAMILY CLINIC"


def doc(*pages: str) -> str:
    return "".join(f"[p.{i + 1}]\n{body.strip()}\n" for i, body in enumerate(pages))


def d(as_printed: str, role: str) -> dict[str, str]:
    return {"as_printed": as_printed, "role": role, "line": ""}


class Rows(L.Labeller):
    """A reader answering from {(file id, page): row}; unlisted pages are not labelled."""

    def __init__(self, rows: dict[tuple[str, int], dict[str, Any]], dob: str | None = None) -> None:
        super().__init__(dob)
        self.rows = rows

    def answers(self, f: dict[str, Any], batch: list[Any]) -> dict[int, dict[str, Any]]:
        return {pg.number: {"page": pg.number, **self.rows[(f["id"], pg.number)]}
                for pg in batch if (f["id"], pg.number) in self.rows}  # fmt: skip


def all_placed(files: dict[str, str], c: CUT.Cut) -> None:
    assert CUT.partition_problems(c.files, c) == [] and CUT.date_problems(c) == []


STAY = {"admit": "01/05/2026", "discharge": "01/09/2026"}
STAY_BANNER = f"{FAC}\nInpatient record   Adm: 01/05/2026   Disch: 01/09/2026"


def test_a_stay_page_keys_by_its_performed_date_never_its_admit_line():
    files = {"stay.pdf": doc(
        f"{STAY_BANNER}\nRadiology report\nPerformed: 01/07/2026\nCT of the abdomen with contrast, no acute findings.",
    )}  # fmt: skip
    rows = {("stay.pdf", 1): {"facility": FAC, "starts_document": True, "stay": STAY,
                              "service_dates": [d("01/05/2026", "admission"), d("01/09/2026", "discharge"),
                                                d("01/07/2026", "performed")]}}  # fmt: skip
    c = CUT.cut(files, labels=Rows(rows))
    assert sorted(c.visits) == [("2026-01-07", FAC)]
    all_placed(files, c)


def test_a_mid_note_page_printing_only_its_stay_line_continues_the_note_above():
    files = {"stay.pdf": doc(
        f"{STAY_BANNER}\nProgress note\nDate of service: 01/06/2026\nAbdominal pain improved overnight.",
        f"{STAY_BANNER}\nTolerating clear liquids. Plan to advance diet and ambulate in the hall.",
    )}  # fmt: skip
    rows = {("stay.pdf", 2): {"facility": FAC, "starts_document": False, "stay": STAY,
                              "service_dates": [d("01/05/2026", "admission"), d("01/09/2026", "discharge")]}}  # fmt: skip
    c = CUT.cut(files, labels=Rows(rows))
    assert sorted(c.visits) == [("2026-01-06", FAC)]
    assert c.residual == []
    assert {p for s in c.visits[("2026-01-06", FAC)].sections for p in s.pages} == {1, 2}
    all_placed(files, c)


def test_a_stay_date_outside_admit_to_discharge_is_refused():
    lab = L.page_label({"stay": STAY, "service_dates": [d("01/12/2026", "service")]},
                       f"{STAY_BANNER}\nSeen 01/12/2026 in the clinic.", None)  # fmt: skip
    assert lab.date is None and lab.dates == ()


def test_a_cumulative_therapy_page_with_two_session_dates_is_residual_unless_its_lines_split_it():
    rows_of = {"facility": CLINIC, "starts_document": True,
               "service_dates": [d("02/03/2026", "service"), d("02/05/2026", "service")]}  # fmt: skip
    table = (f"{CLINIC}\nPhysical therapy flowsheet\nVisit dates   02/03/2026   02/05/2026\n"
             "Ther ex        15 min       20 min\nGait training  --           10 min")  # fmt: skip
    files = {"pt.pdf": doc(table)}
    c = CUT.cut(files, labels=Rows({("pt.pdf", 1): rows_of}))
    lab = c.files[0].labels[1]
    assert lab.date is None and lab.dates == ("2026-02-03", "2026-02-05")
    assert c.visits == {} and c.residual == [("pt.pdf", 1)], "no single date keys a page printing two"
    all_placed(files, c)
    split = (f"{CLINIC}\nPhysical therapy flowsheet\nSession 02/03/2026   Ther ex 15 min, manual 10 min\n"
             "Session 02/05/2026   Ther ex 20 min, gait training 10 min")  # fmt: skip
    files = {"pt.pdf": doc(split)}
    c = CUT.cut(files, labels=Rows({("pt.pdf", 1): rows_of}))
    assert sorted(c.visits) == [("2026-02-03", CLINIC), ("2026-02-05", CLINIC)], "its own lines cut it"
    all_placed(files, c)


def test_a_lab_page_keys_by_its_collected_date_never_its_reported_date():
    files = {"lab.pdf": doc(f"{FAC}\nLaboratory\nCollected: 01/14/2026 07:40\nReported: 01/15/2026 11:02\n"
                            "Hemoglobin 13.1 g/dL, white count 8.2")}  # fmt: skip
    rows = {("lab.pdf", 1): {"facility": FAC, "starts_document": True,
                             "service_dates": [d("01/14/2026", "collected"), d("01/15/2026", "reported")]}}  # fmt: skip
    c = CUT.cut(files, labels=Rows(rows))
    assert sorted(c.visits) == [("2026-01-14", FAC)]
    all_placed(files, c)


def test_a_page_whose_only_date_is_its_fax_stamp_keys_nothing():
    files = {"fx.pdf": doc(
        "03/02/2026 14:10  FROM: (555) 555-0100  RECORDS  P. 004/012\n"
        f"{CLINIC}\nMedication list\nIbuprofen 600 mg three times daily with food.",
    )}  # fmt: skip
    rows = {("fx.pdf", 1): {"facility": CLINIC, "starts_document": True,
                            "service_dates": [d("03/02/2026", "service")]}}  # fmt: skip
    c = CUT.cut(files, labels=Rows(rows))
    assert c.files[0].labels[1].date is None
    assert c.visits == {} and c.residual == [("fx.pdf", 1)]
    all_placed(files, c)


def test_an_ed_visit_on_the_loss_date_keys_by_its_service_line_never_the_loss_line():
    page = (f"{FAC}\nEmergency department\nDate of injury: 01/14/2026\nArrival: 01/14/2026 18:20\n"
            "Restrained driver, rear-ended at a light. Neck pain.")  # fmt: skip
    files = {"ed.pdf": doc(page)}
    rows = {("ed.pdf", 1): {"facility": FAC, "starts_document": True,
                            "service_dates": [d("01/14/2026", "service")]}}  # fmt: skip
    c = CUT.cut(files, labels=Rows(rows))
    assert sorted(c.visits) == [("2026-01-14", FAC)]
    only_loss = f"{FAC}\nIncident summary\nDate of injury: 01/14/2026\nRestrained driver, rear-ended at a light."
    assert not L.acceptable("2026-01-14", only_loss, None, None), "a loss line alone keys nothing"
    all_placed(files, c)


def test_the_date_of_birth_never_keys_a_page_in_either_century():
    text = f"{CLINIC}\nWell visit\nBorn 6/14/86\nVisit 03/03/2026"
    row = {"service_dates": [d("6/14/86", "service")]}
    assert L.page_label(row, text, "1986-06-14").date is None
    assert L.page_label(row, text, None).date == S.dates_in("6/14/86")[0], "without the date of birth it would key"
    row2 = {"service_dates": [d("03/03/2026", "service")]}
    assert L.page_label(row2, text, "1986-06-14").date == "2026-03-03"


def test_a_page_with_an_opening_line_is_cut_by_its_lines_whatever_its_label_says():
    files = {"n.pdf": doc(f"{CLINIC}\nOffice visit\nDate of service: 04/01/2026\nKnee pain, improving.")}
    rows = {("n.pdf", 1): {"facility": CLINIC, "service_dates": [d("04/02/2026", "service")]}}
    c = CUT.cut(files, labels=Rows(rows))
    assert sorted(c.visits) == [("2026-04-01", CLINIC)]


def test_recorded_labels_replay_to_the_same_cut():
    files = {"lab.pdf": doc(f"{FAC}\nLaboratory\nCollected: 01/14/2026 07:40\nHemoglobin 13.1 g/dL")}
    rows = {("lab.pdf", 1): {"facility": FAC, "service_dates": [d("01/14/2026", "collected")]}}
    reader = Rows(rows)
    first = CUT.cut(files, labels=reader)
    again = CUT.cut(files, labels=L.Replay(reader.recorded))
    assert sorted(first.visits) == sorted(again.visits) == [("2026-01-14", FAC)]
