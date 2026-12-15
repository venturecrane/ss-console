"""A delivered job's reply is rendered by the broker from the job's record and
is the only body the bound send accepts (mechanism 4, ADR 0104, 2026-11-04).

Until this, every delivered reply was the model's own composition from counts
under exact-label rules in skill prose, and nothing checked the words: a label
the model shortened read as a different measure, and a count it restated was a
count it could restate wrong. Now:

* every lane renders its delivered row (and, for the demand and the drafted
  document, its held row) from the row's own columns, and the chronology's
  allowance from the broker's own read at bind time;
* a value the row does not carry omits its sentence: nothing is rendered with a
  gap, nothing is guessed;
* the send refuses any other words BEFORE the claim, so the retry with the
  quoted text still has its one reply (the 2026-10-24 falsifier's shape);
* each lane's status read carries the same text as ``reply_text``.

All of this is a seat in ``enforce``. A seat in ``observe`` is
``test_fixed_wording_switch``.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_reply_binding import (
    ADMIN,
    IMID,
    LIT_YAML,
    MATTER,
    NEG_YAML,
    YAML,
    FakeMailbox,
    _ack_in_thread,
    _call,
    _job,
    _litigation_job,
    _negotiation_notice,
    _note,
    _note_box,
    _rows,
)
from test_reply_binding import _broker as _plain_broker
from workspace_broker import delivered_matter, delivered_wording, fixed_wording
from workspace_broker.reply_binding import BindingRefused

ENFORCE = "logic_in_code:\n  fixed_wording: enforce\n"


def _broker(tmp_path: Path, box: FakeMailbox, yaml_text: str = YAML):
    """Every test here is a seat switched to ``enforce``; ``test_fixed_wording_switch``
    is what a seat does with the switch off."""
    return _plain_broker(tmp_path, box, yaml_text + ENFORCE)


OTHER_WORDS = "Here is your update: everything is filed and ready for you."


def _files(*pairs: tuple[str, str]) -> str:
    return json.dumps({"files": [{"role": r, "name": n, "size": 10} for r, n in pairs]})


# -- each lane renders its delivered row ------------------------------------------


def test_the_status_list_names_its_folder_files_and_counts_exactly() -> None:
    row = {
        "state": "delivered",
        "report": "status",
        "folder_name": "Litigation Status",
        "matters_total": 64,
        "matters_reread": 7,
        "flags_new": 3,
        "delivery_json": _files(
            ("workbook", "Litigation status 11-04-26.xlsx"),
            ("per_case_workbook", "Litigation status by case 11-04-26.xlsx"),
            ("printout_pdf", "Court dates 11-04-26.pdf"),
        ),
    }
    assert fixed_wording.render("litigation_job", row) == [
        'The litigation status list is filed in the firm\'s Operator Library, folder "Litigation Status", as '
        '"Litigation status 11-04-26.xlsx". The same list, one sheet per case for printing, is filed beside it as '
        '"Litigation status by case 11-04-26.xlsx". A printable PDF of every case\'s court dates, with the source '
        'of each date, is filed beside it as "Court dates 11-04-26.pdf".\n\n'
        "Matters covered: 64. Re-read because their files changed since the last list: 7. New flags for review: 3."
        "\n\nNothing has been sent to anyone outside the firm."
    ]


def test_a_value_the_row_lacks_omits_its_sentence_never_a_gap() -> None:
    """A row from before ``folder_name`` was recorded, with no re-reads and no
    flags: the folder is not named, the empty counts are left out, and no
    ``{field}`` or ``<slot>`` survives."""
    row = {
        "state": "delivered",
        "matters_total": 12,
        "matters_reread": 0,
        "flags_new": None,
        "delivery_json": _files(("workbook", "List.xlsx")),
    }
    (text,) = fixed_wording.render("litigation_job", row)
    assert text == (
        'The litigation status list is filed in the firm\'s Operator Library as "List.xlsx".\n\n'
        "Matters covered: 12.\n\nNothing has been sent to anyone outside the firm."
    )
    assert "{" not in text and "<" not in text and "folder" not in text and "none" not in text.lower()


def test_the_deadlines_report_carries_each_count_under_its_exact_label_and_both_closers() -> None:
    row = {
        "state": "delivered",
        "report": "deadlines",
        "folder_name": "Deadlines",
        "counts_json": json.dumps({"matters_read": 601, "litigation": 176, "dates_ahead": 9, "tasks_overdue": 0}),
        "delivery_json": _files(("workbook", "Deadlines 11-04-26.xlsx"), ("statute", "Statute 11-04-26.xlsx")),
    }
    (text,) = fixed_wording.render("litigation_job", row)
    assert text == (
        'Filed in the firm\'s Operator Library, folder "Deadlines": "Deadlines 11-04-26.xlsx" and '
        '"Statute 11-04-26.xlsx".\n\nOpen and Pending matters read: 601.\nIn litigation: 176.\n\n'
        "A case can hold filed papers that were never entered as filed, so the statute report shows each case's "
        "count of court-named documents to check before treating it as unfiled. Nothing has been sent to anyone "
        "outside the firm."
    )
    # dates_ahead has no label in the skill, so it is never stated.
    assert "9" not in text


def test_a_staff_reassignment_names_the_requests_people_and_its_scope() -> None:
    row = {
        "state": "delivered",
        "report": "reassign",
        "reassign_json": json.dumps(
            {
                "from_names": ["Pat Doe", "Sam"],
                "to_name": "Dana Roe",
                "attorney_names": ["Lee Example"],
                "litigation_only": True,
                "statuses": ["Open", "Pending"],
            }
        ),
        "counts_json": json.dumps({"cases_moved": 41, "tasks_moved": 109, "cases_outside_scope": 12}),
    }
    assert fixed_wording.render("litigation_job", row) == [
        "Cases moved from Pat Doe and Sam to Dana Roe: 41. Scope: Open and Pending litigation cases, responsible "
        "attorney Lee Example. Open tasks moved with them: 109. Cases left as they were because they are outside "
        "this request: 12."
    ]
    nothing = {**row, "counts_json": json.dumps({"cases_moved": 0, "cases_skipped": 2})}
    assert fixed_wording.render("litigation_job", nothing)[0].startswith("No case was changed. Scope:")


def test_a_staff_reassignment_counts_the_calendar_events_it_moved_and_left() -> None:
    row = {
        "state": "delivered",
        "report": "reassign",
        "reassign_json": json.dumps({"from_names": ["Pat Doe"], "to_name": "Dana Roe", "attorney_names": [],
                                     "litigation_only": False, "statuses": ["Open"], "all_events": False}),
        "counts_json": json.dumps({"cases_moved": 3, "tasks_moved": 5, "events_moved": 27,
                                   "events_outside_scope": 4, "events_naming_from": 31}),
    }  # fmt: skip
    (text,) = fixed_wording.render("litigation_job", row)
    assert "Open tasks moved with them: 5. Upcoming calendar events moved: 27." in text
    assert "Upcoming calendar events left as they were because they are not on the cases in this request: 4." in text
    assert "31" not in text
    quiet = {**row, "counts_json": json.dumps({"cases_moved": 3, "tasks_moved": 5})}
    assert "calendar" not in fixed_wording.render("litigation_job", quiet)[0]


def test_the_discovery_breakdown_names_its_two_files_and_the_declined_count() -> None:
    row = {
        "state": "delivered",
        "report": "discovery12",
        "folder_name": "Litigation Status",
        "counts_json": json.dumps({"d12_declined": 2, "d12_read": 30}),
        "delivery_json": _files(("discovery_workbook", "Discovery.xlsx"), ("printout_pdf", "Discovery.pdf")),
    }
    (text,) = fixed_wording.render("litigation_job", row)
    assert 'breakdown is filed in the firm\'s Operator Library, folder "Litigation Status", as "Discovery.xlsx"' in text
    assert 'Its print-out is filed beside it as "Discovery.pdf".' in text
    assert "because the reading service declined them: 2." in text and "30" not in text


ALLOWANCE = {"authored": True, "unit": "pages", "remaining": 4210, "month": "the cycle ending Dec 14"}


def test_a_chronology_states_its_counts_and_the_allowance_the_broker_read() -> None:
    row = {"state": "delivered", "matter_number": "900201", "documents": 48, "pages": 790, "delivery_json": "{}"}
    reads = {"allowance": ALLOWANCE, "job_pages_credited": 40}
    assert fixed_wording.render("medchron_job", row, reads) == [
        "The medical chronology for matter 900201 is filed on the matter, in its own folder. Documents read: 48. "
        "Pages: 790.\n\nThis delivery used 750 pages; 4210 pages remain for the cycle ending Dec 14."
    ]
    # No allowance read (unauthored, unreadable): its sentence is left out.
    assert "remain" not in fixed_wording.render("medchron_job", row)[0]
    unauthored = {"allowance": {"authored": False}, "job_pages_credited": 0}
    assert "remain" not in fixed_wording.render("medchron_job", row, unauthored)[0]


def test_a_joint_chronology_and_an_update_lead_with_what_is_true() -> None:
    base = {"state": "delivered", "matter_number": "900201", "documents": 3, "pages": 9}
    joint = {**base, "delivery_json": json.dumps({"folders": ["f1", "f2"]})}
    update = {**base, "delivery_json": json.dumps({"replaced": {"old": "x"}})}
    assert "one per client, each in its own folder: 2 in all." in fixed_wording.render("medchron_job", joint)[0]
    assert "earlier version of the document was replaced" in fixed_wording.render("medchron_job", update)[0]


def test_an_already_current_update_lists_each_kind_in_the_skills_words() -> None:
    summary = {
        "requested": 5,
        "files": 6,
        "by_reason": {"billing_only": {"files": 4, "pages": 9}, "duplicate": {"files": 2, "pages": 3}, "new": {}},
        "review_file": "Records review.docx",
    }
    row = {"state": "delivered", "matter_number": "900201", "delivery_json": json.dumps({"already_current": summary})}
    (text,) = fixed_wording.render("medchron_job", row, {"allowance": ALLOWANCE, "job_pages_credited": 0})
    assert text.startswith(
        "The chronology for matter 900201 already includes these records. Of the 5 files named (and the 1 found "
        "inside them), none adds a visit:\n\nBilling pages only: 4.\nExact copies of files already read: 2.\n\n"
        "The records review filed beside"
    )


def test_a_file_read_with_nothing_new_is_never_said_to_be_read_in_full() -> None:
    """2026-11-17: a 681-page file with 608 pages already delivered (not read
    again) and 73 read was told to the firm as "read in full". The kind's
    words now say it was read and adds nothing, without claiming every page."""
    summary = {"requested": 1, "files": 1, "by_reason": {"read_no_new_visit": {"files": 1, "pages": 681}}}
    row = {"state": "delivered", "matter_number": "900201", "delivery_json": json.dumps({"already_current": summary})}
    (text,) = fixed_wording.render("medchron_job", row, {"allowance": ALLOWANCE, "job_pages_credited": 0})
    assert text.endswith("none adds a visit:\n\nRead; no visit or finding the chronology does not already list: 1.")
    assert "in full" not in text


def test_a_demand_names_where_it_is_and_asks_the_one_question_only_with_a_list() -> None:
    files = _files(("demand", "Demand.Doe.docx"), ("gap_audit", "Gap Audit.docx"))
    row = {"state": "delivered", "matter_number": "900201", "matter_id": MATTER, "file_to_matter_id": MATTER}
    (text,) = fixed_wording.render("demand_job", {**row, "delivery_json": files})
    assert "filed in its dated folder in the client matter" in text and '"Demand.Doe.docx"' in text
    assert text.endswith("Reply yes and I'll prepare the orders for your OK.")
    library = {**row, "file_to_matter_id": "library-id", "delivery_json": _files(("demand", "Demand.Doe.docx"))}
    (text,) = fixed_wording.render("demand_job", library)
    assert "the firm's library matter, not the client matter" in text and "order" not in text
    covered = {**row, "delivery_json": json.dumps({"files": [], "coverage_report": True})}
    assert fixed_wording.render("demand_job", covered) == [
        "No demand was drafted for matter 900201: the file cannot carry a demand yet. Nothing has been sent to "
        "anyone outside the firm."
    ]


def test_a_held_demand_or_document_never_relays_the_reason() -> None:
    held = {"state": "held", "matter_number": "900201", "reason": "the job files to matter X; refused"}
    assert fixed_wording.render("demand_job", held) == [
        "The demand for matter 900201 is not drafted yet. Nothing is needed from you."
    ]
    needs = {**held, "reason": "request_incomplete: the request is missing what the draft needs: the deponent's name"}
    assert fixed_wording.render("drafting_job", needs) == [
        "The document for matter 900201 is not drafted yet. The request is missing what the draft needs: the "
        "deponent's name."
    ]
    # The held words still render; since 2026-11-06 the bind refuses a held
    # drafting job before they could be sent (stop_note, Captain).
    ours = {**held, "reason": "destination_mismatch: the matter id does not carry matter number 900201"}
    assert fixed_wording.render("drafting_job", ours)[0].endswith("not drafted yet. Nothing is needed from you.")


def test_a_drafted_document_lists_its_markers_and_caption_findings_as_recorded() -> None:
    delivery = {
        "files": [{"role": "draft", "name": "Brief.docx"}, {"role": "attorney_notes", "name": "Notes.docx"}],
        "markers": [
            {"kind": "ATTORNEY", "text": "settlement authority"},
            {"kind": "ATTORNEY", "text": "settlement authority"},
            {"kind": "CLIENT", "text": "date of the first visit"},
        ],
        "caption_discrepancies": [{"field": "case_number", "document_value": "23CV1", "record_value": "23CV10"}],
    }
    row = {
        "state": "delivered",
        "matter_number": "900201",
        "matter_id": MATTER,
        "file_to_matter_id": MATTER,
        "delivery_json": json.dumps(delivery),
    }
    (text,) = fixed_wording.render("drafting_job", row)
    assert 'ready for attorney review: "Brief.docx". The attorney notes are filed beside it as "Notes.docx".' in text
    assert 'For the attorney, marked in the draft: "settlement authority".\n' in text
    assert "Not in the file" not in text
    assert "verification" not in text
    responses = {**row, "document_class": "discovery_response"}
    assert "The verification is left for the client to sign." in fixed_wording.render("drafting_job", responses)[0]
    assert 'Case number: the court paper says "23CV1"; the practice-management record says "23CV10".' in text


def test_several_drafted_files_are_named_in_the_plural() -> None:
    """A discovery set's responses are several files; the attorney read "The
    document ... is filed" over a list of six (A&P, November)."""
    files = [{"role": "draft", "name": n} for n in ("A.docx", "B.docx")]
    files.append({"role": "attorney_notes", "name": "Notes.docx"})
    row = {
        "state": "delivered",
        "matter_number": "900201",
        "matter_id": MATTER,
        "file_to_matter_id": MATTER,
        "delivery_json": json.dumps({"files": files}),
    }
    (text,) = fixed_wording.render("drafting_job", row)
    assert text.startswith("The documents for matter 900201 are filed in the client matter")
    assert 'review: "A.docx" and "B.docx". The attorney notes are filed beside them as "Notes.docx".' in text


