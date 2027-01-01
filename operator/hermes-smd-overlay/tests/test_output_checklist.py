"""The output checklist scanner (``shared/output_checklist``), pure.

The standard every case here answers: would a good paralegal have sent, filed or
handed this over as is? The wired half, where each surface meets the scanner,
is ``tests/test_output_checklist_wired.py``.
"""

from __future__ import annotations

import pytest

from shared import output_checklist as oc
from shared import output_checklist_rules as ocr

# The dashes are spelled by code point so this file carries none itself.
_EM = chr(0x2014)
_EN = chr(0x2013)


def _rules(body: str, surface: str = oc.STAFF_SEND) -> list[str]:
    return sorted(v.rule for v in oc.check(body, surface))


# ---------------------------------------------------------------------------
# What a correct staff email looks like passes
# ---------------------------------------------------------------------------


def test_a_digest_with_headings_and_list_markers_passes_on_the_wire():
    """The wire text is render_plain's: headings and bold are gone before a
    reader sees them, and a plain-text list IS its markers."""
    digest = (
        "## Needs you today\n"
        "- **2026-PI-101** Garcia: hearing Oct 7 at 9:30 a.m., Dept 31\n"
        "- 2026-PI-104 Nguyen: lien payoff of $1,250.00 is due\n"
        "\n"
        "## This week\n"
        "1. Call the adjuster\n"
        "2. Send the records request\n"
    )
    assert _rules(digest) == []


def test_the_act_tag_is_a_thing_a_person_replies_to_and_passes():
    assert _rules("Reply yes to delete it. [act 1a2b3c4d]") == []


@pytest.mark.parametrize(
    "body",
    [
        "At 9:00 a.m. in Dept 31.",
        "At 9:00 AM in Dept 31.",
        "From 2:30-4:00 p.m.",
        "From 2:30 to 4 p.m.",
        "Dept 31",
        "2026-PI-101 owes $1,250.00.",
        "Smith Depo. 22:14-23:2 covers it.",
        "See Tr. 5:3 for the answer.",
        "Smith Depo. 22:14-23:20 covers it.",
        "Tr. 105:3-106:12 covers it.",
        "The MEDI-CAL lien is open.",
        "Sections 1" + _EN + "5 apply.",
        "christa <christa@firm.example> asked for it.",
        "PLAINTIFF filed the motion.",
        "Garcia v. SMITH TRUCKING is set for trial.",
        "The SROG-1 responses are due.",
        "Noon works, and so does 12:00 noon.",
    ],
)
def test_ordinary_firm_writing_passes(body: str):
    assert _rules(body) == []


# ---------------------------------------------------------------------------
# What a paralegal would correct fails, one violation per rule
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "body",
    [
        "Matter a1b2c3d4-1111-2222-3333-444455556666 is late.",
        "Ref 01J9Z8Y7X6W5V4T3S2R1Q0P9N8 is late.",
        "Reply ACK-7Q3M2K to confirm.",
        "Digest " + "ab" * 16 + " sent.",
    ],
)
def test_an_internal_id_fails(body: str):
    assert _rules(body) == ["internal_id"]


@pytest.mark.parametrize(
    ("body", "rule"),
    [
        ("The hearing is at 16:30.", "bare_clock"),
        ("The hearing is at 9:00:00 today.", "bare_clock"),
        ("The hearing is at 2026-10-07T16:30:00Z.", "iso_timestamp"),
        ("The hearing is at 16:30 UTC.", "utc_time"),
        ("The hearing is at 16:30Z.", "utc_time"),
        # Same shape as a page:line range, no cite word: a UTC hearing window.
        ("Hearing runs 16:30-17:00.", "bare_clock"),
    ],
)
def test_a_time_the_firm_would_not_write_fails(body: str, rule: str):
    assert _rules(body) == [rule]


def test_one_iso_stamp_is_one_violation_not_three():
    assert _rules("Set for 2026-10-07T16:30:00.000-07:00 in Dept 31.") == ["iso_timestamp"]


def test_bold_in_prose_fails_but_the_same_bold_in_a_report_passes():
    assert _rules("This is **urgent** for the Garcia file.") == ["emphasis_marks"]
    assert _rules("## Garcia\n- This is **needed** for the file.") == []


