"""An open rule nobody will answer any more becomes one task for SMD, and no letter."""

from __future__ import annotations

import json
import sqlite3
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from core.knowledge_base import rule_owed_close
from workspace_broker import smd_owed
from workspace_broker.establishment import RULE_LAPSED_ACTION_TYPE
from workspace_broker.tests.broker_kit import COLLEAGUE, SUBJECT, _broker, _call, _metadata, _rows, _rule, _set

EMAIL = "AAMkStatedIn0001="
ORIGIN = json.dumps({"kind": "graph_message", "graph_message_id": EMAIL})


def _waiting(broker, text: str = "Keep my memos to one page.", **columns) -> str:
    """A colleague's rule as the older image wrote it, from an email of theirs."""
    proposal_id = _rule(broker, text, by=COLLEAGUE)
    _set(broker, proposal_id, **{"for_admin": 1, "origin_json": ORIGIN, **columns})
    return proposal_id


def _tasks(broker) -> list[dict]:
    conn = sqlite3.connect(broker.db_path)
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute("SELECT * FROM smd_owed WHERE kind=?", (smd_owed.KIND_RULE,))]
    except sqlite3.OperationalError:  # no table yet: nothing was ever owed
        return []
    finally:
        conn.close()


def _ended(broker, proposal_id: str) -> bool:
    """Ended with no letter owed and one Record entry; or open with neither."""
    row = broker.establishment.pending.get(proposal_id)
    entries = [m for m in map(_metadata, _rows(broker, RULE_LAPSED_ACTION_TYPE)) if m["proposal_id"] == proposal_id]
    ended = row["lapsed_at"] is not None
    assert (row["lapse_notified_at"] is not None, len(entries)) == (ended, int(ended))
    return ended


@pytest.mark.parametrize("for_admin", [0, 1])
@pytest.mark.parametrize("expired", [False, True])
def test_a_waiting_rule_ends_with_one_task_for_smd_however_often_it_is_swept(tmp_path, expired, for_admin):
    broker = _broker(tmp_path)
    proposal_id = _waiting(broker, for_admin=for_admin, **({"expires_at": time.time() - 60} if expired else {}))
    for _ in range(3):
        broker.establishment.sweep()

    (task,) = _tasks(broker)
    assert task["request_ref"] == EMAIL, "the email SMD records it from"
    assert proposal_id in task["detail"] and COLLEAGUE in task["detail"]
    assert "one page" not in json.dumps(task), "never the rule's words"
    assert _ended(broker, proposal_id)
    assert _call(broker, action="establish_pending", include_outcomes=True)["pending"] == []


@pytest.mark.parametrize(
    ("source_ref", "origin", "key"),
    [
        ("AAMkFromTheRecord=", ORIGIN, "AAMkFromTheRecord="),
        ("<stated-in@firm.example>", ORIGIN, "<stated-in@firm.example>"),
        ("their email this morning", ORIGIN, EMAIL),
        ("their email this morning", None, None),
        ("their email this morning", "not json", None),
    ],
)
def test_the_task_is_keyed_on_the_email_or_else_on_the_rule(tmp_path, source_ref, origin, key):
    """The agent wrote the Record entry's reference, so words that are no email's id are passed over."""
    broker = _broker(tmp_path)
    proposal_id = broker.establishment.propose(
        {"subject": SUBJECT, "text": "One page.", "instructed_by": COLLEAGUE, "source_ref": source_ref}
    )["proposal_id"]
    _set(broker, proposal_id, origin_json=origin)
    broker.establishment.sweep()
    assert _tasks(broker)[0]["request_ref"] == (key or proposal_id) and _ended(broker, proposal_id)


def test_the_rows_words_are_kept_until_smds_task_closes(tmp_path):
    """The task names the row and the Record holds no words, so the row is the only copy."""
    broker = _broker(tmp_path)
    proposal_id, store = _waiting(broker), broker.establishment.pending
    store.sweep(ledger=broker.ledger)
    later = time.time() + 30 * 86_400
    store.sweep(now=later, ledger=broker.ledger)
    assert store.get(proposal_id)["text"] == "Keep my memos to one page."
    with sqlite3.connect(broker.db_path) as conn:
        conn.execute("UPDATE smd_owed SET closed_at='2026-12-28T00:00:00Z'")
    store.sweep(now=later, ledger=broker.ledger)
    assert store.get(proposal_id) is None