def test_a_planned_set_says_who_it_covers_in_the_planners_words_and_nothing_else() -> None:
    """A planned discovery set's record carries the request planner's fixed lines (checked on the seat by
    jobs/drafting/deliver_by_smd.py); the reply says them after the filed sets. A line that does not begin as
    one of them is never said."""
    covered = ["This covers: 1. ALPHA EXAMPLE CORP; 2. GAMMA EXAMPLE DISTRICT.",
               "Not covered: BETA EXAMPLE LLC, because the court file shows a dismissal for them."]  # fmt: skip
    files = [
        {"role": "draft", "name": n} for n in ("Set 1 - ALPHA EXAMPLE CORP.docx", "Set 2 - GAMMA EXAMPLE DISTRICT.docx")
    ]
    row = {
        "state": "delivered",
        "matter_number": "900202",
        "matter_id": MATTER,
        "file_to_matter_id": MATTER,
        "delivery_json": json.dumps({"files": files, "coverage": [*covered, "Call us about the rest."]}),
    }
    (text,) = fixed_wording.render("drafting_job", row)
    assert "\n\n" + "\n".join(covered) + "\n\n" in text
    assert "Call us" not in text and text.index("Set 2 - GAMMA") < text.index("This covers")


def test_a_response_job_lists_every_served_set_as_filed_or_being_prepared_by_us() -> None:
    srog, rfp = "Responses to Special Interrogatories, Set One", "Responses to Requests for Production, Set One"
    delivery = {
        "files": [{"role": "draft", "name": "A.docx"}, {"role": "draft", "name": "B.docx"}],
        "served_sets": [
            {"set": srog, "drafted_by": "operator", "status": "filed", "document": "A.docx"},
            {
                "set": "Responses to Form Interrogatories, Set One",
                "drafted_by": "smd",
                "status": "being prepared by us",
            },
            {"set": rfp, "drafted_by": "operator", "status": "filed", "document": "B.docx"},
        ],
    }
    row = {
        "state": "delivered",
        "matter_number": "900201",
        "matter_id": MATTER,
        "file_to_matter_id": MATTER,
        "document_class": "discovery_response",
        "delivery_json": json.dumps(delivery),
    }
    (text,) = fixed_wording.render("drafting_job", row)
    assert (
        "The responses to each set of discovery served on this matter:\n"
        f'{srog}: filed as "A.docx".\n'
        "Responses to Form Interrogatories, Set One: being prepared by us.\n"
        f'{rfp}: filed as "B.docx".'
    ) in text
    assert "—" not in text and "smd" not in text and "drafted_by" not in text
    plain = {**row, "delivery_json": json.dumps({"files": delivery["files"]})}
    assert "served on this matter" not in fixed_wording.render("drafting_job", plain)[0]


