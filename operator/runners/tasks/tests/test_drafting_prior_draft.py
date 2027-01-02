"""A1 (2026-11-23): a response task on a matter where an earlier Operator task already
delivered the draft of one of its served sets. That set is named with its draft
and that task, never drafted again; the other sets are drafted; the reply names
the draft in the endings table's words, and nothing is owed on it. Every name
and number is invented.

The broker's half (a change in reply reaches the draft) is in
``workspace_broker/tests/test_drafting_prior_draft_route.py``.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tasks.drafting import served
from tasks.drafting.outcome import DraftingFailed

PRIOR = "Discovery Responses - Responses to Special Interrogatories, Set One - 100001 - 11-01-26.docx"
TASK = "01PRIORJOB"


def _set(kind: str, *, prior: str = "", drafted_by: str = "operator") -> served.ServedSet:
    label = served.SET_TYPES[kind][1]
    text = "\n".join(f"{label} NO. {i}: Example request {i}." for i in (1, 2))
    return served.ServedSet(kind, 1, "Defendant Delta Example", "Plaintiff Gamma Example", 2, text, drafted_by,
                            prior_draft=prior, prior_task=TASK if prior else "")  # fmt: skip


def test_served_json_round_trips_the_prior_draft_and_omits_it_when_empty(tmp_path: Path):
    sets = [_set("special_interrogatories", prior=PRIOR), _set("requests_for_production")]
    raw = json.loads(served.to_file(sets))["sets"]
    assert raw[0]["prior_task"] == TASK and "prior_draft" not in raw[1] and "prior_task" not in raw[1]
    got = served.parse(served.to_file(sets).encode(), tmp_path)
    assert [(s.prior_draft, s.prior_task) for s in got] == [(PRIOR, TASK), ("", "")]


def test_the_reply_names_the_draft_already_on_the_matter():
    line = served.prior_line("Responses to Special Interrogatories, Set One", PRIOR)
    assert line.startswith("Responses to Special Interrogatories, Set One") and f'"{PRIOR}"' in line


def test_a_hand_file_naming_every_operator_set_as_drafted_is_invalid(tmp_path: Path):
    with pytest.raises(DraftingFailed, match="^served_invalid: .*prior_draft"):
        served.parse(served.to_file([_set("special_interrogatories", prior=PRIOR)]).encode(), tmp_path)


def test_a_prior_draft_without_its_task_is_invalid(tmp_path: Path):
    raw = json.loads(served.to_file([_set("special_interrogatories"), _set("requests_for_production")]))
    raw["sets"][0]["prior_draft"] = PRIOR
    with pytest.raises(DraftingFailed, match="go together"):
        served.parse(json.dumps(raw).encode(), tmp_path)
