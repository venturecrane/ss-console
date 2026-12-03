"""A discovery response's head is rendered by code from the firm's head form;
the model's head is discarded by structure, never edited
(``jobs/drafting/response_head.py``, ``response_owned.Owned.impose``).

WHY (2026-12-02): three rounds of editing the model's head with patterns left
title fragments, an unclosed bold mark, two titles on a re-run and lost the
text after the case number. The real failing shape: a one-row caption whose
right cell was the case number, the draft's title and a judge's line fused.
Every name, number and sentence here is invented.
"""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from jobs.drafting import response_head, response_owned, response_title, served
from jobs.drafting.outcome import DraftingFailed

TITLE_SLOT = (
    "`{{FILL: the response title in the firm's filed form: <OUR PARTY ROLE>'S RESPONSES TO "
    "<PROPOUNDING PARTY ROLE>'S <ORDINAL> SET OF <SPECIAL INTERROGATORIES / FORM INTERROGATORIES / "
    "REQUESTS FOR ADMISSION / REQUESTS FOR PRODUCTION>, for example PLAINTIFF'S RESPONSES TO DEFENDANT'S "
    "FIRST SET OF REQUESTS FOR PRODUCTION | served set}}`"
)


def _slot(name: str) -> str:
    return "{{FILL: HEAD " + name + " | CODE}}"


#: An invented firm's response skeleton with a head form.
SKELETON = "\n".join(
    [
        "<!--",
        "SKELETON: an invented firm's responses. MARKERS. {{FILL: what | source}}, {{ATTORNEY: decision}}.",
        "-->",
        "",
        "<!-- GUIDANCE: the caption follows the served set. -->",
        "",
        _slot("attorney_block"),
        f"Attorneys for {_slot('responding_party')}",
        "",
        f"**{_slot('court_name')}**",
        f"**FOR THE COUNTY OF {_slot('county')}**",
        "",
        "| | |",
        "| --- | --- |",
        f"| {_slot('plaintiffs')}, {_slot('plaintiff_role')}, v. {_slot('defendants')}, {_slot('defendant_role')}. "
        f"| Case No. {_slot('case_number')} |",
        f"| | **{TITLE_SLOT}** |",
        "",
        "| | |",
        "| --- | --- |",
        f"| PROPOUNDING PARTY: | {_slot('propounding_party')} |",
        f"| RESPONDING PARTY: | {_slot('responding_party')} |",
        f"| SET NO.: | {_slot('set_number')} |",
        "",
        "# PRELIMINARY STATEMENT",
        "",
        "{{FILL: the preliminary statement | the firm's form}}",
        "",
        "# RESPONSES",
        "",
    ]
)
#: The same firm before the re-mark: the head's values are free FILLs.
OLD_SKELETON = SKELETON.replace(_slot("case_number"), "`{{FILL: case number | served set caption}}`")
BLOCK = ["Jordan Sample (SBN 000000)", "Sample Law Group"]
CAP = {
    "fields": {
        "plaintiffs": [{"value": "JANE DOE"}],
        "defendants": [{"value": "ACME CORP."}],
        "court_name": {"value": "SUPERIOR COURT OF THE STATE OF CALIFORNIA"},
        "county": {"value": "EXAMPLE"},
        "case_number": {"value": "24EX000001"},
    }
}
KIND_TITLE = {
    "form_interrogatories": "FIRST SET OF FORM INTERROGATORIES",
    "requests_for_production": "FIRST SET OF REQUESTS FOR PRODUCTION",
    "special_interrogatories": "SECOND SET OF SPECIAL INTERROGATORIES",
}
BODY = ["# PRELIMINARY STATEMENT", "", "Responding party has not completed its investigation."]
JUDGE = "Assigned to Hon. Pat Example"