def test_a_held_paper_that_may_not_be_ours_to_answer_is_named_for_review_never_promised() -> None:
    reason = "The paper does not show our client as the party who must respond, so SMD checks it before any response."
    delivery = {
        "files": [{"role": "draft", "name": "A.docx"}],
        "served_sets": [
            {"set": "Responses to Special Interrogatories, Set One", "status": "filed", "document": "A.docx"},
            {
                "set": 'Responses to the paper "x.pdf"',
                "drafted_by": "smd",
                "status": "being prepared by us",
                "review": '"Our Responses.pdf"',
                "reason": reason,
            },
        ],
    }
    row = {
        "state": "delivered",
        "matter_number": "900201",
        "matter_id": MATTER,
        "file_to_matter_id": MATTER,
        "document_class": "discovery_response",
        "delivery_json": json.dumps(delivery),
    }
    (text,) = fixed_wording.render("drafting_job", row)
    assert f'We are reviewing "Our Responses.pdf" before any response: {reason}\n' in text
    assert "being prepared" not in text


def test_a_held_set_the_firm_is_not_told_of_says_nothing_in_the_reply() -> None:
    """The runner marks a held set ``firm: false`` while ``served_holds.TELL_FIRM``
    is off: the other sets deliver with their lines only (2026-12-02)."""
    delivery = {
        "files": [{"role": "draft", "name": "A.docx"}],
        "served_sets": [
            {"set": "Responses to Special Interrogatories, Set One", "status": "filed", "document": "A.docx"},
            {
                "set": "Responses to Form Interrogatories, Set One",
                "drafted_by": "smd",
                "status": "being prepared by us",
                "firm": False,
            },  # fmt: skip
            {
                "set": 'Responses to the paper "x.pdf"',
                "drafted_by": "smd",
                "status": "being prepared by us",
                "review": '"x.pdf"',
                "reason": "The Operator could not tell what this paper is, so SMD is reviewing it.",
                "firm": False,
            },  # fmt: skip
        ],
    }
    row = {
        "state": "delivered",
        "matter_number": "900201",
        "matter_id": MATTER,
        "file_to_matter_id": MATTER,
        "document_class": "discovery_response",
        "delivery_json": json.dumps(delivery),
    }
    (text,) = fixed_wording.render("drafting_job", row)
    assert 'Responses to Special Interrogatories, Set One: filed as "A.docx".' in text
    assert "Form Interrogatories" not in text and "x.pdf" not in text and "SMD" not in text
    only_held = {**delivery, "served_sets": delivery["served_sets"][1:]}
    (text2,) = fixed_wording.render("drafting_job", {**row, "delivery_json": json.dumps(only_held)})
    assert "served on this matter" not in text2  # no heading over nothing


