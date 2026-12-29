"""The form interrogatory answer path: the firm's policy, one call per section,
verified cites, code-filled numbers, markers, and the paper.
Every name, file, figure and sentence here is invented."""

from __future__ import annotations

import json
from typing import Any

import pytest
from tasks.drafting.evidence.shapes import DocPages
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

PAGES = {
    1: "Example Clinic, 100 Sample Way, saw the patient for a neck exam on March 3, 2025.",
    2: "Sample Imaging, 22 Test Road, took an MRI of the neck on April 9, 2025. Charges $1,250.00.",
    3: "Demo Physical Therapy, 5 Placeholder Lane, gave twelve therapy visits in May 2025.",
    4: "The patient was born on June 1, 1980 in Exampletown.",
}
CORPUS = {"records-a.pdf": DocPages("records-a.pdf", PAGES)}


class Door:
    """A fake doorway: fixed replies in order, every call recorded."""

    def __init__(self, *replies: Any) -> None:
        self.replies = list(replies)
        self.calls: list[dict[str, Any]] = []

    def call(self, stage: str, **kw: Any) -> Any:
        self.calls.append({"stage": stage, **kw})
        reply = self.replies.pop(0)

        class R:
            text = reply if isinstance(reply, str) else json.dumps(reply)

        return R()


def _cite(page: int, excerpt: str) -> dict[str, Any]:
    return {"file": "records-a.pdf", "page": page, "excerpt": excerpt}


def _v(text: str, page: int, excerpt: str) -> dict[str, Any]:
    return {"text": text, "cites": [_cite(page, excerpt)]}


def test_policy_section_is_required_and_closed() -> None:
    assert policy.validate(POLICY) == []
    with pytest.raises(policy.PolicyMissing, match="not authored"):
        policy.load_policy({})
    bad = {k: v for k, v in POLICY.items() if k != "no_admissions_17_1"}
    assert any("no_admissions_17_1: required" in p for p in policy.validate(bad))
    bad = {**POLICY, "client_confirm_numbers": ["99.9"], "extra": 1}
    problems = policy.validate(bad)
    assert any("extra: unknown key" in p for p in problems)
    bad = {**POLICY, "rules": {"apply": ["r1"], "not_for_form_sets": ["r1"]}}
    assert any("both to apply and not to" in p for p in policy.validate(bad))
    bad = {**POLICY, "sentences": {"none": "No."}}
    assert policy.validate(bad)
