"""A firm rule's reach is carried from the proposal row to the committed adjustment.

The seat decides which kinds and which attorney a rule covers (overlay
``shared/rule_reach.py``); the broker checks the shape and carries the two fields
unchanged, so what the person confirmed is what installs (rule_reach.py here).
Names are made up.
"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_rule_proposals import _broker, _confirm, _propose, _submission

from core.knowledge_base import rule_reach_said
from workspace_broker import msgraph_lookup, smd_owed
from workspace_broker.establishment import EstablishmentValidationError

KINDS = ["mediation_brief", "memo"]


def _subject(**reach):
    return {"output_class": "work_product", "property": "voice", **reach}


def test_the_reach_rides_from_the_row_to_the_adjustment(tmp_path):
    broker = _broker(tmp_path)
    proposed = _propose(broker, subject=_subject(doc_kinds=KINDS, attorney="  Dana   Whitlock ", reader="mediator"))
    assert proposed["subject"]["doc_kinds"] == KINDS
    assert proposed["subject"]["attorney"] == "Dana Whitlock"
    result = _confirm(broker, proposed["proposal_id"])
    adjustment = _submission(broker, result["run_id"])["adjustment"]
    assert adjustment["doc_kinds"] == KINDS
    assert adjustment["attorney"] == "Dana Whitlock"
    assert adjustment["reader"] == "mediator"


def test_a_rule_with_no_reach_commits_as_it_always_did(tmp_path):
    broker = _broker(tmp_path)
    proposed = _propose(broker, subject=_subject())
    adjustment = _submission(broker, _confirm(broker, proposed["proposal_id"])["run_id"])["adjustment"]
    assert not {"doc_kinds", "attorney", "reader"} & set(adjustment)


@pytest.mark.parametrize(
    "reach",
    [
        {"doc_kinds": []},
        {"doc_kinds": "memo"},
        {"doc_kinds": ["memo", "memo"]},
        {"doc_kinds": ["Memo!"]},
        {"attorney": "Dana Whitlock"},
        {"doc_kinds": ["memo"], "attorney": "two\nlines"},
        {"reader": "mediator"},
        {"doc_kinds": ["memo"], "reader": "The Court!"},
    ],
)
def test_a_malformed_reach_is_refused(tmp_path, reach):
    with pytest.raises(EstablishmentValidationError, match="subject.(doc_kinds|attorney|reader)"):
        _propose(_broker(tmp_path), subject=_subject(**reach))


def test_a_request_that_asked_for_nothing_is_no_work_of_the_thread(tmp_path, monkeypatch):
    """However the seat said it when it closed the row. FALSIFIER: look for one spelling only, and a thread whose last
    email said thanks has work of no known kind in it, so the rule a person states there goes to SMD."""
    monkeypatch.setattr(msgraph_lookup, "conversation_ids", lambda _box, _ref: {"thread"})
    broker = SimpleNamespace(msgraph=object(), audit_db_path=tmp_path / "audit.db")
    conn = smd_owed._connect(str(broker.audit_db_path))
    with conn:
        for why in ("handover_nothing_asked", "handed_nothing_asked", "handover_delivered", "handed_delivered", None):
            row = {"id": str(why), "created_at": "2027-01-01T00:00:00Z", "kind": "drafting_request", "reason": "a_reason", "conversation_id": "thread",
                   "request_ref": f"<{why}@firm.example>", "envelope_json": "{}", "closed_why": why}  # fmt: skip
            conn.execute(f"INSERT INTO smd_owed ({','.join(row)}) VALUES ({','.join('?' * len(row))})", [*row.values()])  # noqa: S608 - the columns are named above
    conn.close()
    found = {row["id"] for row, _ours in rule_reach_said._thread(broker, "<ask@firm.example>")}
    assert found == {"handover_delivered", "handed_delivered", "None"}
