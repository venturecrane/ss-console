"""The form interrogatory answer path: the firm's policy, one call per section,
verified cites, code-filled numbers, markers, and the paper.
Every name, file, figure and sentence here is invented."""

from __future__ import annotations

from typing import Any

from tasks.drafting.forms import policy

NO_INFO = "Responding party does not know at this time and will supplement this response."

POLICY: dict[str, Any] = {
    "sentences": {"none": "No.", "no_information": NO_INFO, "not_applicable": "Not applicable."},
    "per_number": {},
    "responding_role": "plaintiff",
    "not_applicable_numbers": {"plaintiff": ["2.9"]},
    "client_confirm_numbers": ["2.3"],
    "no_admissions_17_1": "No requests for admission were served with these interrogatories.",
    "preamble": ["Responding party answers the checked interrogatories as follows."],
    "closing": ["Responding party reserves the right to supplement these responses."],
    "label": "FORM INTERROGATORY NO. {n}:",
    "response_label": "RESPONSE TO FORM INTERROGATORY NO. {n}:",
    "client_marker": "confirm with the client",
    "skeleton": "drafting/form-shell.md",
    "rules": {"apply": ["r-plain"], "not_for_form_sets": ["r-compilation"]},
}


def test_policy_section_is_required_and_closed() -> None:
    assert policy.validate(POLICY) == []
    bad = {k: v for k, v in POLICY.items() if k != "no_admissions_17_1"}
    assert any("no_admissions_17_1: required" in p for p in policy.validate(bad))
    bad = {**POLICY, "client_confirm_numbers": ["99.9"], "extra": 1}
    problems = policy.validate(bad)
    assert any("extra: unknown key" in p for p in problems)
    bad = {**POLICY, "rules": {"apply": ["r1"], "not_for_form_sets": ["r1"]}}
    assert any("both to apply and not to" in p for p in policy.validate(bad))
    bad = {**POLICY, "sentences": {"none": "No."}}
    assert policy.validate(bad)
