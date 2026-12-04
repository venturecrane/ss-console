"""Every drafting reason code has an ending (owner, how it ends, resumable, what
the firm is told) and a row in the hourly triage, and the two agree.

FALSIFIER: add a code to ``outcome.REASON_CODES`` without a row in
``drafting/endings.py`` or ``bin/lib/work_health_drafting.py`` and this fails.
"""

from __future__ import annotations

import pytest

from bin.lib import work_health_drafting as triage
from jobs.drafting import endings, outcome
from jobs.drafting.rulebook import left_notes

#: The triage classes an ending allows.
_ALLOWED = {
    ("firm", ("held",)): {"firm_told"},
    ("smd", ("held", "failed")): {"smd_check"},
    ("smd", ("held",)): {"smd_request"},
    # ``notes_only``: a firm rule left and nothing worse, named in the notes, never paging (rule keeper R1).
    ("smd", ("delivered",)): {"smd_noted", "notes_only"},
    ("firm", ("delivered",)): {"firm_told"},
}


def test_the_endings_table_covers_every_reason_code_and_nothing_else():
    assert endings.problems() == []


def test_only_a_held_exhibit_set_is_delivered_with_no_notes_line(monkeypatch):
    """Review r32: the exhibit hold is SMD's and tells the firm nothing new; any
    other delivered ending without a notes line is still a fault."""
    # rule keeper R1 (review F6): a firm rule left is named by the stage's own per-rule line, no table line
    assert endings.SILENT_DELIVERED == {"exhibit_hold", "rule_left", *left_notes.DEFECTS}
    monkeypatch.setitem(endings.ENDINGS, "phrase_missing", endings.Ending("smd", ("delivered",), False, "none"))
    assert "phrase_missing: a delivered ending needs a notes line" in endings.problems()


@pytest.mark.parametrize("code", outcome.REASON_CODES)
def test_every_reason_code_has_a_triage_row_that_agrees_with_its_ending(code):
    e = endings.ending(code)
    cls = triage.TRIAGE.get(code)
    assert cls in triage.STEPS, f"{code}: no triage row"
    if e.ends == ("failed",):
        # By hand needs no resume: a stop that would only stop again is finished by hand too.
        allowed = {"smd_resume", "smd_hand"} if e.resumable else {"smd_fix", "smd_hand"}
        if code.startswith("finisher_"):  # the finisher's own, each its own line (finisher/flight.py)
            allowed = {code}
    else:
        allowed = _ALLOWED[(e.owner, e.ends)]
    assert cls in allowed, (code, e, cls)


def test_the_triage_table_names_no_code_the_runner_does_not_write():
    assert set(triage.TRIAGE) == set(outcome.REASON_CODES)


def test_the_new_discovery_codes_are_reason_codes_with_their_owners():
    owners = {
        c: endings.ending(c).owner for c in ("rule_unchecked", "rule_unmet", "index_unpaired", "challenge_unread")
    }
    assert owners == dict.fromkeys(owners, "smd")
    assert endings.ending("prior_draft_routed").owner == "firm"
    for code in ("rule_unmet", "phrase_missing", "prior_draft_routed"):
        assert outcome.REASON.match(f"{code}: an invented sentence")


def test_a_rule_unmet_stop_is_finished_by_hand_never_resumed():
    """Re-review of #4348 (2026-12-03): the stop is deterministic (same document,
    cached rule read and grid), so a resume stops the same way again."""
    e = endings.ending("rule_unmet")
    assert (e.owner, e.ends, e.resumable, e.message) == ("smd", ("failed",), False, "none")
    assert triage.TRIAGE["rule_unmet"] == "smd_hand"
    line = triage.next_step("drafting", "rule_unmet") or ""
    assert "by hand" in line and "refused-" in line


def test_a_delivered_ending_says_its_line_with_the_item_filled():
    line = endings.FIRM_MESSAGES[endings.ending("phrase_missing").message].format(item="Response No. 7")
    assert line.startswith("Response No. 7: left as drafted")


def test_triage_falls_back_for_another_lane_or_an_unknown_code():
    assert triage.next_step("chronology", "rule_unmet") is None
    assert triage.next_step("drafting", "not_a_code") is None
    assert triage.next_step("drafting", None) is None
    assert triage.next_step("drafting", "served_amended") == triage.STEPS["smd_hand"]


