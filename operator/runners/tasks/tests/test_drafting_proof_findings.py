"""The 2026-10-13 proof run, as falsifiers: each class of MUST-FIX the
pre-delivery review held three propounded sets on, and the code that now
settles that class before a review is paid for.

1. A sworn section 2030.050 paragraph 4 left as a placeholder because a memo
   ABOUT discovery read as a possible prior set (``render.proof``).
2. A note on a set of admissions counting "1 special interrogatory" because a
   request cited a served interrogatory response (``render.special_count``).
3. A caption note that said nothing (``notes.attorney_notes``, ``wording``).
4. Findings the audit flagged and nobody fixed, forwarded as "open items"
   (``compose.STRICT_CLASSES``, ``finish._draft``).
5. A request whose premise the record does not bear out (the same: a served
   paper's audit finding is repaired or the task fails, never marked in place).
6. A defined term worded differently from the served response, and
7. the attorney block and a shared term worded differently across the sets of
   one request (``sets.align``, ``sets.authored_head``).
8. Notes that hedge on who the handling attorney is (``finish._request_facts``,
   ``wording.hedges``), and the system's own words in the notes.

Every name, number and sentence is invented (Example / Exampletown).
"""

from __future__ import annotations


import pytest

from tasks.drafting import render, sets, wording
from test_drafting_review import one_set

SROG, RFA, RFP = "Special Interrogatories", "Requests for Admission", "Requests for Production"


@pytest.fixture(autouse=True)
def _checker(monkeypatch):
    from test_drafting_review import CHECKER

    monkeypatch.setenv("SMD_DRAFTING_GATE_CHECK", str(CHECKER))


#: A tool memo that NAMES the set type and was indexed as a set with no count.


# ---- 1. paragraph 4 is computed from served sets, never a placeholder ------------------------


# ---- 2. only the set's own labels count --------------------------------------------------------


# ---- 3. a note that says nothing never reaches the attorney -----------------------------------


# ---- 4 and 5. a served paper's audit findings are applied, or the task fails -------------------


# ---- 6 and 7. one front matter across the sets of one request ----------------------------------

HEAD = (
    "Alpha Example (SBN 000001)\nEXAMPLE LAW\nAttorneys for Plaintiff\n\nSUPERIOR COURT OF THE STATE OF CALIFORNIA\n\n"
)


def test_a_later_set_is_aligned_to_the_first_sets_attorney_block_definitions_and_signature():
    first = HEAD + one_set(RFA).replace("Dated: {{ATTORNEY: date}}", "Dated: today\n\nEXAMPLE LAW\nBy: Alpha Example")
    later = (
        "Alpha Example, Esq.\nExample Law LLP\nAttorneys for Plaintiff\n\nSUPERIOR COURT OF THE STATE OF CALIFORNIA\n\n"
        + one_set(SROG)
        .replace('"PREMISES" means the store.', '"PREMISES" means the parking lot.')
        .replace("Dated: {{ATTORNEY: date}}", "Dated: today\n\nExample Law LLP\nBy: A. Example")
    )
    doc, changes = sets.align(
        later.split("=== ATTORNEY")[0], first.split("=== ATTORNEY")[0], "Requests for Admission set"
    )
    assert doc.startswith("Alpha Example (SBN 000001)\nEXAMPLE LAW\n")
    assert '"PREMISES" means the store.' in doc and "parking lot" not in doc
    assert "By: Alpha Example" in doc and "A. Example" not in doc
    assert "SPECIAL INTERROGATORY NO. 1" in doc  # its own requests untouched
    assert len(changes) == 3
    again, none = sets.align(doc, first.split("=== ATTORNEY")[0], "x")
    assert again == doc and none == []


def test_the_attorney_block_is_printed_as_the_firm_authors_it():
    doc = "Alpha Example, Esq.\nAttorneys for Plaintiff\n\nSUPERIOR COURT OF THE STATE OF CALIFORNIA\n\nBody.\n"
    out, notes = sets.authored_head(doc, ["Alpha Example (SBN 000001)", "EXAMPLE LAW", "Email: alpha@firm.example"])
    assert out.startswith("Alpha Example (SBN 000001)\nEXAMPLE LAW\nEmail: alpha@firm.example\nAttorneys for Plaintiff")
    assert (
        notes
        and sets.authored_head(out, ["Alpha Example (SBN 000001)", "EXAMPLE LAW", "Email: alpha@firm.example"])[1] == []
    )


