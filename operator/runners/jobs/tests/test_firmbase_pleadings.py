"""The keeper's rules for every library slot past the first six (2026-12-22): which file names go to which slot,
and whose a court paper or a letter is. Every name and word here is invented; no names here were the rules'
source (they were written from the registry's kinds, then tried on these)."""

from __future__ import annotations

import io

import docx
import pytest

from jobs.firmbase import hunt_rules, own_papers as O

ROSTER = ["Dana Whitlow", "Marcus Lee"]
OFF = "Priya Hollander"


def _docx(paras: list[str], words: int = 1500) -> bytes:
    d = docx.Document()
    for p in [*paras[:5], " ".join(["word"] * words), *paras[5:]]:
        d.add_paragraph(p)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _pleading(caption: str, signer: str, tail: list[str] = ()) -> bytes:
    top = [f"{caption} (SBN 300)", "Example Law Group", "Attorneys for the party", "SUPERIOR COURT OF EXAMPLE"]
    return _docx([*top, "COMPLAINT FOR DAMAGES", "Respectfully submitted,", f"/s/ {signer}", signer, *tail])


def _slots(name: str) -> list[str]:
    return [k for k in hunt_rules.RULES if hunt_rules.classify(k, name)]


@pytest.mark.parametrize(
    ("name", "slot"),
    [
        ("Complaint for Damages - FINAL.docx", "complaint"),
        ("First Amended Complaint.docx", "complaint"),
        ("2nd Am Compl (filed).docx", "complaint"),
        ("Verified Complaint for Partition.docx", "complaint"),
        ("Cross-Complaint.docx", "cross_complaint"),
        ("Cross Complaint for Indemnity.docx", "cross_complaint"),
        ("XC v Doe Defendants.docx", "cross_complaint"),
        ("Answer to Complaint.docx", "answer"),
        ("Answer to First Amended Cross-Complaint.docx", "answer"),
        ("General Denial.docx", "answer"),
        ("Demurrer to Complaint.docx", "motion_package"),
        ("Notice of Motion and Motion to Strike.docx", "motion_package"),
        ("MPA ISO Motion for Summary Judgment.docx", "motion_package"),
        ("Opposition to Demurrer.docx", "motion_package"),
        ("Separate Statement ISO MSJ.docx", "separate_statement"),
        ("Response to OSC re Dismissal.docx", "osc_response"),
        ("Declaration re Order to Show Cause.docx", "osc_response"),
        ("Petition to Approve Compromise of Disputed Claim of Minor.docx", "minors_compromise"),
        ("Meet and Confer Letter.docx", "letter"),
        ("Ltr to defense counsel 3-4.docx", "letter"),
        ("Settlement Breakdown.docx", "settlement_statement"),
        ("Pleadings and Parties Chart.docx", "pleadings_chart"),
        ("Bates Index Plaintiff Production.docx", "production_list"),
        ("Trial Notebook.docx", "trial_binder"),
        ("Answers to Special Interrogatories Set One.docx", "discovery_response"),
        ("Mandatory Settlement Conference Statement.docx", "mediation_brief"),
    ],
)
def test_a_name_goes_to_exactly_its_slot(name, slot):
    assert _slots(name) == [slot]


@pytest.mark.parametrize(
    "name",
    [
        "Proof of Service of Summons and Complaint.docx",
        "Summons and Complaint.docx",
        "Civil Case Cover Sheet CM-010.docx",
        "Order on Demurrer to Complaint.docx",
        "Notice of Ruling on Motion to Strike.docx",
        "Order to Show Cause.docx",
        "Stipulation to Extend Time to Answer.docx",
        "Demand Letter to carrier.docx",
        "Rep Letter.docx",
        "Request for Dismissal of Complaint.docx",
        "Email re cross-complaint.docx",
    ],
)
def test_the_papers_around_a_pleading_go_to_no_slot(name):
    assert _slots(name) == []


@pytest.mark.parametrize("name", ["Complaint DRAFT.docx", "Cross-Complaint redline.docx", "Answer template.docx"])
def test_an_unfinished_pleading_is_never_a_candidate(name):
    counts: dict[str, int] = {}
    kind = _slots(name)[0]
    assert O.candidates(kind, [{"id": "f", "name": name}], counts) == [] and counts == {"not_final": 1}


def test_a_complaint_our_attorney_heads_and_signs_is_theirs():
    pick = O.judge("complaint", {"id": "f", "name": "Complaint.docx"}, _pleading("Dana Whitlow", "Dana Whitlow"),
                   ROSTER, None, False)  # fmt: skip
    assert isinstance(pick, O.Pick) and (pick.kind, pick.attorney_key) == ("complaint", "dana whitlow")


def test_the_other_sides_complaint_is_skipped_even_on_our_attorneys_matter():
    """The firm represents the defendant: the complaint in its file is the plaintiff's lawyer's. Our attorney is
    named only where it was served, and is the matter's attorney: neither makes it ours."""
    blob = _pleading(OFF, OFF, tail=["PROOF OF SERVICE", "Dana Whitlow, Esq.", "Example Law Group"])
    got = O.judge("complaint", {"id": "f", "name": "Complaint.docx"}, blob, ROSTER, "Dana Whitlow", False)
    assert got == O.Skip("no_roster_signer")


def test_a_complaint_the_operator_filed_is_refused():
    got = O.judge("complaint", {"id": "f", "name": "Complaint.docx"}, _pleading("Dana Whitlow", "Dana Whitlow"),
                  ROSTER, None, True)  # fmt: skip
    assert got == O.Skip("operator_paper")


def test_a_letter_is_its_signers_never_its_addressees():
    """A letter's top is its letterhead and its addressee: opposing counsel's letter to our attorney is not ours,
    and a copy line under the signature names no signer."""
    theirs = _docx(["Other Firm LLP", "Dana Whitlow, Esq.", "Example Law Group", "Re: the case", "Dear Counsel:",
                    "Very truly yours,", OFF, "cc: Marcus Lee"], words=300)  # fmt: skip
    got = O.judge("letter", {"id": "f", "name": "Letter.docx"}, theirs, ROSTER, None, False)
    assert got == O.Skip("no_roster_signer")
    ours = _docx(["Example Law Group", "Other Firm LLP", "Re: the case", "Dear Counsel:", "", "Very truly yours,",
                  "Marcus Lee", "cc: Dana Whitlow"], words=300)  # fmt: skip
    pick = O.judge("letter", {"id": "f", "name": "Letter.docx"}, ours, ROSTER, None, False)
    assert isinstance(pick, O.Pick) and pick.attorney_key == "marcus lee"
