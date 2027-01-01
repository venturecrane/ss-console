"""The exhibit build in a real response task, PR 2 (plan 2026-12-01, Examples 1, 7 and 8).

The whole drafting task runs here, as ``test_drafting_standalone_index`` runs
it, with the firm's switch on (``response_scope.exhibits.build: true``) and the
kind-proof key proven: the exhibit PDFs are read, built and filed beside the
responses before any response is drafted, or held with the responses still
filed. Every name and number is invented.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from tasks.drafting import exhibit_stage

TABLE = {
    "letters": [
        {"letter": "A", "title": "Medical Records", "categories": ["medical_records"]},
        {"letter": "B", "title": "Medical Bills", "categories": ["billing"]},
    ],
    "build": True,
}


@pytest.fixture(autouse=True)
def _checker(monkeypatch):
    from test_drafting_review import CHECKER

    monkeypatch.setenv("SMD_DRAFTING_GATE_CHECK", str(CHECKER))


@pytest.fixture(autouse=True)
def _proven(monkeypatch):
    """The seat's kind-proof key, proven (``exhibit_stage.KEY``)."""
    monkeypatch.setattr(exhibit_stage, "proven", lambda run_dir=None: True)


# ---- Example 1 --------------------------------------------------------------------------------------


# ---- Example 7 --------------------------------------------------------------------------------------


# ---- Example 8 --------------------------------------------------------------------------------------


# ---- the stop for the recorded rule, and the proof key ------------------------------------------


def _rule_run(tmp_path: Path, firm_data: dict[str, Any], frozen: list[str]) -> Any:
    from types import SimpleNamespace

    (tmp_path / "wording-rules.json").write_text(json.dumps({"rules": [{"rule_id": r} for r in frozen]}))
    return SimpleNamespace(firm=SimpleNamespace(data=firm_data), data=tmp_path,
                           units=lambda: [SimpleNamespace(variant="requests_for_production")])  # fmt: skip


def test_the_exhibits_rule_marked_coded_by_the_build_stops_nothing_while_the_build_is_on(tmp_path, monkeypatch):
    """``coded_by: exhibits_build`` lifts the stop only while the switch is on and
    the key proven; with either off, or the entry unmarked, the task stops before spend."""
    from tasks.drafting import outcome, rules_uncoded as ru

    rid = "r-invented-index-rule"
    entry = {"rule_id": rid, "set_types": ["requests_for_production"], "coded_by": "exhibits_build"}
    assert ru.validate([entry]) == [] and ru.validate([{**entry, "coded_by": "anything"}])
    on = {"rules_without_code": [entry], "response_scope": {"exhibits": copy.deepcopy(TABLE)}}
    ru.before_spend(_rule_run(tmp_path, on, [rid]))  # no stop
    off = copy.deepcopy(on)
    off["response_scope"]["exhibits"]["build"] = False
    plain = {**on, "rules_without_code": [{k: v for k, v in entry.items() if k != "coded_by"}]}
    for body in (off, plain):
        with pytest.raises(outcome.DraftingFailed, match="^rule_uncoded: "):
            ru.before_spend(_rule_run(tmp_path, body, [rid]))
    monkeypatch.setattr(exhibit_stage, "proven", lambda run_dir=None: False)
    with pytest.raises(outcome.DraftingFailed, match="^rule_uncoded: "):
        ru.before_spend(_rule_run(tmp_path, on, [rid]))


def test_coded_by_the_build_lifts_no_stop_for_a_set_the_build_does_not_cover(tmp_path):
    """Review 2026-12-02 finding 9: the build applies the rule to production
    sets only. FALSIFIER: an entry also listing interrogatories validated and
    lifted the stop for an interrogatory task where nothing applies the rule."""
    from tasks.drafting import outcome, rules_uncoded as ru

    rid = "r-invented-index-rule"
    wide = {"rule_id": rid, "set_types": ["requests_for_production", "interrogatories"], "coded_by": "exhibits_build"}
    assert ru.validate([wide])
    body = {"rules_without_code": [wide], "response_scope": {"exhibits": copy.deepcopy(TABLE)}}
    from types import SimpleNamespace

    run = _rule_run(tmp_path, body, [rid])
    run.units = lambda: [SimpleNamespace(variant="interrogatories")]
    with pytest.raises(outcome.DraftingFailed, match="^rule_uncoded: "):
        ru.before_spend(run)


def test_a_task_that_builds_its_exhibits_reads_its_own_proof_key():
    from tasks import work_kind_proof

    env = {"document_class": "discovery_response"}
    assert work_kind_proof.work_kind_key("drafting", {**env, "exhibits": True}) == exhibit_stage.KEY
    assert work_kind_proof.work_kind_key("drafting", env) == "document-drafter.discovery_response"


# ---- an exhibit named and not delivered --------------------------------------------------------------