@pytest.mark.parametrize(
    ("body", "rule"),
    [
        ("Bring the <b>binder</b>.", "html_tag"),
        ("Use `render` for it.", "emphasis_marks"),
        ("| Matter | Date |\n| 101 | Oct 7 |", "pipe_table"),
    ],
)
def test_markup_a_paralegal_would_remove_fails(body: str, rule: str):
    assert _rules(body) == [rule]


@pytest.mark.parametrize("surface", [oc.STAFF_SEND, oc.EVERY_OUTPUT, oc.EXTERNAL_REPLY, oc.MEMO])
def test_punctuation_and_capitals_never_hold_an_email_or_a_file_note(surface: str):
    """FALSIFIER: put any of the three style rules back on a send surface."""
    assert _rules(f"IMPORTANT NEWS! Two items {_EM} both due, one {_EN} at noon.", surface) == []


def test_the_fragment_is_quoted_in_the_detail_and_the_remedy_follows_the_reason():
    (violation,) = oc.check("The hearing is at 16:30.", oc.STAFF_SEND)
    assert "'16:30'" in violation.detail
    reason, _, remedy = violation.detail.partition(". ")
    assert "16:30" in reason and "a.m." in remedy


# ---------------------------------------------------------------------------
# Report-only rules
# ---------------------------------------------------------------------------


def test_twenty_one_lines_is_a_report_only_violation():
    body = "\n".join(f"Line {i} of the update." for i in range(21))
    assert _rules(body) == ["max_lines"]
    assert oc.refusing(oc.check(body, oc.STAFF_SEND)) == []
    assert "max_lines" in oc.REPORT_ONLY_RULES


def test_twenty_lines_is_within_the_ceiling():
    body = "\n\n".join(f"Line {i} of the update." for i in range(20))
    assert _rules(body) == []


def test_a_caption_excuses_only_the_capitals_inside_it():
    assert _rules("URGENT re Garcia v. Smith Trucking deadline", oc.DOCX) == ["caps_emphasis"]
    assert _rules("Garcia v. SMITH TRUCKING deadline moved.", oc.DOCX) == []


def test_capitals_touching_a_hyphen_are_a_spelling():
    assert _rules("The MEDI-CAL lien and the SROG-1 set are open.", oc.DOCX) == []


def test_urgent_in_capitals_is_refused_and_plaintiff_is_not():
    # Report-only until 2026-09-30: zero capitals rows on the pilot's notes and
    # staff sends since the gate shipped, and CRITICAL in a document that day.
    assert _rules("URGENT: the Garcia file needs you.", oc.DOCX) == ["caps_emphasis"]
    (refused,) = oc.refusing(oc.check("URGENT: the Garcia file needs you.", oc.DOCX))
    assert refused.rule == "caps_emphasis" and "URGENT" in refused.detail
    assert "caps_emphasis" not in oc.REPORT_ONLY_RULES
    assert _rules("PLAINTIFF: the Garcia file needs you.", oc.DOCX) == []


def test_a_heading_line_is_layout_not_emphasis():
    assert oc._caps("# TRIAL BINDER INDEX\nTrial is October 13, 2026.", oc.DOCX) is None
    assert oc._caps("TRIAL BINDER INDEX\nTrial is October 13, 2026.", oc.DOCX).group(0) == "TRIAL"
    assert (
        oc._caps("# TRIAL BINDER INDEX\nCRITICAL: trial is October 13.", oc.DOCX).group(0)
        == "CRITICAL"
    )


def test_a_quoted_record_title_keeps_the_firms_capitals():
    # An admin confirmation quotes the calendar entry's own subject.
    line = (
        'Delete the entry (2026-11-03 "Depo prep EDITED") and reply "yes, delete them" to proceed.'
    )
    assert _rules(line, oc.DOCX) == []
    assert _rules("Delete the entry EDITED today.", oc.DOCX) == ["caps_emphasis"]


FOLDER = "MEDICAL CHRONOLOGY - Jane Example 10-28-26 by Example Operator Agent"