def test_a_firm_rule_left_never_pages_smd_and_a_fault_of_ours_does():
    """Rule keeper R1: ``rule_left`` is the only notes-only code, and ``noted``
    returns None for it; each of the four defects follows the lane's own reason
    and both are named (review R1-3)."""
    assert [c for c, cls in triage.TRIAGE.items() if cls == "notes_only"] == ["rule_left"]
    rows = [("unit 00", "3", left_notes.SHARED, "rule:r1")]
    reason = left_notes.reason(rows, None)
    assert reason is not None and reason.startswith("rule_left: ")
    assert triage.noted("drafting", reason) is None
    for code in left_notes.DEFECTS:
        reason = left_notes.reason([*rows, ("unit 01", "", code, "rule:r2")], "exhibit_unresolved: invented")
        assert reason is not None and reason.startswith("exhibit_unresolved: ") and f"; {code}: " in reason
        assert triage.noted("drafting", reason) == f"{triage.STEPS['smd_noted']} Also: {triage.CODE_STEPS[code]}"
    # email- and letter-sourced rows are never the firm rule's: they keep their hold, not this reason
    assert left_notes.reason([("unit 00", "3", "phrase_missing", "email")], None) is None


def test_an_exhibit_hold_and_a_rule_conflict_are_both_named_past_the_cut():
    """Review R1-3: a defect code put first hid the exhibit hold's line (its
    code is what tells SMD to build the exhibits). The hold stays first, the
    mark is codes and counts only, the whole fits 480, and the hourly line
    names both."""
    rows = [("unit 00", str(n), left_notes.UNMET_CONFLICT, "rule:r1") for n in range(1, 40)]
    other = "exhibit_hold: " + "the exhibits for invented responses were not built " * 10
    reason = left_notes.reason(rows, other)
    assert reason is not None and len(reason) <= left_notes.LIMIT and reason.startswith("exhibit_hold: ")
    assert reason.endswith("; rule_unmet_conflict: rule_unmet_conflict 39")
    step = triage.noted("drafting", reason)
    assert step is not None and triage.CODE_STEPS["exhibit_hold"] in step
    assert triage.CODE_STEPS["rule_unmet_conflict"] in step


#: A revision's own reason as long as eight responses left make it (review R2-A: 415 characters).
ITEM_LEFT = "revise_item_left: 3 change(s) the request asks are left for SMD: " + "; ".join(
    f"responses {i} (no standard change writes it)" for i in range(1, 9)
)


@pytest.mark.parametrize("other", [None, "prior_draft_routed: invented set already drafted on the matter", ITEM_LEFT])
@pytest.mark.parametrize("hold", [None, "exhibit_hold: " + "invented " * 80])
def test_with_no_firm_rule_left_the_reason_is_todays_byte_for_byte(hold, other):
    """Review R2-A: every delivery runs through the composition, and cutting
    ``other`` to 200 with no rule left lost the response numbers SMD needs. No
    firm row (none, or only the request's and a letter's): today's reason."""
    today = "; ".join(x for x in (hold, other) if x) or None
    for rows in ([], [("unit 00", "3", "phrase_missing", "email")]):
        assert left_notes.compose(rows, hold, other) == today
        assert left_notes.reason(rows, other) == other
    assert len(ITEM_LEFT) == 415


def test_an_exhibit_hold_a_served_prior_and_a_rule_mark_keep_every_code_inside_480(tmp_path):
    """Review R2-B, N4: the delivered reason as ``run.py`` composes it. The hold's
    free text is cut so the whole stays within 480, and the triage still reads
    all three codes after the 480 cut."""
    from jobs.drafting import exhibit_stage

    exhibit_stage.hold(tmp_path, "invented " * 80, log=lambda _m: None)
    prior = "prior_draft_routed: " + "; ".join(f"Invented Set {n}" for n in range(1, 40)) + " already drafted"
    rows = [("unit 00", str(n), left_notes.UNMET_CONFLICT, "rule:r1") for n in range(1, 9)]
    reason = left_notes.compose(rows, exhibit_stage.held(tmp_path), prior)
    assert reason is not None and len(reason) <= left_notes.LIMIT
    assert triage.carried("drafting", reason[:480]) == "exhibit_hold prior_draft_routed rule_unmet_conflict"
    step = triage.noted("drafting", triage.carried("drafting", reason[:480]))
    assert step == f"{triage.CODE_STEPS['exhibit_hold']} Also: {triage.CODE_STEPS['rule_unmet_conflict']}"