def _served(kind: str = "form_interrogatories", number: int = 1, **kw: str) -> served.ServedSet:
    base = served.ServedSet(
        set_type=kind,
        set_number=number,
        propounding_party="Defendant ACME CORP.",
        responding_party="Plaintiff JANE DOE",
        request_count=1,
        request_text="",
        drafted_by="operator",
    )
    return dataclasses.replace(base, **kw) if kw else base


def H(kind: str = "form_interrogatories", number: str = "One") -> list[str]:
    """The head the design renders for the invented firm."""
    return [
        *BLOCK,
        "Attorneys for Plaintiff JANE DOE",
        "",
        "**SUPERIOR COURT OF THE STATE OF CALIFORNIA**",
        "**FOR THE COUNTY OF EXAMPLE**",
        "",
        "| | |",
        "| --- | --- |",
        "| JANE DOE, Plaintiff, v. ACME CORP., Defendant. | Case No. 24EX000001 |",
        f"| | **PLAINTIFF'S RESPONSES TO DEFENDANT'S {KIND_TITLE[kind]}** |",
        "",
        "| | |",
        "| --- | --- |",
        "| PROPOUNDING PARTY: | Defendant ACME CORP. |",
        "| RESPONDING PARTY: | Plaintiff JANE DOE |",
        f"| SET NO.: | {number} |",
    ]


def _owned(s: served.ServedSet, cap: dict = CAP, skeleton: str = SKELETON) -> response_owned.Owned:
    tpl = response_head.template(skeleton)
    head = None
    if tpl is not None:
        head = response_head.render(tpl, response_head.values(s, cap, BLOCK, response_title.title_form(skeleton)))
    return response_owned.Owned(s, head=head)


def _doc(*lines: str) -> str:
    return "\n".join(lines) + "\n"


def _expect(head: list[str], *body: str) -> str:
    return "\n".join([*head, "", *body]).rstrip("\n") + "\n"


CAPTION_TOP = ["Jordan Sample", "Sample Law Group", "Attorneys for Plaintiff JANE DOE", "", "| | |", "| --- | --- |"]
ID_ROWS = ["", "| | |", "| --- | --- |", "| PROPOUNDING PARTY: | Defendant |", "| RESPONDING PARTY: | Plaintiff |",
           "| SET NO.: | 1 |", ""]  # fmt: skip


def _impose(s: served.ServedSet, *lines: str) -> str:
    out, _rec = _owned(s).impose(_doc(*lines))
    return out


# ---- the design's ten examples ---------------------------------------------------------------


def test_1_the_real_fused_cell_is_discarded_whole_one_title_the_right_case_number():
    row = (
        "| JANE DOE, Plaintiff, v. ACME CORP., Defendant. | Case No. 000 PLAINTIFF'S RESPONSES TO FORM "
        f"INTERROGATORIES, SET ONE {JUDGE} |"
    )
    out = _impose(_served(), *CAPTION_TOP, row, *ID_ROWS, *BODY)
    assert out == _expect(H(), *BODY)
    assert out.count("RESPONSES TO") == 1 and JUDGE not in out and "Case No. 000" not in out


@pytest.mark.parametrize(
    ("kind", "number", "title", "fragment"),
    [
        ("form_interrogatories", 1, "PLAINTIFF'S RESPONSES TO FORM INTERROGATORIES - GENERAL, SET ONE", "GENERAL"),
        (
            "requests_for_production",
            1,
            "PLAINTIFF'S RESPONSES TO DEMAND FOR INSPECTION AND PRODUCTION OF DOCUMENTS, SET ONE",
            "AND PRODUCTION OF DOCUMENTS",
        ),
        ("special_interrogatories", 2, "PLAINTIFF'S RESPONSES TO SPECIAL INTERROGATORIES [SET TWO]", "[SET TWO]"),
    ],
)
def test_2_3_4_a_drafted_title_leaves_no_fragment(kind, number, title, fragment):
    row = "| JANE DOE, Plaintiff, v. ACME CORP., Defendant. | Case No. 24EX000001 |"
    out = _impose(_served(kind, number), *CAPTION_TOP, row, f"| | **{title}** |", *ID_ROWS, *BODY)
    assert out == _expect(H(kind, ["One", "Two"][number - 1]), *BODY)
    assert fragment not in out and out.count("RESPONSES TO") == 1


