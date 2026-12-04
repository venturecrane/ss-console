"""Dated pages that are not care leave the visits (``nonvisits``), a residual
care page of one visit's date joins it (``carry.dated_care``), and the counts
of the pages the chronology leaves out (``listing.kinds_left_out``), at $0.

Every file, name and date here is invented.
"""

from __future__ import annotations

from typing import Any

from jobs.medchron.visits import cut as CUT, labels as L, ledger as LG, listing as LS, relation as RL

CLINIC = "NORTHGATE MEDICAL CENTER"
SPINE = "MESA VERDE SPINE CENTER"
CLAIM = RL.Claim("neck strain", "2025-03-04")

EOB = (
    "EXPLANATION OF BENEFITS\nDate of service: 04/02/2025\nClaim number 55120\n"
    "Provider charge 240.00\nPlan paid 180.00\nPatient owes 60.00\nThis is not a bill."
)
FILING = (
    "SUPERIOR COURT OF THE STATE\nNOTICE OF HEARING\nDate: 04/03/2025\n"
    "The hearing on the motion is set in department 12 before the assigned judge."
)


class NoLabels(L.Labeller):
    def __init__(self) -> None:
        super().__init__(None)

    def answers(self, f: dict[str, Any], batch: list[Any]) -> dict[int, dict[str, Any]]:
        return {}


def visit_page(fac: str, printed: str, *body: str) -> str:
    return f"{fac}\nOFFICE VISIT\nDate of service: {printed}\n" + "\n".join(body)


def care(*body: str) -> str:
    return "\n".join(["PROGRESS NOTE", *body])


def doc(*pages: str) -> str:
    return "".join(f"[p.{i + 1}]\n{body.strip()}\n" for i, body in enumerate(pages))


def cut(**files: list[str]) -> CUT.Cut:
    c = CUT.cut({f"{name}.pdf": doc(*pages) for name, pages in files.items()}, labels=NoLabels())
    assert CUT.partition_problems(None, c) == []
    return c


def dates(c: CUT.Cut) -> dict[str, list[tuple[str, int]]]:
    return {v.date: sorted({(s.file_id, p) for s in v.prints.kept for p in s.pages}) for v in c.visits.values()}


def holds(c: CUT.Cut) -> None:
    decisions = RL.decide(c, CLAIM)
    assert LG.ledger_holds(c, decisions, LS.listing(c, None))


# ---------------------------------------------------------------------------
# Non-visits
# ---------------------------------------------------------------------------


def test_a_dated_eob_only_visit_is_billing_residual():
    c = cut(a=[EOB, visit_page(CLINIC, "05/07/2025", "Chief complaint: neck pain")])
    assert list(dates(c)) == ["2025-05-07"]
    assert c.files[0].residual_pages.get(1) == "billing"
    assert {p for p, _, _ in c.files[0].residual} == {1}
    holds(c)


def test_a_dated_court_filing_is_listed_by_kind():
    c = cut(a=[FILING, visit_page(CLINIC, "05/07/2025", "Chief complaint: neck pain")])
    assert list(dates(c)) == ["2025-05-07"]
    assert [(r.kind, r.pages) for r in LS.listing(c, None)] == [("Court or legal filing", [1])]
    holds(c)


def test_a_visit_with_one_clinical_page_and_one_bill_page_stays():
    c = cut(a=[visit_page(CLINIC, "04/02/2025", "Chief complaint: neck pain", "Assessment: cervical strain"), EOB])
    assert "2025-04-02" in dates(c)
    assert ("a.pdf", 1) in dates(c)["2025-04-02"]
    holds(c)


def test_a_care_heading_keeps_a_billing_titled_page_a_visit():
    page = EOB + "\nAssessment: cervical strain, improving"
    c = cut(a=[page, visit_page(CLINIC, "05/07/2025", "Chief complaint: neck pain")])
    assert "2025-04-02" in dates(c), "control: a care heading on the page keeps the visit"


# ---------------------------------------------------------------------------
# Dated care pages join their one visit
# ---------------------------------------------------------------------------

NOTE = care("Assessment: neck tenderness on exam, improving.", "Electronically signed by the provider 04/02/2025")
APRIL, MAY = (
    visit_page(CLINIC, "04/02/2025", "Chief complaint: neck pain"),
    visit_page(CLINIC, "05/07/2025", "Chief complaint: neck pain"),
)


def test_a_residual_care_page_printing_one_visits_date_joins_it():
    c = cut(a=[NOTE, APRIL, MAY])
    assert dates(c)["2025-04-02"] == [("a.pdf", 1), ("a.pdf", 2)]
    assert 1 not in c.files[0].residual_pages
    holds(c)


def test_a_care_page_whose_date_two_visits_hold_in_its_file_stays_residual():
    c = cut(a=[NOTE, APRIL, visit_page(SPINE, "04/02/2025", "Chief complaint: low back pain"), MAY])
    assert len([v for v in c.visits.values() if v.date == "2025-04-02"]) == 2
    assert c.files[0].residual_pages.get(1) == "undated"


def test_a_care_page_printing_another_visits_date_too_stays_residual():
    note = NOTE + "\nNext visit planned for 05/07/2025"
    c = cut(a=[note, APRIL, MAY])
    assert c.files[0].residual_pages.get(1) == "undated"


def test_a_care_page_never_joins_a_visit_of_another_file():
    june, july = (visit_page(CLINIC, d, "Chief complaint: neck pain") for d in ("06/01/2025", "07/01/2025"))
    c = cut(a=[APRIL], b=[NOTE, june, july])
    assert dates(c)["2025-04-02"] == [("a.pdf", 1)]
    assert c.files[1].residual_pages.get(1) == "undated"


# ---------------------------------------------------------------------------
# The counts behind the one line of pages left out
# ---------------------------------------------------------------------------


def test_kinds_left_out_counts_listed_pages_by_kind_and_billing_pages():
    c = cut(
        a=[
            EOB,
            FILING,
            FILING.replace("04/03", "04/04"),
            visit_page(CLINIC, "05/07/2025", "Chief complaint: neck pain"),
        ]
    )
    rows = LS.listing(c, None)
    assert LS.kinds_left_out(c, rows) == ({"Court or legal filing": 2}, 1)
    assert LS.kinds_left_out(c, []) == ({}, 1)