def test_a_model_written_declaration_never_travels_with_the_signature_block():
    canon = (
        one_set(SROG)
        .split("=== ATTORNEY")[0]
        .replace(
            "Dated: {{ATTORNEY: date}}",
            "Dated: today\n\nBy: Alpha Example\n\nDECLARATION FOR ADDITIONAL DISCOVERY\n\nI declare.",
        )
    )
    later = one_set(RFA).split("=== ATTORNEY")[0].replace("Dated: {{ATTORNEY: date}}", "Dated: today\n\nBy: A. Example")
    doc, _ = sets.align(later, canon, "Special Interrogatories set")
    assert "By: Alpha Example" in doc and "DECLARATION" not in doc and "I declare." not in doc
    assert "DECLARATION" not in sets.front_matter(canon)


def test_a_title_above_the_court_line_is_never_taken_for_an_attorney_block():
    doc = "# PLAINTIFF'S REQUESTS FOR ADMISSION\nAttorneys for Plaintiff\n\nSUPERIOR COURT OF THE STATE OF CALIFORNIA\n"
    start, at, lines = sets.head_lines(doc)
    assert lines == ["Attorneys for Plaintiff"] and doc[:start].startswith("# PLAINTIFF'S REQUESTS")
    out, _ = sets.authored_head(doc, ["Alpha Example (SBN 000001)"])
    assert out.startswith("# PLAINTIFF'S REQUESTS FOR ADMISSION\nAlpha Example (SBN 000001)\nAttorneys for Plaintiff")


def test_a_definition_worded_for_one_kind_of_set_is_not_copied_into_another():
    canon = one_set(SROG).replace(
        '"PREMISES" means the store.', '"PREMISES" means the store, in answering these interrogatories.'
    )
    later = one_set(RFA).replace('"PREMISES" means the store.', '"PREMISES" means the lot.')
    doc, changes = sets.align(later, canon, "x")
    assert '"PREMISES" means the lot.' in doc and not changes


def test_the_compound_marker_names_the_variants_own_rule():
    rfp = one_set(RFP).replace(
        "All DOCUMENTS showing the PREMISES.",
        "All DOCUMENTS showing the PREMISES. {{ATTORNEY: compound under section 2030.060(f)?}}",
    )
    out, notes = sets.compound_markers(rfp)
    assert "2030.060(f)" not in out and "2031.030(c)(1)" in out and notes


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


def test_the_systems_words_and_hedges_are_found_in_notes_but_the_codes_name_is_not():
    assert wording.vocabulary("Open items from the audit") and wording.vocabulary("counted by code")
    assert (
        wording.vocabulary("All DOCUMENTS showing the audit trail of the chart; return to this job; by Code, § 250")
        == []
    )
    assert wording.document_vocabulary("REQUEST FOR PRODUCTION NO. 1 the audit trail, the pipeline") == []
    assert wording.hedges('The ER note reads "possibly a sprain."') == []
    assert wording.empty_lines("- Prior sets:\n  - Set One, served 03/01/2026") == []
    assert (
        wording.vocabulary("under Code of Civil Procedure section 2030.050, as required by Code of Civil Procedure")
        == []
    )
    assert wording.vocabulary("He was injured on the job at the gate.") == []
    # Today's words. FALSIFIER: leave them out of ``both_names.PHRASES``.
    for line in ("Task ID 01J0", "task_id 01J0"):
        assert wording.document_vocabulary(line) and wording.vocabulary(line), line
    assert wording.vocabulary("cut by a task rule") and wording.vocabulary("made under the task")
    ordinary = "DESCRIBE each task YOU performed for the task force under the task order, and the task's duration."
    assert wording.document_vocabulary(ordinary) == wording.vocabulary(ordinary) == []
    assert wording.hedges("It is unclear whether Alpha Example is the handling attorney.")
    assert wording.hedges("Alpha Example is the responsible attorney (matter record).") == []