def test_5_an_unclosed_bold_title_below_the_table_goes_and_the_heads_marks_balance():
    row = "| JANE DOE, Plaintiff, v. ACME CORP., Defendant. | Case No. 24EX000001 |"
    title = "**PLAINTIFF'S RESPONSES TO REQUESTS FOR ADMISSION OF TRUTH OF FACTS, SET ONE"
    out = _impose(_served(), *CAPTION_TOP, row, "", title, *ID_ROWS, *BODY)
    assert out == _expect(H(), *BODY)
    assert "TRUTH OF FACTS" not in out and all(ln.count("**") % 2 == 0 for ln in out.splitlines())


def test_6_a_judge_and_department_in_the_cell_print_nothing_and_are_kept_for_a_diagnosis(tmp_path):
    cell = f"| JANE DOE, Plaintiff, v. ACME CORP., Defendant. | Case No. 000<br>**TITLE**<br>{JUDGE}<br>Dept. 5 |"
    s = _served()
    owned = _owned(s)
    out = response_owned.impose(None, SimpleNamespace(data=tmp_path), _doc(*CAPTION_TOP, cell, *ID_ROWS, *BODY), owned)
    assert out == _expect(H(), *BODY)
    assert JUDGE in (tmp_path / response_head.DISCARDED).read_text(encoding="utf-8")
    rec = json.loads((tmp_path / response_owned.RECORD).read_text(encoding="utf-8"))
    assert rec["head_discarded"] == len([x for x in [*CAPTION_TOP, cell, *ID_ROWS] if x]) and "_discarded" not in rec


def test_7_no_caption_and_no_identification_block():
    out = _impose(_served(), "Jordan Sample", "Attorneys for Plaintiff", "", *BODY)
    assert out == _expect(H(), *BODY)


def test_8_a_prose_preamble_above_the_first_heading_is_kept():
    row = "| JANE DOE, Plaintiff, v. ACME CORP., Defendant. | Case No. 24EX000001 |"
    pre = "Plaintiff JANE DOE provides the following responses to Defendant's Form Interrogatories, as follows:"
    out = _impose(_served(), "| | |", "| --- | --- |", row, "", pre, "", *BODY)
    assert out == _expect(H(), pre, "", *BODY)


def test_9_a_re_run_is_byte_identical(tmp_path):
    row = (
        "| JANE DOE, Plaintiff, v. ACME CORP., Defendant. | Case No. 000 PLAINTIFF'S RESPONSES TO FORM "
        f"INTERROGATORIES, SET ONE {JUDGE} |"
    )
    owned = _owned(_served())
    once, _ = owned.impose(_doc(*CAPTION_TOP, row, *ID_ROWS, *BODY) + "\n=== ATTORNEY NOTES ===\n\n- a note\n")
    twice, rec = owned.impose(once)
    assert twice == once and once.count("RESPONSES TO") == 1
    assert rec["head_discarded"] == 0 and rec["_discarded"] == []
    assert owned.head_end(once.splitlines()) == len(H())
    response_owned.impose(None, SimpleNamespace(data=tmp_path), once, owned)
    assert not (tmp_path / response_head.DISCARDED).exists()  # code's own head is nobody's discard
    unit = SimpleNamespace(data=tmp_path / "unit")
    unit.data.mkdir()
    first = response_owned.impose(None, unit, _doc(*CAPTION_TOP, row, *ID_ROWS, *BODY), owned)
    kept = (unit.data / response_head.DISCARDED).read_text(encoding="utf-8")
    assert response_owned.impose(None, unit, first, owned) == first  # the gate's second pass
    assert (unit.data / response_head.DISCARDED).read_text(encoding="utf-8") == kept
    assert json.loads((unit.data / response_owned.RECORD).read_text(encoding="utf-8"))["head_discarded"] == 11