def test_the_runners_folder_name_is_the_firms_spelling_not_emphasis():
    """A joint matter, 2026-10-28: a ledger write and an SMD note naming the
    folder the runner created, unquoted, were held as shouting. FALSIFIER: on
    the old rule both of these refused on 'MEDICAL'."""
    note = f"Chronology run delivered in {FOLDER}: 4 files; 55 documents and 2048 pages read."
    assert oc._caps(note, oc.DOCX) is None
    assert _rules(f"The chronology is filed in {FOLDER} on the matter.", oc.DOCX) == []
    # A second client's folder on the same line, and a client name the firm
    # spells in capitals, are both the folder's own text.
    two = f"Filed in {FOLDER} and in MEDICAL CHRONOLOGY - JOHN EXAMPLE-SMITH 10-28-26."
    assert oc._caps(two, oc.DOCX) is None


def test_capitals_outside_the_folder_name_are_still_emphasis():
    """The pair's other half: the exemption is the folder's shape, nothing more."""
    assert _rules("The MEDICAL CHRONOLOGY is ready for review.", oc.DOCX) == ["caps_emphasis"]
    assert _rules("MEDICAL CHRONOLOGY - URGENT, call the adjuster today.", oc.DOCX) == [
        "caps_emphasis"
    ]
    (refused,) = oc.refusing(oc.check(f"URGENT: the chronology is in {FOLDER}.", oc.DOCX))
    assert refused.rule == "caps_emphasis" and "URGENT" in refused.detail
    # The same line with a shout after the name: the name is spared, the shout is not.
    assert oc._caps(f"Filed in {FOLDER}. Review it TODAY.", oc.DOCX).group(0) == "TODAY"


@pytest.mark.parametrize(
    "line",
    [
        "Please put this in the folder URGENT",
        "Please put this in the folder URGENT ASAP NOW",
        "SEE ATTACHED / ASAP",
        "the folder is EMPTY so DO NOT FILE",
        "'DO NOT SEND'",
        "‘DO NOT SEND’",
        "“DO NOT SEND”",
        "DO NOT SEND THIS UNTIL THE CLIENT FOLDER IS READY",
        "THIS IS VERY IMPORTANT FOLDER",
        "PLEASE REVIEW THIS IMMEDIATELY folder",
        "I put it in the IMPORTANT folder",
        "IMPORTANT: check the EMAILS folder",
        "check the EMAILS folder. IMPORTANT",
        "READ THIS > NOW",
        "URGENT \\ ASAP",
        "Please file it. URGENT / ASAP.",
        "Subfolder ASAP is ready",
        "Folder: URGENT READ NOW PLEASE",
        "folder URGENT. PLEASE CALL ME BACK TODAY",
        "Saved to the folder named DO NOT FILE UNTIL APPROVED",
        "It's 'VERY URGENT' and 'MUST SEND'",
        "(‘VERY URGENT’)",
        "Note: 'HURRY' now",
        "the folder\nURGENT",
        "PLEASE NOTE\nfolder",
        "PLEASE CHECK THE CLIENT DOCUMENTS folder NOW",
        "PLEASE CHECK THE CLIENT DOCUMENTS folder",
        "I NEED THIS TODAY > tomorrow",
        "Pages 3 > 2, THIS IS WRONG",
        "Plaintiff's 'REALLY BAD' day",
        "He said 'WAIT HERE' then 'STOP'",
        "We can't WAIT. It's 'not' ok",
    ],
)
def test_shouting_beside_a_folder_a_path_mark_or_a_quote_is_refused(line):
    """A review of a proposed folder-name exemption (November 2026) found 25 of
    these 31 shouting inputs slipped through it: a capitals run before or after
    the word folder, beside ">", "\\" or " / ", or inside single or typographic
    quotes. The exemption was withdrawn. Each stays a refusal: only straight
    double quotes and the runner's folder name spare capitals."""
    assert _rules(line, oc.DOCX) == ["caps_emphasis"]


def test_the_writing_rules_state_every_refusing_staff_rule_and_pass_the_gate():
    """The guidance the model reads before its first draft (SOUL.md) names a line
    for every rule the staff gate refuses on, and itself passes that gate."""
    lines = ocr.writing_rules(oc.STAFF_SEND)
    rules = oc._SURFACES[oc.STAFF_SEND][0]
    assert all(ocr.WRITER_LINES[rule] in lines for rule in rules)
    assert oc.refusing(oc.check("\n".join(lines), oc.STAFF_SEND)) == []
    household = ocr.writing_rules(oc.STAFF_SEND, oc.PROFILE_HOUSEHOLD)
    # A household seat is no firm: no firm, matter or client in its wording.
    words = " ".join(household).lower()
    assert "firm" not in words and "matter" not in words and "client" not in words
    assert oc.refusing(oc.check("\n".join(household), oc.STAFF_SEND, oc.PROFILE_HOUSEHOLD)) == []
    # House style is stated apart from the rules, and only to a firm's seat.
    assert ocr.STYLE_LINE not in lines + household