def test_a_task_that_could_not_be_written_leaves_the_rule_for_the_next_sweep(tmp_path, monkeypatch):
    """Past its week too: the clock must not end a rule nobody was handed."""
    broker = _broker(tmp_path)
    proposal_id = _waiting(broker, expires_at=time.time() - 60)
    for broken in (lambda *_a, **_k: False, lambda *_a, **_k: 1 / 0):
        monkeypatch.setattr(smd_owed, "record", broken)
        broker.establishment.sweep()
        assert not _ended(broker, proposal_id) and _tasks(broker) == []
    monkeypatch.undo()
    broker.establishment.sweep()
    assert _ended(broker, proposal_id) and len(_tasks(broker)) == 1


def test_a_crash_between_the_task_and_the_row_leaves_one_task_even_once_smd_closed_it(tmp_path):
    """FALSIFIER: drop ``refuse_if`` and the second sweep writes a second task."""
    broker = _broker(tmp_path)
    proposal_id = _waiting(broker)
    broker.establishment.pending.sweep(ledger=broker.ledger)
    conn = sqlite3.connect(broker.db_path)
    with conn:
        conn.execute("UPDATE smd_owed SET closed_at='2026-12-28T00:00:00Z'")
    conn.close()
    _set(broker, proposal_id, lapsed_at=None, lapse_notified_at=None)
    broker.establishment.sweep()
    assert broker.establishment.pending.get(proposal_id)["lapsed_at"] and len(_tasks(broker)) == 1


@pytest.mark.parametrize(("scope", "closes_itself"), [("firm_adjust", True), ("person", False)])
def test_the_task_says_it_closes_itself_only_when_it_does(tmp_path, scope, closes_itself):
    """The rule record step writes a firm rule, which is never the same rule as one kept for a person."""
    broker = _broker(tmp_path)
    _waiting(broker, scope=scope)
    broker.establishment.sweep()
    detail = _tasks(broker)[0]["detail"]
    assert ("this closes itself" in detail) is closes_itself
    assert "close it in work-health-closed.yaml" in detail and COLLEAGUE in detail
    if scope == "person":
        rule = _installed_as(broker, "Keep my memos to one page.")
        rule_owed_close.close_for_installed(broker.db_path, rule, "")
        assert _tasks(broker)[0]["closed_at"] is None


def test_two_rules_of_one_email_are_two_tasks(tmp_path):
    broker = _broker(tmp_path)
    first, second = _waiting(broker), _waiting(broker, "Name the deadline in the first paragraph.")
    broker.establishment.sweep()
    assert len(_tasks(broker)) == 2 and _ended(broker, first) and _ended(broker, second)


def _installed_as(broker, text: str, *, by: str = COLLEAGUE, subject=SUBJECT) -> str:
    """The rule recorded by somebody and seen installed."""
    rule = _rule(broker, text, by=by, subject=subject)
    _set(broker, rule, consumed_at=time.time(), consumed_run_id=f"run-{rule}")
    return rule


NARROWED = {"output_class": "work_product", "property": "voice", "doc_kinds": ["memo", "demand"]}


@pytest.mark.parametrize(
    ("over", "closes"),
    [
        ({}, True),
        ({"subject": {**NARROWED, "doc_kinds": ["demand", "memo"]}}, True),
        ({"by": "pat@firm.example"}, False),
        ({"subject": {**NARROWED, "doc_kinds": ["memo"]}}, False),
        ({"text": "Hold my memos to one page."}, False),
    ],
)
@pytest.mark.parametrize("ref", [EMAIL, "<a-later-email@firm.example>", ""])
def test_a_task_closes_for_its_own_rule_and_no_other_whatever_the_email(tmp_path, over: dict, closes: bool, ref: str):
    """Another person's, another reach or other words are another rule: SMD still owes this one."""
    broker = _broker(tmp_path)
    left = _rule(broker, "Keep my memos to one page.", by=COLLEAGUE, subject=NARROWED)
    _set(broker, left, origin_json=ORIGIN)
    broker.establishment.sweep()
    rule = _installed_as(broker, **{"text": "Keep my memos to one page.", "subject": NARROWED, **over})
    for close in (rule_owed_close.close_restated, rule_owed_close.close_for_installed):
        close(broker.db_path, rule, ref)
    assert bool(_tasks(broker)[0]["closed_at"]) is closes


def test_a_kept_row_goes_once_its_own_rule_closes_the_task_and_not_with_anothers(tmp_path):
    broker = _broker(tmp_path)
    store = broker.establishment.pending
    first, second = _waiting(broker), _waiting(broker, "Name the deadline in the first paragraph.")
    broker.establishment.sweep()
    rule = _installed_as(broker, "Name the deadline in the first paragraph.")
    assert len(rule_owed_close.close_for_installed(broker.db_path, rule, EMAIL)) == 1
    store.sweep(now=time.time() + 8 * 86_400, ledger=broker.ledger)
    assert store.get(first)["text"] == "Keep my memos to one page." and store.get(second) is None