@pytest.mark.parametrize("skeleton", ["# SKELETON\n", OLD_SKELETON], ids=["no head form", "old skeleton"])
def test_10_a_firm_with_no_head_form_keeps_the_drafted_head_as_code_edits_it_today(tmp_path, skeleton):
    """No head form: nothing is discarded; the draft's head is edited in place
    as before head forms existed (``response_title``), here the identification
    block, and with no title form the attorney is told."""
    assert response_head.template(skeleton) is None
    row = "| JANE DOE, Plaintiff, v. ACME CORP., Defendant. | Case No. 000 PLAINTIFF'S RESPONSES, SET ONE |"
    doc = _doc(*CAPTION_TOP, row, *ID_ROWS, *BODY)
    owned = _owned(_served(), skeleton=skeleton)
    out, rec = owned.impose(doc)
    ids = [
        "| PROPOUNDING PARTY: | Defendant ACME CORP. |",
        "| RESPONDING PARTY: | Plaintiff JANE DOE |",
        "| SET NO.: | One |",
    ]
    assert out == doc.replace("\n".join(ID_ROWS[3:6]), "\n".join(ids)) and rec["title"] == "no_form"
    (tmp_path / response_owned.RECORD).write_text(json.dumps(rec), encoding="utf-8")
    assert response_owned.notes(tmp_path) == [response_title.NO_FORM_NOTE]
    assert response_owned.compose_skeleton(owned, skeleton, None) == skeleton  # the drafter sees it whole, as today


# ---- the risks, as inputs --------------------------------------------------------------------


def test_several_parties_a_side_print_in_caption_order_with_the_role_word_plural():
    cap = {**CAP, "fields": {**CAP["fields"], "plaintiffs": [{"value": "JANE DOE"}, {"value": "JOHN DOE"}],
                             "defendants": [{"value": "ACME CORP."}, {"value": "BETA LLC"},
                                            {"value": "DOES 1 through 50"}]}}  # fmt: skip
    s = _served()
    tpl = response_head.template(SKELETON)
    assert tpl is not None
    head = response_head.render(tpl, response_head.values(s, cap, BLOCK, response_title.title_form(SKELETON)))
    assert (
        "| JANE DOE; JOHN DOE, Plaintiffs, v. ACME CORP.; BETA LLC; DOES 1 through 50, Defendants. "
        "| Case No. 24EX000001 |"
    ) in head


def _run(tmp_path: Path, cap: dict | None, skeleton: str = SKELETON) -> SimpleNamespace:
    if cap is not None:
        (tmp_path / "caption.json").write_text(json.dumps(cap), encoding="utf-8")
    return SimpleNamespace(cls="discovery_response", data=tmp_path, firm=SimpleNamespace(skeleton=lambda cls: skeleton),
                           _block_lines=lambda: list(BLOCK))  # fmt: skip


def test_a_forum_nothing_names_stops_before_spend(tmp_path):
    cap = {"fields": {k: v for k, v in CAP["fields"].items() if k != "court_name"}}
    bare = _served(responding_party="JANE DOE", propounding_party="ACME CORP.")
    tpl = response_head.template(SKELETON)
    assert tpl is not None
    vals = response_head.values(bare, cap, BLOCK, None)
    assert vals["plaintiff_role"] == "" and "a court or an arbitration" in response_head.lacks(tpl, vals)[0]
    with pytest.raises(DraftingFailed, match=r"^served_invalid: "):
        response_owned.head_of(_run(tmp_path, cap), bare)


def test_a_side_the_caption_does_not_print_stops_before_spend_and_the_plan_checks_it_once_read(tmp_path):
    cap = {"fields": {k: v for k, v in CAP["fields"].items() if k != "defendants"}}
    with pytest.raises(DraftingFailed, match=r"^served_invalid: .*caption needs the defendants or respondents, and"):
        response_owned.parties_of(_run(tmp_path, cap), _served())
    # before the caption stage (the plan runs before it): nothing to check yet, no stop
    early = tmp_path / "before-caption"
    early.mkdir()
    assert response_owned.parties_of(_run(early, None), _served()).responding_party == "Plaintiff JANE DOE"