# ---- what the replay of the held run showed (2026-10-14) ------------------------------------


def test_the_dated_line_carries_the_drafts_date_in_every_set():
    for raw in ("Dated: {{NOT IN RECORD: date of signing}}", "Dated:", "Dated: `{{FILL: date | today}}`"):
        out, notes = sets.dated(f"Body.\n\n{raw}\n\nEXAMPLE LAW\n", "October 14, 2026")
        assert "Dated: October 14, 2026\n" in out and "{{" not in out and notes
    same = "Dated: October 14, 2026\n"
    assert sets.dated(same, "October 14, 2026") == (same, [])


def test_fictitious_defendants_are_not_a_spelling_difference():
    from tasks.drafting import caption

    fields = {"defendants": [{"value": "DELTA EXAMPLE, LLC and DOES 1-25", "verified": True, "quote": "q"}]}
    record = {"parties": [{"side": "other", "name": "DELTA EXAMPLE, LLC"}]}
    diffs, compared = caption.compare(fields, record, "Complaint.pdf")
    assert diffs == [] and "defendant" in compared
    fields["defendants"][0]["value"] = "DELTA EXAMPEL, LLC and DOES 1-25"
    assert [d["field"] for d in caption.compare(fields, record, "Complaint.pdf")[0]] == ["defendant"]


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


def test_a_walled_email_named_like_a_filed_document_stays_out_and_the_document_stays_in(tmp_path, monkeypatch):
    """The 2026-10-13 review: an internal email titled like the signed lien
    filed in the liens folder. The email (body and attachment) never reaches
    the corpus; the filed lien is an ordinary record and does."""
    from pathlib import Path

    from tasks.demand import pull
    from tasks.demand.firm import DemandFirm

    firm = DemandFirm(
        root=tmp_path,
        data={"privilege": {"firm_domains": ["firm.example"], "consumer_domains": ["mail.example"]}},
    )
    data = tmp_path / "data"
    (data / "raw").mkdir(parents=True)
    rows = []
    for rid, ext, folder in (("e1", ".msg", "/EMAILS"), ("f1", ".pdf", "/LIENS")):
        p = data / "raw" / f"{rid}{ext}"
        p.write_bytes(b"x")
        rows.append(
            {
                "id": rid,
                "name": "LIEN - SIGNED",
                "ext": ext,
                "folder": folder,
                "ok": True,
                "path": str(p),
                "sha256": rid,
            }
        )
    msg = {
        "subject": "LIEN - SIGNED",
        "sender": "staff@firm.example",
        "recipients": ["atty@firm.example"],
        "date": "",
        "body": "Internal strategy words about the lien.",
        "attachments": [("LIEN - SIGNED.pdf", b"%PDF-internal-copy" * 9000)],
    }
    monkeypatch.setattr(pull, "_open_msg", lambda path: msg)
    out = pull.split_emails(rows, data, firm, set())
    assert [w["id"] for w in out["walled"]] == ["e1"] and out["kept"] == []
    assert "Internal strategy words" in Path(out["walled"][0]["text_path"]).read_text()
    assert not any(r.get("from_email") for r in out["kept"])  # the email's attachment never became a document


# ---- the re-proof (2026-10-14): requests the file does not bear out are removed, not looped on ----


# ---- requests for admission: a finding only when the record contradicts the matter (2026-10-14) ----


# ---- a later round re-audits only what changed (2026-10-14, the second re-proof) ----


# ---- run 6's review (2026-10-14): five MUST-FIX, each settled in code ---------------------


def test_the_set_number_the_request_states_is_written_where_a_marker_stood():
    doc = (
        "| | **PLAINTIFF'S REQUESTS FOR ADMISSION, SET `{{ATTORNEY: confirm the set number}}`** |\n\n"
        "| PROPOUNDING PARTY: | GAMMA |\n| SET NO.: | {{ATTORNEY: confirm the set number}} |\n"
    )
    out, notes = sets.set_number(doc, "Please draft plaintiff's first set of RFAs, RFPs and SROGs.")
    assert "{{" not in out and "SET ONE**" in out and "| SET NO.: | ONE |" in out and len(notes) == 2
    assert sets.set_number(doc, "RFAs set one and SROGs set two") == (doc, [])  # two numbers: never guessed
    assert sets.stated_set_number("draft the RFAs") is None