def test_a_notice_and_a_note_are_their_recorded_words_and_the_sign_off() -> None:
    notice = {"state": "delivered", "notice": True, "text": "New offer on matter 200123: $25,000."}
    assert fixed_wording.render("negotiation_job", notice) == ["New offer on matter 200123: $25,000.\n\nThanks,"]
    assert fixed_wording.render("negotiation_job", {**notice, "notice": False}) == []
    assert fixed_wording.render("note_job", {"state": "delivered", "text": "Hi,\n\nFiled.\n"}) == [
        "Hi,\n\nFiled.\n\nThanks,"
    ]


def test_a_failed_or_unfinished_row_renders_nothing() -> None:
    for kind in fixed_wording.KIND_LANE:
        for state in ("failed", "running", "queued"):
            if kind not in ("note_job",):
                assert fixed_wording.render(kind, {"state": state, "text": "x"}) == [], (kind, state)


# -- the send refuses other words; the retry with the exact text goes -------------


def _deliver_demand(tmp_path: Path) -> str:
    from workspace_broker.demand_ledger import DemandLedger

    job = _job(tmp_path, ["running"])
    files = [
        {"role": "demand", "name": "Demand.Doe.docx", "size": 10},
        {"role": "gap_audit", "name": "Gap Audit.docx", "size": 10},
    ]
    DemandLedger(str(tmp_path / "audit.db"), tmp_path / "q").record(
        job, "delivered", {"folder_id": "f-1", "delivery": {"files": files, "coverage_report": False}}
    )
    return job