def test_a_job_with_no_attorney_block_or_no_court_line_keeps_the_drafted_head(tmp_path):
    """The form would drop the line, so the response would print less than the
    draft's head does today: the unit keeps the draft's head, edited as today."""
    run = _run(tmp_path, CAP)
    assert response_owned.head_of(run, _served()) == H()
    run._block_lines = lambda: []
    assert response_owned.head_of(run, _served()) is None
    court = tmp_path / "court"
    court.mkdir()
    no_court = {"fields": {k: v for k, v in CAP["fields"].items() if k != "court_name"}}
    assert response_owned.head_of(_run(court, no_court), _served()) is None  # "Plaintiff" names a court case


def test_an_arbitration_prints_no_court_line_and_its_own_role_words():
    cap = {"fields": {**{k: v for k, v in CAP["fields"].items() if k not in ("court_name", "county")}}}
    s = _served(responding_party="Claimant JANE DOE", propounding_party="Respondent ACME CORP.")
    tpl = response_head.template(SKELETON)
    assert tpl is not None
    head = response_head.render(tpl, response_head.values(s, cap, BLOCK, response_title.title_form(SKELETON)))
    assert not any("COUNTY" in ln or "SUPERIOR" in ln for ln in head)
    assert "| JANE DOE, Claimant, v. ACME CORP., Respondent. | Case No. 24EX000001 |" in head
    assert "| | **CLAIMANT'S RESPONSES TO RESPONDENT'S FIRST SET OF FORM INTERROGATORIES** |" in head
    assert "" not in head[:3] and head[2] == "Attorneys for Claimant JANE DOE"  # the dropped lines leave no gap


def test_a_missing_case_number_prints_the_not_in_record_marker():
    cap = {"fields": {k: v for k, v in CAP["fields"].items() if k != "case_number"}}
    tpl = response_head.template(SKELETON)
    assert tpl is not None
    head = response_head.render(tpl, response_head.values(_served(), cap, BLOCK, response_title.title_form(SKELETON)))
    assert f"| JANE DOE, Plaintiff, v. ACME CORP., Defendant. | Case No. {response_head.CASE_MISSING} |" in head


def test_a_form_set_on_the_forms_shell_gets_the_one_head_from_the_response_skeleton():
    shell = [
        "Example Firm Attorney, Esq. (SBN 000001)",
        "EXAMPLE FIRM LLP",
        "",
        "Attorneys for Plaintiff {{ATTORNEY: plaintiff's name as captioned}}",
        "",
        "SUPERIOR COURT OF THE STATE OF CALIFORNIA",
        "",
        "COUNTY OF EXAMPLE",
        "",
        "| | |",
        "| --- | --- |",
        "| {{ATTORNEY: plaintiff(s) exactly as captioned}}, Plaintiff(s), v. {{ATTORNEY: defendant(s)}}, Defendants. "
        "| Case No. 24EX000001 |",
        "| | **{{ATTORNEY: title matching the served set}}** |",
        "",
        "| | |",
        "| --- | --- |",
        "| PROPOUNDING PARTY: | {{ATTORNEY: propounding party as the served set states it}} |",
        "| RESPONDING PARTY: | {{ATTORNEY: responding party as the served set states it}} |",
        "| SET NO.: | {{ATTORNEY: set number as the served set states it}} |",
        "",
        "# PRELIMINARY STATEMENT",
        "",
        "Responding party has not completed its investigation.",
        "",
        "# RESPONSES",
        "",
        "**FORM INTERROGATORY NO. 1.1:**",
        "",
    ]
    out = _impose(_served(), *shell)
    assert out == _expect(H(), *shell[20:])
    assert "{{ATTORNEY" not in out and out.count("Attorneys for") == 1