def test_a_system_heading_never_reaches_a_served_paper():
    out, notes = sets.strip_system_lines("PREAMBLE\nAlpha Example (SBN 1)\n\n## SECTION TO REPAIR: PREAMBLE\nBody.\n")
    assert "PREAMBLE" not in out and "Alpha Example" in out and notes


def test_a_hedge_on_an_unserved_set_is_caught_and_the_caps_note_says_what_code_did():
    assert wording.hedges("If the earlier set was served, this paper is Set Two.")
    out, lines = sets.enforce_caps(
        '# DEFINITIONS\n\n1. "DOCUMENT" means a writing.\n\n# X\n\nAll documents.\n\nDated: x\n'
    )
    assert lines == ['1 lower-case use(s) of the defined term "DOCUMENT" were capitalized to match its definition']


# ---- run 7's review (2026-10-14): the SHOULD-FIX and NOTE items, settled in code ------------


def test_the_signature_block_reads_attorney_for_as_the_attorney_block_does():
    doc = (
        "Alpha Example (SBN 1)\nAttorney for GAMMA EXAMPLE\n\nSUPERIOR COURT OF THE STATE OF CALIFORNIA\n\n"
        '# DEFINITIONS\n\n1. "X" means x.\n\nDated: today\n\nEXAMPLE LAW\nBy: Alpha Example\nAttorneys for Plaintiff\n'
    )
    out, notes = sets.attorneys_for(doc)
    assert out.endswith("By: Alpha Example\nAttorney for GAMMA EXAMPLE\n") and notes
    assert sets.attorneys_for(out) == (out, [])


ANSWER = (
    "SACRAMENTO, CALIFORNIA 95814\nDelta Counsel, Bar No. 000002\nDEFENSE FIRM PC\n1 Court Street\n"
    "Exampletown, California 90000\n(555) 555-0102\ndelta@defense.example\nAttorneys for Defendant, DELTA EXAMPLE\n"
    "SUPERIOR COURT\nANSWER TO COMPLAINT\n"
)


def test_the_proof_of_service_carries_what_the_record_knows_and_only_that():
    pos = (
        "described as `{{FILL: the exact title of the document served | at service}}`\n"
        "| `{{FILL: party, as captioned | at service}}` | `{{FILL: counsel of record, firm, address | at service}}` "
        "| `{{FILL: email, if served electronically | at service}}` |\n"
        "My business address is `{{FILL: firm business address | at service}}`. On `{{FILL: date of service | at service}}`"
    )
    doc = one_set(SROG).split("=== ATTORNEY")[0]
    out, notes = render.fill_pos(pos, doc, {"Answer.pdf": ANSWER}, ["1 Example Way", "Exampletown, California 90000"])
    assert "PLAINTIFF GAMMA EXAMPLE'S SPECIAL INTERROGATORIES TO DEFENDANT DELTA EXAMPLE, SET ONE" in out
    assert "| DELTA EXAMPLE |" in out
    assert "Delta Counsel, Bar No. 000002; DEFENSE FIRM PC; 1 Court Street; Exampletown, California 90000" in out
    assert "delta@defense.example" in out and "1 Example Way, Exampletown" in out
    assert "{{FILL: date of service | at service}}" in out and len(notes) == 1  # the server's own facts stay slots
    other = ANSWER.replace("Delta Counsel", "Other Counsel")
    ambiguous, _ = render.fill_pos(pos, doc, {"A.pdf": ANSWER, "B.pdf": other}, [])
    assert "{{FILL: counsel of record" in ambiguous  # two different blocks: never a guess


def test_the_code_written_notes_read_as_the_attorneys_language():
    """Run 9 (2026-10-14): "the firm's authored block", "kept out unread",
    "scans read by machine", and five telegraphic proof-of-service lines."""
    pos = (
        "described as `{{FILL: the exact title of the document served | at service}}`\n"
        "| `{{FILL: party, as captioned | at service}}` | `{{FILL: counsel of record, firm, address | at service}}` |"
    )
    _out, notes = render.fill_pos(pos, one_set(SROG).split("=== ATTORNEY")[0], {"Answer.pdf": ANSWER}, [])
    assert notes == [
        "Proof of service: attached, filled in with this set's title, the party served (DELTA EXAMPLE) and defense "
        "counsel as the defense's own papers list them; the server completes the date, the method and the server's "
        "own details"
    ]
    for line in notes:
        assert wording.vocabulary(line) == [] and "authored" not in line


