"""A change to a filed demand letter is a revision of that file (2026-12-04).

Before: "change the demand letter" reached ``demand_job_submit`` and queued a
whole new demand (the matter read again, the letter drafted from nothing, the
cycle's allowance spent), or went to SMD by hand. Now the broker decides, from
its job store and the mailbox's threads, that the email changes the delivered
letter, and queues the drafting lane's revision of it (``demand_letter``),
under the revise cap, with no demand allowance spent. Every name, number and
address is invented.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from workspace_broker.audit_ledger import LedgerWriter
from workspace_broker.demand_ledger import DemandLedger
from workspace_broker.demand_verbs import DemandVerbs
from workspace_broker.drafting_ledger import DraftingLedger
from workspace_broker.drafting_verbs import DraftingVerbs, ThreadUnknown
from workspace_broker.server import Broker

from test_demand_verbs import _envelope as demand_envelope, call
from test_drafting_verbs import ADMIN, MATTER

FIRST = "<demand-ask@mail.firm.example>"
REPLY = "<demand-reply@mail.firm.example>"
FRESH = "<fresh@mail.firm.example>"
LATER = "<later@mail.firm.example>"
THREADS = {FIRST: "conv-1", REPLY: "conv-1", FRESH: "conv-2", LATER: "conv-3"}

YAML = """
scope:
  admins:
    - Admin@Firm.example
personas:
  - slug: operator
    skills:
      - name: demand-letter-drafter
        enabled: true
        settings:
          demand_allowance_per_cycle: 5
      - name: document-drafter
        enabled: true
        settings:
          drafting_allowance_per_cycle: 5
          enabled_classes: 'mediation_brief, memo'