def test_a_delivered_demand_in_other_words_is_refused_and_the_exact_text_sends_once(tmp_path: Path) -> None:
    """FALSIFIER (the 126-139 shape): on the code before this the model's own
    words went out on a delivered job. Now they are refused with nothing spent
    and nothing sent, the refusal quotes the text, and that text sends once."""
    job = _deliver_demand(tmp_path)
    box = FakeMailbox()
    _ack_in_thread(box)
    binding = {"kind": "demand_job", "job_id": job}
    bound = _call(_broker(tmp_path, box), "msgraph_reply_bind", binding)
    (text,) = bound["fixed_wording"]
    assert '"Demand.Doe.docx"' in text and "Gap Audit" in text
    with pytest.raises(BindingRefused) as refused:
        _call(_broker(tmp_path, box), "msgraph_reply_bound", binding, payload={"comment": OTHER_WORDS})
    assert box.replies() == [] and text in str(refused.value)
    refusals = [r for r in _rows(_broker(tmp_path, box), "REPLY_BINDING") if r.get("outcome") == "send_refused"]
    assert refusals and "demand delivered" in refusals[-1]["reason"] and OTHER_WORDS not in json.dumps(refusals)
    out = _call(_broker(tmp_path, box), "msgraph_reply_bound", binding, payload={"comment": text}, session_id="s")
    assert out["recipients"] == [ADMIN] and len(box.replies()) == 1
    with pytest.raises(BindingRefused):
        _call(_broker(tmp_path, box), "msgraph_reply_bound", binding, payload={"comment": text}, session_id="s")
    assert len(box.replies()) == 1


