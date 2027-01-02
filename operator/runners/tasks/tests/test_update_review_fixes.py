"""The code review of #3186 (2026-10-13): each defect it reproduced, as a
test that fails on the reviewed head (f9f6c0fc) and passes after the fix.
Plus the per-page vision routing the offline real-file run found. Every
value is invented."""

from __future__ import annotations


# ---- fix 12: an image page inside a text-layer PDF goes to vision ---------------------
# ---- fix 13: a name is a name -------------------------------------------------------
def test_capitalised_words_after_patient_are_not_a_name() -> None:
    from tasks.medchron.gates import foreign_identity as FI

    assert FI.findings("Patient: Denies Neck Pain since the visit", {"Example"}, set()) == []
    assert FI.findings("Patient Name: Gamma Other", {"Example"}, set()) == [
        "a patient name without the client's surname"
    ]


# ---- fix 14: the handwriting field is required -------------------------------------
# ---- fix 13b: the client's own first name on a billing label is the client --------
def test_a_label_with_the_clients_first_name_does_not_hold_and_another_person_still_does() -> None:
    from tasks.medchron.gates import foreign_identity as FI

    billing = (
        "Example Billing Summary\nPatient: Alpha Self Pay\nAccount for Alpha Example\n"
        "Guarantor statement for Alpha Example, DOB: 05/15/1983\n"
    )
    assert FI.findings(billing, {"Example"}, {"05/15/1983"}, {"Alpha"}) == []
    other = "Patient: Gamma Other\nDOB: 05/05/1990\nAccount for Alpha Example\n"
    got = FI.findings(other, {"Example"}, {"05/15/1983"}, {"Alpha"})
    assert "a patient name without the client's surname" in got
    assert "a date of birth 05/05/1990 that is not the client's" in got


# ---- fix 13c: a form question is not a patient label -------------------------------
def test_form_questions_about_the_patient_never_hold_and_another_person_still_does() -> None:
    from tasks.medchron.gates import foreign_identity as FI

    client = ({"Example"}, {"05/15/1983"}, {"Alpha"})
    for question in (
        "Does the patient: Yes No have a ride to the appointment",
        "Is the patient: Yes No able to bear weight",
        "Transportation was arranged for the patient:Yes IHSS",
        "Patient: Yes No",
    ):
        assert FI.findings(question + "\nAlpha Example seen today.", *client) == [], question
    for other in ("Patient: Jane Roe\nDOB: 05/05/1990", "Patient Name: Roe, Jane\nDOB: 05/05/1990"):
        got = FI.findings(other, *client)
        assert "a patient name without the client's surname" in got, other
        assert "a date of birth 05/05/1990 that is not the client's" in got, other
    assert FI.findings("Name: Alpha Example  Patient: Jane Roe", *client)  # a label after a field gap