"""


def _seat(tmp_path, thread_of=THREADS.__getitem__):
    db = str(tmp_path / "audit.db")
    writer = LedgerWriter(db)
    yaml_path = tmp_path / "customer.yaml"
    yaml_path.write_text(YAML)
    broker = Broker.__new__(Broker)
    broker.gateway_pid, broker.agent_uid, broker.ledger = 4242, 10000, writer
    broker.demand = DemandVerbs(
        DemandLedger(db, tmp_path / "demand-queue"), customer_yaml=str(yaml_path), audit_append=writer.append
    )
    broker.drafting = DraftingVerbs(
        DraftingLedger(db, tmp_path / "drafting-queue"),
        customer_yaml=str(yaml_path),
        audit_append=writer.append,
        thread_of=thread_of,
    )
    return broker, writer, tmp_path


def _proven(writer, lane: str, jid: str, files: list[dict]) -> None:
    meta = {"lane": lane, "job_id": jid, "files": files}
    writer.append(
        {
            "action_type": "DELIVERY_PROVEN",
            "actor": "workspace-broker",
            "actor_role": "broker",
            "metadata": json.dumps(meta),
        }
    )


def _deliver_demand(broker, writer, ref=FIRST) -> str:
    jid = call(broker, "demand_job_submit", envelope=demand_envelope(request_ref=ref))["job_id"]
    call(broker, "demand_job_record", uid=0, job_id=jid, state="running", fields={})
    files = [
        {"name": "Demand - 900201.docx", "size": 5100, "role": "demand"},
        {"name": "Gap Audit - 900201.docx", "size": 2100, "role": "gap_audit"},
        {"name": "Demand - 900201 - attorney notes.docx", "size": 800, "role": "attorney_notes"},
    ]
    fields = {"cents": 900, "folder_id": "folder-0007", "delivery": {"files": files}}
    call(broker, "demand_job_record", uid=0, job_id=jid, state="delivered", fields=fields)
    _proven(
        writer,
        "demand",
        jid,
        [
            {"file_id": "demand-0001", "size": 5100, "sha256": "d" * 64},
            {"file_id": "audit-0001", "size": 2100, "sha256": "e" * 64},
            {"file_id": "dnotes-0001", "size": 800, "sha256": "f" * 64},
        ],
    )
    return jid


def _ask(broker, ref: str, text: str) -> dict:
    return call(broker, "demand_job_submit", envelope=demand_envelope(request_ref=ref, request_text=text))


def _queue(tmp: Path, lane: str) -> list[dict]:
    d = tmp / f"{lane}-queue"
    return [json.loads(p.read_text()) for p in sorted(d.glob("*.json"))] if d.is_dir() else []


def test_a_reply_in_the_demand_thread_revises_the_filed_letter_and_starts_no_new_demand(tmp_path) -> None:
    """FALSIFIER: drop ``_as_revision`` from ``demand_dispatch`` and this email queues a second demand job."""
    broker, writer, tmp = _seat(tmp_path)
    prior = _deliver_demand(broker, writer)
    allowance = call(broker, "demand_allowance")
    out = _ask(broker, REPLY, 'Please change "thirty days" to "twenty days" in the demand letter.')
    assert out["accepted"] and out["mode"] == "revise" and out["document_class"] == "demand_letter"
    assert out["revise_of"] == prior
    assert len(_queue(tmp, "demand")) == 1  # only the first demand: nothing new was queued
    assert call(broker, "demand_allowance") == allowance  # the cycle's demand allowance is untouched
    job = _queue(tmp, "drafting")[0]
    assert job["document_class"] == "demand_letter"
    assert job["revise"] == {
        "prior_job_id": prior,
        "folder_id": "folder-0007",
        "files": [
            {
                "role": "draft",
                "file_id": "demand-0001",
                "name": "Demand - 900201.docx",
                "size": 5100,
                "sha256": "d" * 64,
            },
            {
                "role": "attorney_notes",
                "file_id": "dnotes-0001",
                "name": "Demand - 900201 - attorney notes.docx",
                "size": 800,
                "sha256": "f" * 64,
            },
        ],
    }


def test_a_new_demand_in_a_new_thread_is_a_demand_job_as_before(tmp_path) -> None:
    broker, writer, tmp = _seat(tmp_path)
    _deliver_demand(broker, writer)
    out = _ask(broker, FRESH, "Draft the demand on 900201, please.")
    assert out["accepted"] and out.get("mode") != "revise"
    assert len(_queue(tmp, "demand")) == 2 and _queue(tmp, "drafting") == []


def test_a_change_asked_in_a_new_thread_revises_the_one_filed_letter(tmp_path) -> None:
    broker, writer, tmp = _seat(tmp_path)
    prior = _deliver_demand(broker, writer)
    out = _ask(broker, FRESH, "Please revise the demand letter on 900201: the client's name is spelled wrong.")
    assert out["accepted"] and out["mode"] == "revise" and out["revise_of"] == prior
    assert len(_queue(tmp, "demand")) == 1


@pytest.mark.parametrize("words", ["Also draft a demand to the second carrier.", "Can we get a new gap audit too?"])
def test_new_demand_work_asked_in_the_thread_is_a_demand_job(tmp_path, words) -> None:
    broker, writer, tmp = _seat(tmp_path)
    _deliver_demand(broker, writer)
    out = _ask(broker, REPLY, words)
    assert out.get("mode") != "revise" and _queue(tmp, "drafting") == []


def test_a_mailbox_that_cannot_answer_queues_no_new_letter_and_is_smds(tmp_path) -> None:
    def unknown(_ref: str) -> str:
        raise ThreadUnknown("the mailbox did not answer")

    broker, writer, tmp = _seat(tmp_path, unknown)
    _deliver_demand(broker, writer)
    out = _ask(broker, REPLY, "Please fix the date in the demand letter.")
    assert not out["accepted"] and out["code"] == "mailbox_unanswered" and out["smd_told"] is True
    assert len(_queue(tmp, "demand")) == 1 and _queue(tmp, "drafting") == []


def test_a_second_change_revises_the_revision_on_the_same_file(tmp_path) -> None:
    broker, writer, tmp = _seat(tmp_path)
    _deliver_demand(broker, writer)
    first = _ask(broker, REPLY, "Change the deadline to twenty days in the demand.")["job_id"]
    call(broker, "drafting_job_record", pid=1, uid=0, job_id=first, state="running", fields={})
    files = [{"name": "Demand - 900201.docx", "size": 5200, "role": "draft"}]
    fields = {"cents": 40, "folder_id": "folder-0007", "delivery": {"files": files, "cents": 40}}
    call(broker, "drafting_job_record", pid=1, uid=0, job_id=first, state="delivered", fields=fields)
    _proven(writer, "drafting", first, [{"file_id": "demand-0001", "size": 5200, "sha256": "c" * 64}])
    THREADS[LATER] = "conv-1"
    try:
        out = _ask(broker, LATER, "One more change to the demand letter: add the policy number.")
    finally:
        THREADS[LATER] = "conv-3"
    assert out["accepted"] and out["revise_of"] == first
    job = [j for j in _queue(tmp, "drafting") if j["job_id"] == out["job_id"]][0]
    assert job["revise"]["files"][0]["file_id"] == "demand-0001" and job["revise"]["files"][0]["sha256"] == "c" * 64


def test_the_drafting_lane_never_drafts_a_demand_letter_afresh(tmp_path) -> None:
    """A demand-letter submit with no filed letter to change is SMD's, never a new draft."""
    broker, _writer, tmp = _seat(tmp_path)
    env = {
        "matter": {"id": MATTER, "number": "900201"},
        "file_to": None,
        "requested_by": ADMIN,
        "request_ref": FRESH,
        "request_text": "Revise the demand letter.",
        "document_class": "demand_letter",
    }
    out = call(broker, "drafting_job_submit", envelope=env)
    assert not out["accepted"] and out["code"] == "demand_letter_unplaced" and out["smd_told"] is True
    assert _queue(tmp, "drafting") == []


def test_a_letter_whose_filing_was_never_proven_is_not_revised_on_a_guess(tmp_path) -> None:
    broker, writer, tmp = _seat(tmp_path)
    jid = call(broker, "demand_job_submit", envelope=demand_envelope(request_ref=FIRST))["job_id"]
    call(broker, "demand_job_record", uid=0, job_id=jid, state="running", fields={})
    files = [{"name": "Demand - 900201.docx", "size": 5100, "role": "demand"}]
    call(
        broker,
        "demand_job_record",
        uid=0,
        job_id=jid,
        state="delivered",
        fields={"folder_id": "folder-0007", "delivery": {"files": files}},
    )
    out = _ask(broker, REPLY, "Change the deadline in the demand letter.")
    assert not out["accepted"] and out["code"] == "prior_unidentified"
    assert len(_queue(tmp, "demand")) == 1 and _queue(tmp, "drafting") == []