def test_not_captured_in_a_document_is_refused():
    (refused,) = oc.refusing(
        oc.check("Motions in limine deadline: NOT CAPTURED. Attorney to confirm.", oc.DOCX)
    )
    assert refused.rule == "caps_emphasis"


# ---------------------------------------------------------------------------
# The file-note surface
# ---------------------------------------------------------------------------


def test_a_memo_with_a_quote_and_bold_is_not_refused_here():
    """The connector normalizes headings, emphasis and quotes after the hook;
    refusing them here would refuse every log-memo skill on day one."""
    assert _rules("> **What:** the motion was served.\n## Next\nNothing to do.", oc.MEMO) == []


def test_a_memo_with_a_table_fails_and_is_told_to_file_a_document():
    (violation,) = oc.check("| Exhibit | Page |\n| 1 | 4 |", oc.MEMO)
    assert violation.rule == "pipe_table"
    assert "render_docx_draft" in violation.detail


def test_a_memo_carries_the_time_rules():
    assert _rules("Hearing moved to 16:30.", oc.MEMO) == ["bare_clock"]


def test_a_sixteen_line_memo_is_reported_with_the_document_remedy():
    body = "\n".join(f"Line {i}." for i in range(16))
    (violation,) = oc.check(body, oc.MEMO)
    assert violation.rule == "max_lines"
    assert "render_docx_draft" in violation.detail


# ---------------------------------------------------------------------------
# The document surface and the external reply surface
# ---------------------------------------------------------------------------


def test_a_docx_caption_table_and_a_deposition_cite_pass():
    markdown = (
        "| SUPERIOR COURT OF CALIFORNIA | Case No. 24STCV01234 |\n"
        "|---|---|\n"
        "# SEPARATE STATEMENT\n"
        "**Fact 1.** Smith testified at 22:14-23:2!\n"
    )
    assert _rules(markdown, oc.DOCX) == []


def test_a_docx_paragraph_in_capitals_is_refused_but_its_title_and_caption_are_not():
    # The pilot binder index of 2026-09-29: a caps title and caption block are
    # convention; "CRITICAL:" opening a paragraph is what a paralegal corrects.
    markdown = (
        "# TRIAL BINDER INDEX (DRAFT)\n"
        "| SUPERIOR COURT OF CALIFORNIA | Case No. 24STCV01234 |\n"
        "|---|---|\n"
        "| Motions in limine | NOT CAPTURED |\n"
        "CRITICAL: FSC is October 2, 2026. Trial is October 13, 2026.\n"
    )
    (refused,) = oc.refusing(oc.check(markdown, oc.DOCX))
    assert refused.rule == "caps_emphasis" and "CRITICAL" in refused.detail
    assert _rules(markdown.replace("CRITICAL: ", ""), oc.DOCX) == []


def test_a_docx_with_an_internal_id_fails():
    markdown = "| Caption | x |\nMatter a1b2c3d4-1111-2222-3333-444455556666\n"
    assert _rules(markdown, oc.DOCX) == ["internal_id"]


def test_an_external_reply_checks_ids_and_stamps_only():
    assert _rules("Thanks, we will help! See you at 16:30.", oc.EXTERNAL_REPLY) == []
    assert _rules("Stamp 2026-10-07T16:30:00Z.", oc.EXTERNAL_REPLY) == ["iso_timestamp"]


# ---------------------------------------------------------------------------
# Plumbing
# ---------------------------------------------------------------------------


def test_rule_names_carry_no_fragment():
    violations = oc.check("Matter a1b2c3d4-1111-2222-3333-444455556666 at 16:30!", oc.STAFF_SEND)
    names = oc.rule_names(violations)
    assert names == "bare_clock,internal_id"
    assert "16:30" not in names and "a1b2" not in names


def test_an_unknown_surface_checks_nothing():
    assert oc.check("At 16:30!", "no-such-surface") == []