# ---- grounded notes (2026-10-14, the lead's C): rows the code checks word for word ----------


def test_the_caption_carries_the_courts_particulars_only_when_the_record_agrees():
    digest = "Judge: Commissioner A. Example\nDept.: 1\nTrial Date: N/A\n| x | Judge: Commissioner A. Example | Trial Date: 01/22/2029 |\n"
    assert sets.court_particulars(digest) == ["Judge: Commissioner A. Example", "Dept.: 1", "Trial Date: 01/22/2029"]
    assert sets.court_particulars("Dept.: 1\nDept.: 2\n") == []  # the record disagrees: nothing printed
    doc = "| GAMMA v. DELTA | Case No. CV-0001 |\n"
    out, notes = sets.particulars(doc, ["Dept.: 1"])
    assert "| Case No. CV-0001; Dept.: 1 |" in out and notes and sets.particulars(out, ["Dept.: 1"]) == (out, [])


# ---- the seat re-proof's review (2026-10-15): three defects fixed before accept --------------


def test_a_defined_term_inside_a_different_phrase_is_not_capitalized():
    doc = (
        '# DEFINITIONS\n\n1. "INCIDENT" means the fall.\n\n# REQUESTS FOR PRODUCTION\n\n'
        "REQUEST FOR PRODUCTION NO. 1\n\nEach incident report, if any, concerning the incident.\n\nDated: x\n"
    )
    out, lines = sets.enforce_caps(doc)
    assert "Each incident report, if any, concerning the INCIDENT." in out and "INCIDENT report" not in out
    assert lines == ['1 lower-case use(s) of the defined term "INCIDENT" were capitalized to match its definition']
    assert sets.lowercase_uses(out) == []


def test_a_defined_term_after_a_modifier_or_an_indefinite_is_left_as_written():
    # 2026-11-05: the caps pass wrote "pavement CONDITION rating", "a dangerous
    # CONDITION of public property" and "an INCIDENT" (another incident, not his).
    doc = (
        '# DEFINITIONS\n\n1. "CONDITION" means the dip in the bike lane.\n\n2. "INCIDENT" means the fall.\n\n'
        "# SPECIAL INTERROGATORIES\n\nSPECIAL INTERROGATORY NO. 1\n\n"
        "State the pavement condition rating, whether the condition was a dangerous condition of public "
        "property, and whether an incident like the incident occurred before.\n\nDated: x\n"
    )
    out, lines = sets.enforce_caps(doc)
    assert "pavement condition rating" in out and "a dangerous condition of public property" in out
    assert "whether the CONDITION was" in out and "an incident like the INCIDENT" in out
    assert len(lines) == 2 and sets.lowercase_uses(out) == []


def test_a_defined_term_inside_a_record_title_keeps_the_title_as_printed():
    # 2026-11-05: "Galt Police Department CAD Incident Report" became "CAD INCIDENT Report".
    doc = (
        '# DEFINITIONS\n\n1. "INCIDENT" means the fall.\n\n# REQUESTS FOR PRODUCTION\n\n'
        "REQUEST FOR PRODUCTION NO. 1\n\nThe Galt Police Department CAD Incident Report concerning the incident.\n\n"
        "Dated: x\n"
    )
    out, lines = sets.enforce_caps(doc)
    assert "CAD Incident Report concerning the INCIDENT." in out
    assert len(lines) == 1 and sets.lowercase_uses(out) == []


def test_a_definition_alias_says_also_spelled():
    out, notes = sets.alias_wording(
        '9. "YOUNG" means Charley Young, whose name also appears in the record as Charlie Young.'
    )
    assert "appears in the record" not in out and "also spelled Charlie Young" in out and notes
    assert wording.document_vocabulary("his name appears in the record as Charlie Young")
