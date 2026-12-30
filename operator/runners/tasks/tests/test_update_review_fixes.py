"""The code review of #3186 (2026-10-13): each defect it reproduced, as a
test that fails on the reviewed head (f9f6c0fc) and passes after the fix.
Plus the per-page vision routing the offline real-file run found. Every
value is invented."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace


# ---- fix 12: an image page inside a text-layer PDF goes to vision ---------------------
def test_the_vision_pass_merges_an_image_page_into_the_document_text() -> None:
    from tasks.stages.transcript import merge_pages, split_pages

    native = "[p.1]\nTyped one\n[p.2]\nTyped two\n[p.3]\n\n"
    out = merge_pages(native, {3: "Handwritten visit note"}, [3])
    got = split_pages(out)
    assert got[1] == ("", "Typed one\n") and got[3][0] == " (machine transcription)"
    assert "Handwritten visit note" in got[3][1]


def test_the_vision_stage_reads_only_the_image_pages_of_a_text_layer_pdf(
    task_dir: Path, firm_config_path: Path, data_root: Path
) -> None:
    from tasks.stages import vision
    from jobs_testkit import make_pdf
    from test_paid_stages import Scripted, _msg, _seed_scan, _sr

    client = Scripted(lambda p: _msg("HANDWRITING: no\nImage page text read by vision."))
    sr = _sr(task_dir, firm_config_path, data_root, client)
    _seed_scan(sr, {"m1": ("mixed.pdf", make_pdf(["typed one", "", "typed three"]))})
    q = json.loads((sr.slug_dir / "scan_queue.json").read_text())
    q[0].pop("scan")
    q[0]["vision_pages"] = [2]
    (sr.slug_dir / "scan_queue.json").write_text(json.dumps(q))
    (sr.slug_dir / "text").mkdir(parents=True, exist_ok=True)
    (sr.slug_dir / "text" / "m1.txt").write_text("[p.1]\nTyped one\n[p.2]\n\n[p.3]\nTyped three\n")
    assert vision.run(sr) == 0
    assert len(client.calls) == 1  # page 2 only
    text = (sr.slug_dir / "text" / "m1.txt").read_text()
    assert "Typed one" in text and "Typed three" in text and "[p.2] (machine transcription)\nImage page text" in text


# ---- fix 13: a name is a name -------------------------------------------------------
def test_capitalised_words_after_patient_are_not_a_name() -> None:
    from tasks.medchron.gates import foreign_identity as FI

    assert FI.findings("Patient: Denies Neck Pain since the visit", {"Example"}, set()) == []
    assert FI.findings("Patient Name: Gamma Other", {"Example"}, set()) == [
        "a patient name without the client's surname"
    ]


# ---- fix 14: the handwriting field is required -------------------------------------
def test_the_vision_reply_carries_a_required_handwriting_field(
    task_dir: Path, firm_config_path: Path, data_root: Path
) -> None:
    from tasks.stages import vision
    from tasks.stages.transcript import split_pages
    from jobs_testkit import make_pdf
    from test_paid_stages import Scripted, _msg, _seed_scan, _sr

    replies = iter(
        ["HANDWRITING: yes\nFlowsheet BP 142/102 pulse 88", "HANDWRITING: no\nTyped letter", "Typed, no field"]
    )
    client = Scripted(lambda p: _msg(next(replies)))
    sr = _sr(task_dir, firm_config_path, data_root, client)
    _seed_scan(sr, {"h1": ("flowsheet.pdf", make_pdf(["", "", ""]))})
    assert vision.run(sr) == 0
    pages = {n: t for n, (_, t) in split_pages((sr.slug_dir / "text" / "h1.txt").read_text()).items()}
    assert sum(t.startswith("[handwritten]\n") for t in pages.values()) == 2  # "yes" and the missing field
    assert not any("HANDWRITING:" in t for t in pages.values())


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
    units = [SimpleNamespace(client_name="Alpha Example", surname="Example", dob="05/15/1983")]
    assert FI.first_names(units) == {"Alpha"}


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