def test_an_all_capitals_line_below_the_last_head_line_stays_as_the_body():
    out = _impose(
        _served(),
        "| | |",
        "| --- | --- |",
        "| JANE DOE, Plaintiff, v. ACME CORP., Defendant. | Case No. 1 |",
        "",
        "THE PARTIES MET AND CONFERRED.",
        "",
        *BODY,
    )
    assert out == _expect(H(), "THE PARTIES MET AND CONFERRED.", "", *BODY)


def test_no_body_line_below_the_head_is_ever_discarded():
    """Review 2026-12-03: the head ran to the last all-capitals line above the
    first heading, so a preamble and a section heading the model wrote in bold
    capitals went with it, and a table after the preamble took the preamble."""
    row = "| JANE DOE, Plaintiff, v. ACME CORP., Defendant. | Case No. 24EX000001 |"
    pre = "Plaintiff JANE DOE responds to the interrogatories as follows:"
    body = [pre, "", "**GENERAL OBJECTIONS**", "", "Plaintiff objects to every definition.", "",
            "| Term | Meaning |", "| --- | --- |", "| YOU | Plaintiff |", "", *BODY]  # fmt: skip
    for tail in (body, body[2:], body[6:]):
        out = _impose(_served(), *CAPTION_TOP, row, "", "**PLAINTIFF'S RESPONSES, SET ONE**", *ID_ROWS, *tail)
        assert out == _expect(H(), *tail)


def test_a_draft_with_no_heading_or_label_loses_only_its_head_structure():
    out = _impose(
        _served(),
        "| | |",
        "| --- | --- |",
        "| JANE DOE, Plaintiff, v. ACME CORP., Defendant. | Case No. 1 |",
        "",
        "Responding party answers as follows.",
    )
    assert out == _expect(H(), "Responding party answers as follows.")


def test_the_drafter_is_shown_the_skeleton_without_its_head_but_with_its_own_instructions():
    owned = _owned(_served())
    shown = response_owned.compose_skeleton(owned, SKELETON, None)
    assert "{{FILL: HEAD" not in shown and "filed form" not in shown and "| SET NO.:" not in shown
    assert "SKELETON: an invented firm's responses" in shown and "GUIDANCE: the caption" not in shown
    assert response_head.COMPOSE_NOTE in shown and shown.endswith("# RESPONSES\n")
    assert "# PRELIMINARY STATEMENT\n\n{{FILL: the preliminary statement | the firm's form}}" in shown


def test_an_unknown_marker_in_the_head_leaves_the_firm_with_no_head_form():
    assert response_head.template(SKELETON) is not None
    assert response_head.template(SKELETON.replace(_slot("county"), _slot("judge"))) is None
    assert response_head.template(SKELETON.replace(_slot("county"), "{{ATTORNEY: the county}}")) is None
    no_slots = "\n".join(ln for ln in SKELETON.splitlines() if "HEAD" not in ln)
    assert response_head.template(no_slots) is None  # a title form alone is not a head form


def test_the_audit_never_reads_the_rendered_head_but_reads_a_kept_preamble():
    pre = "Plaintiff JANE DOE provides the following responses, as follows:"
    owned = _owned(_served())
    out, _ = owned.impose(_doc("| JANE DOE, Plaintiff, v. ACME CORP., Defendant. | Case No. 1 |", "", pre, "", *BODY))
    view = owned.audit_view(out)
    assert "Sample Law Group" not in view and "PROPOUNDING PARTY" not in view
    assert pre in view and "Responding party has not completed its investigation." in view


def test_a_repair_that_rewrites_the_head_gets_codes_head_back():
    owned = _owned(_served())
    before, _ = owned.impose(_doc(*BODY))
    after = before.replace("ACME CORP., Defendant.", "ACME CORPORATION, Defendant, and Hon. Pat Example.")
    assert owned.transplant(before, after) == before


