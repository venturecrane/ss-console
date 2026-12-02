"""The intake's ``firm_retire`` scope: root re-checks a retire before it writes (2026-12-02).

The end-to-end proof (broker verb, this intake, the real applier, the store read
back) is ``operator/workspace_broker/tests/test_rule_retire_by_smd.py``. Here:
the root's own refusals, so the broker's word alone never deletes a rule.
Every value is invented.
"""

from __future__ import annotations

import pytest

from establish_intake import retire
from establish_intake.intake import _ADJUSTMENT_ID, _SAFE_SEGMENT

KEEP, GONE, OTHER = "a1a1a1a1", "b2b2b2b2", "c3c3c3c3"


def _adj(rule_id: str, **reach) -> dict:
    return {"id": rule_id, "text": f"Rule {rule_id}.", "doc_kinds": ["discovery_response"], **reach}


def test_the_duplicate_leaves_and_every_other_rule_stays_as_it_was() -> None:
    keep, gone, other = _adj(KEEP), _adj(GONE, set_types=["form_interrogatories"]), _adj(OTHER)
    kept, notes = retire.drop([keep, gone, other], GONE, KEEP)
    assert kept == [keep, other] and notes == []
    assert kept[0] is keep  # the survivor is not rewritten


def test_a_duplicate_already_gone_changes_nothing_and_says_so() -> None:
    kept, notes = retire.drop([_adj(KEEP)], GONE, KEEP)
    assert kept == [_adj(KEEP)] and "already gone" in notes[0]


@pytest.mark.parametrize(
    ("keep", "gone"),
    [
        ({"doc_kinds": ["memo"]}, {}),
        ({"set_types": ["form_interrogatories"]}, {}),
        ({"set_types": ["form_interrogatories"]}, {"set_types": ["requests_for_production"]}),
        ({"attorney": "Dana Whitlock"}, {}),
        ({"reader": "court"}, {"reader": "opposing_counsel"}),
        ({"doc_kinds": []}, {}),
    ],
)
def test_a_narrower_survivor_refuses_the_whole_run(keep: dict, gone: dict) -> None:
    kept, notes = retire.drop([_adj(KEEP, **keep), _adj(GONE, **gone)], GONE, KEEP)
    assert kept is None and notes


def test_a_survivor_the_property_does_not_hold_refuses() -> None:
    kept, notes = retire.drop([_adj(GONE)], GONE, KEEP)
    assert kept is None and f"rule {KEEP}" in notes[0]


@pytest.mark.parametrize(
    ("retire_field", "why"),
    [
        ({"id": KEEP, "duplicate_of": KEEP}, "itself"),
        ({"id": "not-an-id"}, "rule ids"),
        ({"retired_by": " "}, "retired_by"),
    ],
)
def test_a_malformed_submission_is_refused(retire_field: dict, why: str) -> None:
    body = {
        "id": GONE,
        "duplicate_of": KEEP,
        "retired_by": "captain@smd.example",
        "at": "2026-12-02T00:00:00Z",
    }
    sub = {"output_class": "work_product", "property": "voice", "retire": {**body, **retire_field}}
    plan, problems = retire.check(sub, _ADJUSTMENT_ID, _SAFE_SEGMENT)
    assert plan is None and any(why in p for p in problems), problems


def test_a_retire_runs_without_compilers() -> None:
    from establish_intake.intake import GATE_FREE_SCOPES

    assert retire.SCOPE in GATE_FREE_SCOPES
