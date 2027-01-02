"""rule_record_stated: a rule a person states in an email is recorded as stated by the
seat itself, on SMD's rule record step's checks and install path (test_staff_rules.py has who, which documents and the
undo). Every value is synthetic."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_reply_binding as rb
import test_rule_record_by_smd as smd
from core.knowledge_base import preference_marker, rule_record_verbs
from workspace_broker import smd_owed
from workspace_broker.msgraph_ops import MsGraphRefused
from core.knowledge_base.rule_record_verbs import RULE_RECORDED_BY_SMD_ACTION_TYPE

RULE = smd.RULE
SUBJECT = {"output_class": "work_product", "property": "voice", "doc_kinds": ["discovery_set"]}
FIRM = rb.YAML.replace(f"    - {rb.ADMIN}\n", f"    - {rb.ADMIN}\n    - someone@firm.example\n")


def _seat(tmp_path: Path, yaml_text: str = FIRM, unique: str = smd.UNIQUE_HTML):
    box = rb.FakeMailbox(
        subject="Discovery sets",
        body={"contentType": "html", "content": smd.BODY_HTML},
        uniqueBody={"contentType": "html", "content": unique},
    )
    broker = rb._broker(tmp_path, box, yaml_text)
    smd._spool(broker, tmp_path)
    return broker, box


def _stated(broker, **over) -> dict:
    req = {
        "action": "rule_record_stated",
        "sender": smd.ATTORNEY,
        "message_id": rb.GRAPH_ID,
        "rule": RULE,
        "proof": [RULE],
    }
    kinds = SUBJECT["doc_kinds"]
    declared = {"about": "wording", "kinds": kinds, "whose": "everyone", "read": "right"}
    return smd._agent(broker, **{**req, **declared, **over})


def test_a_stated_rule_is_recorded_as_stated_through_the_install_path(tmp_path: Path) -> None:
    broker, box = _seat(tmp_path)
    out = _stated(broker)
    assert out["accepted"] is True and out["already_recorded"] is False, out
    row = broker.establishment.pending.get(out["proposal_id"])
    assert (row["text"], row["instructed_by"], row["subject"]) == (RULE, smd.ATTORNEY, SUBJECT)
    assert row["consumed_run_id"] == out["run_id"]
    [sub] = smd._runs(broker)
    assert sub["adjustment"]["applied_by"] == preference_marker.APPLIED_AS and sub["adjustment"]["doc_kinds"] == [
        "discovery_set"
    ]
    [audit] = rb._rows(broker, RULE_RECORDED_BY_SMD_ACTION_TYPE)
    assert audit["automatic"] is True and audit["instructed_by"] == smd.ATTORNEY
    assert RULE not in json.dumps(audit) and box.replies() == []
    again = _stated(broker)
    assert (again["already_recorded"], again["run_id"]) == (True, out["run_id"]) and len(smd._runs(broker)) == 1
    smd._installed(broker, out)
    again = _stated(broker)
    assert (again["accepted"], again["technical"]) == (False, True), "this store holds no rule: never a false yes"


def test_one_save_reads_the_email_once(tmp_path: Path, monkeypatch) -> None:
    """FALSIFIER: read it again for each check, and one save waits on the mailbox twice over."""
    broker, _ = _seat(tmp_path)
    read, seen = rule_record_verbs._evidence, []
    monkeypatch.setattr(rule_record_verbs, "_evidence", lambda *a: seen.append(a[2]) or read(*a))
    assert _stated(broker)["accepted"] is True and seen == [rb.GRAPH_ID]


def test_a_seat_with_no_microsoft_mailbox_leaves_the_rule_and_its_undo_to_smd_without_a_page(tmp_path: Path) -> None:
    """There is no email of its author's to check it against, which is how the seat is set up and not a
    failure. FALSIFIER: answered ``technical``, every rule on that seat pages SMD."""
    broker, _ = _seat(tmp_path)
    broker.msgraph = None
    undo = {"action": "rule_stated_undo", "rule_id": "", "text": "", "quote": "Go back to how it was."}
    for asked in ({}, undo):
        out = _stated(broker, **asked)
        assert (out["accepted"], out["technical"], out["to_smd"]) == (False, False, True), out
        stranger = _stated(broker, **asked, sender="someone@elsewhere.example")
        assert (stranger["accepted"], stranger["to_smd"]) == (False, False), "an outsider is never SMD's work"
    smd._nothing_written(broker)


def test_a_failure_to_write_is_technical_and_not_their_words_is_not(tmp_path: Path) -> None:
    broker, _ = _seat(tmp_path)

    def unreadable(*_args, **_kwargs):
        raise MsGraphRefused("the mailbox did not answer")

    broker.msgraph._request = unreadable  # the write failed, SMD must hear of it
    out = _stated(broker)
    assert out["accepted"] is False and out["technical"] is True
    smd._nothing_written(broker)


@pytest.mark.parametrize(
    ("over", "why"),
    [
        ({"proof": ["Always cite the deposition page and line."]}, "does not appear"),
        ({"sender": "someone@firm.example"}, "sent by"),
        ({"proof": [RULE, "Always cite the deposition page and line."]}, "does not appear"),
    ],
)
def test_the_mailbox_checks_hold(tmp_path: Path, over: dict, why: str) -> None:
    broker, _ = _seat(tmp_path)
    out = _stated(broker, **over)
    assert out["accepted"] is False and why in out["reason"] and out["technical"] is False, out
    smd._nothing_written(broker)


def test_the_workspace_may_call_it_nobody_else_and_only_the_agent_lists_what_is_held(tmp_path: Path) -> None:
    """The workspace says which email; the mailbox says who wrote it, whatever sender is named beside it."""
    broker, _ = _seat(tmp_path)
    ask = {"action": "rule_record_stated", "message_id": rb.GRAPH_ID, "rule": RULE, "proof": [RULE], "how": "stated"}
    ask |= {"about": "wording", "kinds": SUBJECT["doc_kinds"], "whose": "everyone", "sender": "someone@firm.example"}
    out = smd._root(broker, **ask)
    assert out["accepted"] is True and out["held"], out
    assert broker.establishment.pending.get(out["held"])["instructed_by"] == smd.ATTORNEY
    assert smd._runs(broker) == [], "held for the second reading, not installed"
    with pytest.raises(PermissionError):
        smd._root(broker, action="rule_held")
    with pytest.raises(PermissionError):
        broker.handle(ask, peer_pid=9999, peer_uid=65_000)


def test_a_rule_the_seat_could_not_record_is_paged_and_closes_when_smd_records_it(tmp_path: Path) -> None:
    """The overlay owes a refused stated rule as rule_stated_unrecorded, a kind that pages SMD; SMD's own
    record of the rule from that email closes it on install. FALSIFIER: left out of rule_owed_close's
    stated kinds, the item stays open after the rule installs."""
    broker, _ = _seat(tmp_path)
    assert smd_owed.KIND_RULE_UNRECORDED not in smd_owed.INTERNAL_KINDS
    owed = smd._agent(
        broker,
        action="smd_owed_record",
        kind=smd_owed.KIND_RULE_UNRECORDED,
        request_ref=rb.IMID,
        detail=f"rule stated; not recorded as stated: refused; record it by hand, send them nothing; from {smd.ATTORNEY}",
    )
    assert owed["smd_told"] is True
    out = smd._record(broker, subject=SUBJECT)
    smd._installed(broker, out)
    open_now = smd_owed.open_items(broker.audit_db_path)["owed"]
    assert [r for r in open_now if r["kind"] == smd_owed.KIND_RULE_UNRECORDED] == []
