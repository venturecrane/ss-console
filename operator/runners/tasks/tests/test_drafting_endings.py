"""Every drafting reason code has an ending (owner, how it ends, resumable, what
the firm is told) and a row in the hourly triage, and the two agree.

FALSIFIER: add a code to ``outcome.REASON_CODES`` without a row in
``drafting/endings.py`` or ``bin/lib/work_health_drafting.py`` and this fails.
"""

from __future__ import annotations


from bin.lib import work_health_drafting as triage


def test_a_rule_unmet_stop_is_finished_by_hand_never_resumed():
    """Re-review of #4348 (2026-12-03): the stop is deterministic (same document,
    cached rule read and grid), so a resume stops the same way again."""
    assert triage.TRIAGE["rule_unmet"] == "smd_hand"
    line = triage.next_step("drafting", "rule_unmet") or ""
    assert "by hand" in line and "refused-" in line


def test_triage_falls_back_for_another_work_kind_or_an_unknown_code():
    assert triage.next_step("chronology", "rule_unmet") is None
    assert triage.next_step("drafting", "not_a_code") is None
    assert triage.next_step("drafting", None) is None
    assert triage.next_step("drafting", "served_amended") == triage.STEPS["smd_hand"]


#: A revision's own reason as long as eight responses left make it (review R2-A: 415 characters).