def test_the_counter_is_per_session_and_per_message():
    counter = oc.RefusalCounter()
    key = oc.fingerprint("The hearing is at 16:30.")
    assert [counter.bump("s1", key) for _ in range(3)] == [1, 2, 3]
    assert counter.bump("s2", key) == 1
    assert counter.bump("s1", oc.fingerprint("Another message at 17:00.")) == 1


def test_a_full_counter_evicts_only_its_oldest_slot():
    """Clearing the whole table under load would reset every session's
    near-exhausted count and reopen the loop."""
    counter = oc.RefusalCounter(max_entries=3)
    counter.bump("s1", "a")
    counter.bump("s2", "b")
    counter.bump("s2", "b")
    counter.bump("s3", "c")
    counter.bump("s3", "c")
    assert counter.bump("s4", "d") == 1
    assert counter.count("s1", "a") == 0
    assert counter.count("s2", "b") == 2
    assert counter.count("s3", "c") == 2


def test_the_known_caps_list_holds_no_word_shorter_than_the_floor():
    assert all(len(word) >= 4 and word.isupper() for word in oc.KNOWN_CAPS)


# ---------------------------------------------------------------------------
# Machine-read marker lines on a file note (MEMO_MACHINE_LINES, debt)
# ---------------------------------------------------------------------------

_G = "a1b2c3d4-1111-2222-3333-444455556666"
_G2 = "b1b2c3d4-1111-2222-3333-444455556666"


@pytest.mark.parametrize(
    "line",
    [
        f"fileId {_G} recorded",
        f"fileId {_G} recorded.",
        f"op-mmou:{_G}:638609288928990639",
        f"Package job: job-42; covered document ids: {_G}, {_G2}",
        "Package job: job-42; covered document ids: covered set unrecorded",
    ],
)
def test_a_whole_marker_line_passes_on_a_memo(line):
    body = f"[Operator] Service confirmation as of Oct 7\nService confirmed.\n{line}"
    assert _rules(body, oc.MEMO) == []


def test_the_same_id_inside_prose_on_a_memo_fails():
    assert _rules(f"Service confirmed, fileId {_G} recorded.", oc.MEMO) == ["internal_id"]
    assert _rules(f"Note: op-mmou:{_G}:638609288928990639", oc.MEMO) == ["internal_id"]


def test_a_marker_line_on_a_staff_send_fails():
    assert _rules(f"fileId {_G} recorded", oc.STAFF_SEND) == ["internal_id"]
    assert _rules(f"op-mmou:{_G}:638609288928990639", oc.EXTERNAL_REPLY) == ["internal_id"]


def test_a_facts_digest_line_passes_on_a_memo_and_fails_elsewhere():
    body = "[Operator] Deadlines as of Oct 7\nAnswer due Oct 9.\nfacts 0123456789ab"
    assert _rules(body, oc.MEMO) == []
    assert _rules("facts 0123456789ab", oc.STAFF_SEND) == ["internal_id"]


def test_a_facts_digest_inside_prose_on_a_memo_fails():
    assert _rules("facts 0123456789ab and more", oc.MEMO) == ["internal_id"]


# ---------------------------------------------------------------------------
# Short entry ids a routine cites after a naming word
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("surface", [oc.MEMO, oc.STAFF_SEND])
def test_a_calendar_entry_cited_by_short_id_fails_with_the_entry_remedy(surface):
    violations = oc.check("Oct 6 at 9:30 a.m., Dept 3 (event cef69a47)", surface)
    assert [v.rule for v in violations] == ["internal_id"]
    assert "the internal id 'cef69a47'" in violations[0].detail
    assert "'event cef69a47'" not in violations[0].detail
    assert "calendar entry by its subject and date" in violations[0].detail
    assert "never by id" in violations[0].detail


@pytest.mark.parametrize(
    "body",
    [
        "It was reported in task 98570c78.",
        "Saved as file 3061ca2e.",
        "Task 223145b9 is open.",
        "See document: a1b2c3d4e5f6.",
        "Memo #0a1b2c3d was updated.",
    ],
)
def test_a_short_entry_id_after_a_naming_word_fails(body: str):
    assert _rules(body) == ["internal_id"]
    assert _rules(body, oc.MEMO) == ["internal_id"]


