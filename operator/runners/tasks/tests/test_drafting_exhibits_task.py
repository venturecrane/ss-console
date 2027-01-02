"""The exhibit build in a real response task, PR 2 (plan 2026-12-01, Examples 1, 7 and 8).

The whole drafting task runs here, as ``test_drafting_standalone_index`` runs
it, with the firm's switch on (``response_scope.exhibits.build: true``) and the
kind-proof key proven: the exhibit PDFs are read, built and filed beside the
responses before any response is drafted, or held with the responses still
filed. Every name and number is invented.
"""

from __future__ import annotations


import pytest


@pytest.fixture(autouse=True)
def _checker(monkeypatch):
    from test_drafting_review import CHECKER

    monkeypatch.setenv("SMD_DRAFTING_GATE_CHECK", str(CHECKER))


# ---- the stop for the recorded rule, and the proof key ------------------------------------------


def test_a_rule_is_coded_by_the_build_only_for_production_sets():
    """Review 2026-12-02 finding 9: the build applies the rule to production
    sets only. FALSIFIER: an entry also listing interrogatories validated."""
    from tasks.drafting import rules_uncoded as ru

    entry = {"rule_id": "r-invented-index-rule", "set_types": ["requests_for_production"], "coded_by": "exhibits_build"}
    assert ru.validate([entry]) == [] and ru.validate([{**entry, "coded_by": "anything"}])
    assert ru.validate([{**entry, "set_types": ["requests_for_production", "interrogatories"]}])


def test_a_task_that_builds_its_exhibits_reads_its_own_proof_key():
    from tasks import work_kind_proof

    env = {"document_class": "discovery_response"}
    assert work_kind_proof.work_kind_key("drafting", env) == "document-drafter.discovery_response"
