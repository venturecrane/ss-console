"""A defect the $0 proof run on a preserved real task found in the evidence
path (2026-11-04), pinned by a test that fails on the code before the fix:
an excerpt on several other pages was pinned to the lowest of them. Synthetic
data only.
"""

from __future__ import annotations

import pytest

from evidence_testkit import CHECKER
from tasks.drafting.evidence import verify
from tasks.drafting.evidence.shapes import Candidate, DocPages


@pytest.fixture(autouse=True)
def _gate_checker(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SMD_DRAFTING_GATE_CHECK", str(CHECKER))


def test_an_excerpt_on_several_other_pages_is_ambiguous_and_rejected_never_pinned_low():
    words = "the patient reported neck pain radiating to the shoulder"
    doc = DocPages("Chart", {1: "Intake form.", 3: f"Visit one: {words}.", 7: f"Visit two: {words}."})
    [f] = list(verify.verify([Candidate("Chart", 1, "fact", words, "neck pain")], {"Chart": doc}))
    assert f.status == "rejected" and "ambiguous" in f.note
    one = DocPages("Chart", {1: "Intake form.", 7: f"Visit two: {words}."})
    [g] = list(verify.verify([Candidate("Chart", 1, "fact", words, "neck pain")], {"Chart": one}))
    assert g.status == "relocated" and g.page == 7
    on_cited = DocPages("Chart", {1: f"Intake: {words}.", 7: f"Visit two: {words}."})
    [h] = list(verify.verify([Candidate("Chart", 1, "fact", words, "neck pain")], {"Chart": on_cited}))
    assert h.status == "ok" and h.page == 1