def test_a_notice_reworded_or_rounded_is_refused(tmp_path: Path) -> None:
    _job_id, notice = _negotiation_notice(tmp_path)
    box = FakeMailbox()
    binding = {"kind": "negotiation_job", "job_id": notice}
    bound = _call(_broker(tmp_path, box, NEG_YAML), "msgraph_reply_bind", binding)
    assert bound["fixed_wording"] == ["New offer on matter 200123.\n\nThanks,"]
    with pytest.raises(BindingRefused):
        _call(_broker(tmp_path, box, NEG_YAML), "msgraph_reply_bound", binding, payload={"comment": "New offer."})
    out = _call(
        _broker(tmp_path, box, NEG_YAML),
        "msgraph_reply_bound",
        binding,
        payload={"comment": bound["fixed_wording"][0]},
        session_id="s",
    )
    assert out["recipients"] == [ADMIN]


def test_a_note_with_a_word_added_is_refused(tmp_path: Path) -> None:
    note = _note(tmp_path)
    box = _note_box()
    binding = {"kind": "note_job", "job_id": note}
    with pytest.raises(BindingRefused):
        _call(_broker(tmp_path, box), "msgraph_reply_bound", binding, payload={"comment": "Filed.\n\nThanks, SMD"})
    assert box.replies() == []
    _call(_broker(tmp_path, box), "msgraph_reply_bound", binding, payload={"comment": "Filed.\n\nThanks,"})
    assert len(box.replies()) == 1


# -- the chronology's allowance is the broker's read at bind time -------------------

MEDCHRON_YAML = YAML + (
    "personas:\n"
    "  - slug: operator\n"
    "    skills:\n"
    "      - name: medical-chronology-maintainer\n"
    "        enabled: true\n"
    "        settings:\n"
    "          chronology_package_page_allowance_per_month: 1000\n"
)


def _medchron_broker(tmp_path: Path, box: FakeMailbox):
    from workspace_broker.medchron_ledger import MedchronLedger
    from workspace_broker.medchron_verbs import MedchronVerbs

    broker = _broker(tmp_path, box, MEDCHRON_YAML)
    broker.medchron = MedchronVerbs(
        MedchronLedger(broker.audit_db_path, tmp_path / "mq"),
        customer_yaml=str(broker.customer_path),
        customer_slug="firm",
        audit_append=broker.ledger.append,
        gateway_pid=broker.gateway_pid,
        resolve_agent_uid=lambda: broker.agent_uid,
    )
    return broker


def test_the_chronology_reply_states_what_medchron_allowance_answers(tmp_path: Path) -> None:
    from workspace_broker.medchron_ledger import MedchronLedger

    ledger = MedchronLedger(str(tmp_path / "audit.db"), tmp_path / "mq")
    job = ledger.submit(
        {
            "matter": {"id": MATTER, "number": "900201", "title": "Doe v. Roe"},
            "units": [{"client_name": "Jane Doe", "surname": "Doe", "dob": "01/01/1980"}],
            "incident": {"date": "2025-01-01", "source": "matter_layout"},
            "requested_by": ADMIN,
            "request_ref": IMID,
        },
        remaining=1000,
    )
    ledger.record(job, "running", {})
    ledger.record(job, "delivered", {"documents": 12, "pages": 300, "cents": 100, "folder_id": "f-1"})
    box = FakeMailbox()
    _ack_in_thread(box)
    broker = _medchron_broker(tmp_path, box)
    state = broker.medchron.allowance_state()
    status = _call(broker, "medchron_job_status", {}, job_id=job)
    bound = _call(broker, "msgraph_reply_bind", {"kind": "medchron_job", "job_id": job})
    expected = f"This delivery used 300 pages; {state['remaining']} pages remain for {state['month']}."
    assert bound["fixed_wording"][0].endswith(expected) and state["remaining"] == 700
    assert status["job"]["reply_text"] == bound["fixed_wording"][0]


# -- each status read carries the same text the bind returns ------------------------


def _litigation_broker(tmp_path: Path):
    from workspace_broker.litigation_ledger import LitigationLedger
    from workspace_broker.litigation_verbs import LitigationVerbs

    broker = _broker(tmp_path, FakeMailbox(), LIT_YAML)
    broker.litigation = LitigationVerbs(
        LitigationLedger(broker.audit_db_path, tmp_path / "lq"),
        customer_yaml=str(broker.customer_path),
        audit_append=broker.ledger.append,
        firm_config_path=str(tmp_path / "firm.yaml"),
    )
    return broker