@pytest.mark.parametrize("served_last", [False, True])
def test_identification_lines_written_as_prose_go_with_the_head(served_last):
    row = "| JANE DOE, Plaintiff, v. ACME CORP., Defendant. | Case No. 24EX000001 |"
    ids = ["PROPOUNDING PARTY: Defendant", "RESPONDING PARTY: Plaintiff", "SET NO.: One"]
    ids = [*ids, "Date served: a date"] if served_last else ["Date served: a date", *ids]
    out = _impose(_served(), "| | |", "| --- | --- |", row, "", *ids, "", *BODY)
    assert out == _expect(H(), *BODY) and out.count("PROPOUNDING PARTY:") == 1


def test_a_form_whose_last_head_line_is_mixed_case_still_re_runs_byte_identical():
    """The head code renders always strips whole on a re-run, even when the
    firm's form ends in a line that is not head structure on its own."""
    last = f"| SET NO.: | {_slot('set_number')} |"
    skeleton = SKELETON.replace(last, last + "\n\nDept. 5, the Hon. Pat Example")
    owned = _owned(_served(), skeleton=skeleton)
    assert owned.head is not None and owned.head[-1] == "Dept. 5, the Hon. Pat Example"
    once, _ = owned.impose(_doc(*BODY))
    twice, _ = owned.impose(once)
    assert twice == once and once.count("Dept. 5") == 1


@pytest.mark.parametrize(
    ("kind", "body"),
    [
        ("special_interrogatories", ["Plaintiff responds to the interrogatories as follows.", "",
                                     "**INTERROGATORY NO. 1:**", "State your name.", "",
                                     "**RESPONSE TO INTERROGATORY NO. 1:**", "Alpha Example.", "",
                                     "Dated: a date", "", "JANE ROE", "Attorneys for Plaintiff ALPHA"]),
        ("requests_for_admission", ["**REQUEST NO. 1:**", "Admit X.", "", "**RESPONSE TO REQUEST NO. 1:**",
                                    "Admit.", "", "JANE ROE"]),
        ("form_interrogatories", ["Answers.", "", "1.1 State the name of each person.", "RESPONSE: Jane", "",
                                  "2.1 State your name.", "RESPONSE: ALPHA"]),
        ("requests_for_production", ["**PRELIMINARY STATEMENT**", "", "Responding party has not finished.", "",
                                     "**GENERAL OBJECTIONS**", "", "1. Responding party objects to each request.",
                                     "", "**REQUEST FOR PRODUCTION NO. 1:**", "All docs."]),
        ("requests_for_production", ["Plaintiff responds:", "", "PLAINTIFF OBJECTS TO EACH REQUEST AS OVERBROAD.",
                                     "", "**REQUEST FOR PRODUCTION NO. 1:**", "All docs."]),
        ("requests_for_production", ["Intro statement mixed case.", "",
                                     "Attorneys for Defendant have agreed to meet and confer.", "",
                                     "**REQUEST FOR PRODUCTION NO. 1:**", "x"]),
        ("requests_for_production", ["Definitions follow.", "", "| Term | Meaning |", "| YOU | plaintiff |", "",
                                     "**REQUEST FOR PRODUCTION NO. 1:**", "x"]),
    ],
)  # fmt: skip
def test_strip_keeps_every_body_line_whatever_the_labels(kind, body):
    """Review 2026-12-03 (seven shapes): a body whose labels the set's pattern
    does not match, a closing "Attorneys for" line, capitals, a mixed-case
    "Attorneys for" sentence and a body table each took body lines with the head."""
    head = [
        "JANE ROE (SBN 1)",
        "Attorneys for Plaintiff ALPHA",
        "",
        "| A v. B | Case No. 1 |",
        "| SET NO.: | One |",
        "",
    ]
    owned = response_owned.Owned(_served(kind))
    gone, rest = response_head.strip([*head, *body], owned._req())
    assert gone == head[:-1] and rest == ["", *body]
