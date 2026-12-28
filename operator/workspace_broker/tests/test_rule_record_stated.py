"""rule_record_stated: a rule a person states in an email is recorded as stated by the
seat itself, on SMD's recorder's checks and install path (test_staff_rules.py has who, which documents and the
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
from workspace_broker import preference_marker, smd_owed
from workspace_broker.msgraph_ops import MsGraphRefused
from workspace_broker.rule_record_verbs import RULE_RECORDED_BY_SMD_ACTION_TYPE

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
    req = {"action": "rule_record_stated", "sender": smd.ATTORNEY, "message_id": rb.GRAPH_ID, "text": RULE}
    kinds = SUBJECT["doc_kinds"]
    declared = {"about": "wording", "doc_kinds": kinds, "whose": "everyone", "named": kinds}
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
    assert _stated(broker)["accepted"] is False, "committed, not yet installed: never twice"
    smd._installed(broker, out)
    again = _stated(broker)
    assert (again["accepted"], again["technical"]) == (False, True), "this store holds no rule: never a false yes"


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
        ({"text": "Always cite the deposition page and line."}, "not certain from the email"),
        ({"sender": "someone@firm.example"}, "sent by"),
        ({"text": "This should be a firm rule."}, "characters"),
    ],
)
def test_the_mailbox_checks_hold(tmp_path: Path, over: dict, why: str) -> None:
    broker, _ = _seat(tmp_path)
    out = _stated(broker, **over)
    assert out["accepted"] is False and why in out["reason"] and out["technical"] is False, out
    smd._nothing_written(broker)


def test_a_rule_that_points_elsewhere_is_left_to_smd(tmp_path: Path) -> None:
    rule = "That applies to every set we serve from now on."
    html = f"<html><body><p>Hi,</p><p>{rule}</p></body></html>"
    broker, _ = _seat(tmp_path, unique=html)
    out = _stated(broker, text=rule)
    assert out["accepted"] is False and "point" in out["reason"]
    assert (out["technical"], out["to_smd"]) == (False, True)
    smd._nothing_written(broker)


def test_root_and_the_gateway_may_not_call_it(tmp_path: Path) -> None:
    broker, _ = _seat(tmp_path)
    with pytest.raises(PermissionError):
        smd._root(broker, action="rule_record_stated", sender=smd.ATTORNEY, message_id=rb.GRAPH_ID, text=RULE)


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