@pytest.mark.parametrize(
    "body",
    [
        "Case No. 25STCV31844 is set for trial.",
        "Bates 000123 through 000200.",
        "Hold the deadbeef release.",
        "File 20250101 is the firm's number.",
        "matter 2026-PI-101 is open.",
        "Job 4 of 5 is done.",
        "Task: call the client at 10",
        "See doc 2.",
        "Use id 12.",
        "The task list is short.",
    ],
)
def test_a_number_or_word_that_is_not_an_entry_id_passes(body: str):
    assert _rules(body) == []


def test_a_matter_guid_after_the_word_matter_is_one_hit_with_the_matter_remedy():
    violations = oc.check(f"Matter {_G} is late.", oc.STAFF_SEND)
    assert [v.rule for v in violations] == ["internal_id"]
    assert "firm's own matter number" in violations[0].detail


# ---------------------------------------------------------------------------
# system_vocabulary: a task's delivery reply (2026-11-03)
# ---------------------------------------------------------------------------


def _vocab(body: str, surface: str = oc.STAFF_SEND) -> bool:
    return "system_vocabulary" in [v.rule for v in oc.check(body, surface, task_reply=True)]


@pytest.mark.parametrize(
    "body",
    [
        # The two sentences the attorney read.
        "The job searched his reports.",
        "The job's source for this is the complaint.",
        "This job could not find a DME report in the file.",
        "The drafting job filed both documents.",
        "The chronology job is still running.",
        "Our job held the brief because no complaint was found.",
        "The job also flagged two caption discrepancies.",
        "The job’s own notes list three items.",
        "Job ID 01J0000000000000000000000Z.",
        "The pipeline read the matter.",
        "The language model drafted the summary.",
        "The model drafted section four.",
        "The drafting lane is not enabled.",
    ],
)
def test_a_task_reply_naming_our_work_is_refused(body: str) -> None:
    assert _vocab(body)
    assert _vocab(body, oc.EXTERNAL_REPLY)


@pytest.mark.parametrize(
    "body",
    [
        # The employment and traffic senses a personal injury file is full of.
        "He was unable to return to the job until March.",
        "His job was full time, and the job site was in Mesa.",
        "She lost the job after the collision.",
        "The job held by the plaintiff paid hourly.",
        # "Task" is the firm's own everyday word: its Smokeball tasks, a worker's duties, a court's or an
        # agency's. FALSIFIER: add "task" beside "job" in _SYSTEM_VOCAB.
        "The negotiation task is due Friday.",
        "The records task you assigned to Maria is done.",
        "The brief is listed under the task list.",
        "The requests ask for documents identifying the task ID for each repair.",
        "The drafting task was closed by your paralegal on Monday.",
        "That task found its way onto the wrong matter.",
        "The demand task is overdue, and the task's notes name the adjuster.",
        "The litigation task for the site inspection is still open.",
        "Each task listed in the job description requires lifting.",
        "The deputy was assigned to the task force under the task order.",
        "What kind of work did he do before the collision?",
        "The job's physical demands are not in the record.",
        "He was injured on the job.",
        "The defendant entered the lane without signaling.",
        "The runner was struck in the crosswalk.",
        "The model year of the vehicle is 2019.",
        "The railing was not required by code.",
        "In the long run the lien may be reduced.",
        # The firm's own name for the seat, as a held task's fixed wording uses it.
        "Nothing new has been put in the firm's Operator Library.",
        "The mediation brief is filed. His reports were searched, and the source for this is the complaint.",
    ],
)
def test_ordinary_words_in_a_task_reply_pass(body: str) -> None:
    assert not _vocab(body)


def test_our_own_task_id_is_refused_whatever_it_is_called() -> None:
    """What no person writes, our 26-character id, is the internal-id rule's on every reply, "task" or not.
    FALSIFIER: drop ``_ULID`` from the internal-id rule."""
    for said in (
        "The task id is 01M7ABCDEFGHJKMNPQRSTVWXYZ.",
        "It is filed, 01M7ABCDEFGHJKMNPQRSTVWXYZ.",
    ):
        for surface in (oc.STAFF_SEND, oc.EXTERNAL_REPLY):
            assert "internal_id" in [v.rule for v in oc.check(said, surface, task_reply=True)]


def test_the_rule_runs_only_on_a_task_reply() -> None:
    """FALSIFIER: put system_vocabulary on STAFF_SEND and every staff send on
    every seat (SMD's own included, where a job is a job) meets it."""
    assert "system_vocabulary" not in _rules("The job searched his reports.")
