"""What the 2026-10-13 proof run got wrong and code now settles: unfilled slots and
the system's own words in a served paper, the order a document is read in, and an
internal email named like a filed one. Every name, number and sentence is invented.
"""

from __future__ import annotations


import pytest

from tasks.drafting import wording

SROG, RFA, RFP = "Special Interrogatories", "Requests for Admission", "Requests for Production"


@pytest.fixture(autouse=True)
def _checker(monkeypatch):
    from test_drafting_review import CHECKER

    monkeypatch.setenv("SMD_DRAFTING_GATE_CHECK", str(CHECKER))


#: A tool memo that NAMES the set type and was indexed as a set with no count.


# ---- the slots and the words the attorney never receives --------------------------------------


@pytest.mark.parametrize(
    "text, found",
    [
        ("REQUEST FOR ADMISSION NO. 1\n\n{{NOT IN RECORD: the date}}", True),
        ("Case No. {{FILL: case number | operative pleading}}", True),
        ("On {{FILL: date of service | at service}}, I served it.", False),
        ("{{ATTORNEY: declarant's full name}}", False),
        ("{{ATTORNEY}}", True),
        ("PLAINTIFF <NAME>'S REQUESTS", True),
        ("=== ATTORNEY NOTES ===", True),
    ],
)
def test_an_unfilled_slot_in_a_served_paper_is_found(text, found):
    assert bool(wording.slots("discovery_set", text)) is found


def test_the_systems_words_are_found_in_a_document_but_a_papers_own_words_are_not():
    assert wording.document_vocabulary("The record digest shows it.") == ["record digest"]
    assert wording.document_vocabulary("REQUEST FOR PRODUCTION NO. 1 the audit trail, the pipeline") == []
    assert wording.document_vocabulary('The note reads "record digest".') == []
    assert wording.document_vocabulary("Job ID 01J0") != []
    # "Task" is a served paper's own word. FALSIFIER: add "task id" beside "job id".
    for asked in (
        "Produce all documents identifying the task ID for each repair.",
        "DESCRIBE each task YOU performed for the task force under the task order, and the task's duration.",
    ):
        assert wording.document_vocabulary(asked) == [], asked


# ---- what the replay of the held run showed (2026-10-14) ------------------------------------


def test_the_review_reads_a_document_in_body_order(tmp_path):
    import docx

    from tasks.drafting import format_check

    d = docx.Document()
    d.add_paragraph("ATTORNEY BLOCK")
    t = d.add_table(rows=1, cols=2)
    t.cell(0, 0).text, t.cell(0, 1).text = "GAMMA v. DELTA", "Case No. CV-0001"
    d.add_paragraph("PROOF OF SERVICE")
    text = format_check.doc_text(d)
    assert text.index("Case No.") < text.index("PROOF OF SERVICE")


# ---- the seat re-proof's review (2026-10-15): three defects fixed before accept --------------


def test_a_definition_alias_says_also_spelled():
    assert wording.document_vocabulary("his name appears in the record as Charlie Young")
