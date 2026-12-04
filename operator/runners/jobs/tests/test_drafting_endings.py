"""Every drafting reason code has an ending (owner, how it ends, resumable, what
the firm is told) and a row in the hourly triage, and the two agree.

FALSIFIER: add a code to ``outcome.REASON_CODES`` without a row in
``drafting/endings.py`` or ``bin/lib/work_health_drafting.py`` and this fails.
"""

from __future__ import annotations

import pytest

from bin.lib import work_health_drafting as triage
from jobs.drafting import endings, outcome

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
    assert endings.SILENT_DELIVERED == {"exhibit_hold"}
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
    returns None for it; each of the four defects leads the reason and is named."""
    from jobs.drafting.rulebook import left_notes

    assert [c for c, cls in triage.TRIAGE.items() if cls == "notes_only"] == ["rule_left"]
    rows = [("unit 00", "3", left_notes.SHARED, "rule:r1")]
    reason = left_notes.reason(rows, None)
    assert reason is not None and reason.startswith("rule_left: ")
    assert triage.noted("drafting", reason) is None
    for code in left_notes.DEFECTS:
        reason = left_notes.reason([*rows, ("unit 01", "", code, "rule:r2")], "exhibit_unresolved: invented")
        assert reason is not None and reason.startswith(f"{code}: ") and "exhibit_unresolved" in reason
        assert triage.noted("drafting", reason) == triage.CODE_STEPS[code]
    # email- and letter-sourced rows are never the firm rule's: they keep their hold, not this reason
    assert left_notes.reason([("unit 00", "3", "phrase_missing", "email")], None) is None