def test_the_litigation_status_read_carries_the_bind_text(tmp_path: Path) -> None:
    job = _litigation_job(tmp_path, ["running", "delivered"])
    broker = _litigation_broker(tmp_path)
    status = _call(broker, "litigation_job_status", {}, job_id=job)
    bound = _call(broker, "msgraph_reply_bind", {"kind": "litigation_job", "job_id": job})
    assert status["job"]["reply_text"] == bound["fixed_wording"][0]
    assert 'folder "Litigation Status"' in status["job"]["reply_text"]


def test_a_failed_job_status_carries_no_reply_text(tmp_path: Path) -> None:
    job = _litigation_job(tmp_path, ["failed"])
    status = _call(_litigation_broker(tmp_path), "litigation_job_status", {}, job_id=job)
    assert "reply_text" not in status["job"] and "reply_texts" not in status["job"]


# -- every sentence reads as the firm's words, never the system's --------------------


def _samples() -> list[str]:
    return [t for _lane, _key, t in fixed_wording.delivered_templates()]


def test_no_sentence_names_the_work_as_a_job_or_carries_a_dollar_figure() -> None:
    for sentence in _samples():
        lowered = sentence.lower()
        assert " job" not in lowered and "pipeline" not in lowered and " model" not in lowered, sentence
        assert "$" not in sentence and "\N{EM DASH}" not in sentence, sentence


def test_the_renderer_modules_hold_no_mutable_state_between_calls() -> None:
    row = {"state": "delivered", "matters_total": 1, "delivery_json": _files(("workbook", "A.xlsx"))}
    first = delivered_wording.litigation(row)
    delivered_wording.litigation({**row, "matters_total": 2})
    assert delivered_wording.litigation(row) == first
    assert delivered_matter.stored({"text": "x"}) == "x\n\nThanks,"


def test_a_broker_with_no_audit_ledger_renders_nothing_and_opens_no_ledger(tmp_path: Path, monkeypatch) -> None:
    """Found building this: a status read on a broker with no audit ledger
    opened a job ledger at the path ``str(None)``, a file named "None" in the
    working directory. FALSIFIER: drop the guard in ``reply_text.texts_for``."""
    from workspace_broker import reply_text

    monkeypatch.chdir(tmp_path)
    broker = _broker(tmp_path, FakeMailbox())
    broker.audit_db_path = None
    assert reply_text.texts_for(broker, "litigation_job", "01M5ABCDEFGHJKMNPQRSTVWXYZ") == []
    assert not (tmp_path / "None").exists()


# -- an SMD note with a numbered list (2026-12-02) ----------------------------------
# Every note with a numbered list was recorded ``wording_differs``: the sent copy
# is an HTML list, the approved text a plain one, the words the same. Invented text.

LIST_NOTE = "Hi,\n\nThree documents are filed:\n1. The responses\n2. The index\n3. The attorney notes"
LIST_HTML = (
    "<p>Hi,</p><p>Three documents are filed:</p>"
    "<ol><li>The responses</li><li>The index</li><li>The attorney notes</li></ol><p>Thanks,</p>"
)


def _paragraphs(plain: str) -> str:
    """The plain text as a paragraph per line, the way a mail client sends it."""
    return "".join(f"<p>{line}</p>" for line in (plain + "\n\nThanks,").splitlines() if line)


def test_a_numbered_list_sent_as_html_is_the_approved_wording() -> None:
    row = {"text": LIST_NOTE}
    fixed_wording.check("note_job", row, "", LIST_HTML)
    fixed_wording.check("note_job", row, LIST_NOTE + "\n\nThanks,", "")
    fixed_wording.check("note_job", row, "", _paragraphs(LIST_NOTE))
    # a list item that keeps its marker as text is the same item
    fixed_wording.check("note_job", row, "", LIST_HTML.replace("<li>The index", "<li>2. The index"))


@pytest.mark.parametrize(
    ("approved", "sent_text", "sent_html"),
    [
        # a numbered line's number changed, as text or as another marker
        ("Hi,\n\nThe total is\n250. Thanks for asking.", "Hi,\n\nThe total is\n999. Thanks for asking.\n\nThanks,", ""),
        ("Hi,\n\nThe total is\n250. Thanks for asking.", "", _paragraphs("Hi,\n\nThe total is\n9) Thanks for asking.")),
        ("Hi,\n\nDue in\n10. days", "Hi,\n\nDue in\n30. days\n\nThanks,", ""),
        (LIST_NOTE, "", _paragraphs(LIST_NOTE.replace("1. ", "- "))),
        # a line's number or bullet dropped from plain text
        ("Hi,\n\nThe total is\n250. Thanks for asking.", "Hi,\n\nThe total is Thanks for asking.\n\nThanks,", ""),
        ("Hi,\n\nThe amount owed\n- 50 dollars", "Hi,\n\nThe amount owed\n50 dollars\n\nThanks,", ""),
        # a list item where the approved line has no marker, or items reordered
        ("Hi,\n\nFiled:\nResponses", "", "<p>Hi,</p><p>Filed:</p><ul><li>Responses</li></ul><p>Thanks,</p>"),
        (
            "Hi,\n\nFiled:\n1. Responses\n2. Index",
            "",
            "<p>Hi,</p><p>Filed:</p><ol><li>Index</li><li>Responses</li></ol><p>Thanks,</p>",
        ),
        # a number moved to a line's start
        ("Hi,\n\nSee item 3 below.", "Hi,\n\nSee item\n3. below.\n\nThanks,", ""),
    ],
)
def test_a_marker_is_dropped_only_where_the_approved_line_has_that_marker(approved, sent_text, sent_html) -> None:
    """FALSIFIER (review r39, P3a): a list marker is forgiven only as an HTML
    list item on a line the approved text numbers; a changed or dropped
    "250." at a line's start is a changed word."""
    with pytest.raises(fixed_wording.FixedWordingRefused):
        fixed_wording.check("note_job", {"text": approved}, sent_text, sent_html)


@pytest.mark.parametrize(
    "html",
    [
        LIST_HTML.replace("The index", "The signed index"),  # a word inserted in a list item
        LIST_HTML.replace("<li>The attorney notes</li>", ""),  # an item dropped
        LIST_HTML.replace("Three documents", "Two documents"),  # a word changed outside the list
    ],
)
def test_a_real_word_difference_in_a_listed_note_still_differs(html: str) -> None:
    """FALSIFIER: normalizing the list must not hide a change in the words."""
    with pytest.raises(fixed_wording.FixedWordingRefused):
        fixed_wording.check("note_job", {"text": LIST_NOTE}, "", html)


def test_a_number_that_is_not_a_list_marker_still_counts() -> None:
    """Only a 1 to 3 digit marker with its dot or bracket is dropped: a year at
    a line's start is a word like any other."""
    note = "Hi,\n\n2019 records are filed."
    fixed_wording.check("note_job", {"text": note}, note + "\n\nThanks,", "")
    with pytest.raises(fixed_wording.FixedWordingRefused):
        fixed_wording.check("note_job", {"text": note}, "Hi,\n\nrecords are filed.\n\nThanks,", "")


def _forms_row(files: list[dict[str, str]]) -> dict[str, object]:
    return {"state": "delivered", "matter_number": "900201", "matter_id": MATTER, "file_to_matter_id": MATTER,
            "delivery_json": json.dumps({"files": files})}  # fmt: skip


def test_a_filed_court_form_is_named_in_its_own_sentence_never_as_house_style() -> None:
    """Bug review of #4611: the reply named role-draft files only, so a filed form went unmentioned, and a
    form-only delivery read as a bare "The document ... is filed". A court form is the court's, never "in the
    firm's house style"; it counts with the drafts for "it" or "them"."""
    form = {"role": "form", "name": "Form Interrogatories, Set One - SAM DRIVER.pdf"}
    notes = {"role": "attorney_notes", "name": "Check before serving.docx"}
    (alone,) = fixed_wording.render("drafting_job", _forms_row([form, notes]))
    assert alone.startswith("The form interrogatories for matter 900201 are filed in the client matter, on the firm")
    assert '"Form Interrogatories, Set One - SAM DRIVER.pdf"' in alone and "house style" not in alone
    assert 'The attorney notes are filed beside it as "Check before serving.docx".' in alone
    (both,) = fixed_wording.render("drafting_job", _forms_row([{"role": "draft", "name": "Set 1.docx"}, form, notes]))
    assert (
        'house style and ready for attorney review: "Set 1.docx". The form interrogatories are filed beside it' in both
    )
    assert "beside them as" in both  # one draft and one form: the notes are beside them
    two = [form, {"role": "form", "name": "Form Interrogatories, Set One - ACME.pdf"}, notes]
    (pair,) = fixed_wording.render("drafting_job", _forms_row(two))
    assert "beside them as" in pair and pair.count("Form Interrogatories, Set One") == 2


def test_a_reply_naming_the_form_names_the_delivery_that_filed_it() -> None:
    from workspace_broker import drafting_ask_words

    row = {
        "delivery_json": json.dumps(
            {"files": [{"role": "form", "name": "Form Interrogatories, Set One - SAM DRIVER.pdf"}]}
        )
    }
    assert drafting_ask_words.draft_names(row) == ["Form Interrogatories, Set One - SAM DRIVER.pdf"]
    assert drafting_ask_words.names_delivery("About the form interrogatories you sent", [row])
