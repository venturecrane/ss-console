"""A reply that may ask for more is read by its own job, and a change it carries is handed back to the revision.

Two-read design of #4611, routing amendment: the broker's first cut lets a reply in the thread of filed
propounded sets through to a discovery job of its own that carries the delivery it replied to and code's facts
(``drafting_route.FreshReply``). When that job's reply step finds a change, root hands the same email back as
the revision of that delivery (``drafting_hand_back``): once, as the attorney's own request, never past the
first cut again. Every matter, person and paper is invented.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_drafting_revise_route import _queued, _seat
from test_drafting_verbs import _envelope, call

from workspace_broker import drafting_reply_facts as facts_mod
from records_contract import order

SETS_REF = "<sets@mail.firm.example>"
REPLY = "<reply@mail.firm.example>"
THREADS = {SETS_REF: "conv-sets", REPLY: "conv-sets"}
NAMES = ["Plaintiff's Special Interrogatories, Set One - KIT VALE.docx",
         "Plaintiff's Requests for Admission, Set One - KIT VALE.docx"]  # fmt: skip
COVERAGE = ["This covers: 1. KIT VALE.", "Not covered: VALE FREIGHT, INC., because your request does not ask for them.",
            "Not covered: SAM IVES, because they are our client."]  # fmt: skip


def _delivered(broker, writer) -> str:
    out = call(broker, "drafting_job_submit", envelope=_envelope(request_ref=SETS_REF, document_class="discovery_set"))
    jid = out["job_id"]
    call(broker, "drafting_job_record", pid=1, uid=0, job_id=jid, state="running", fields={})
    files = [{"name": n, "size": 1000 + i, "role": "draft"} for i, n in enumerate(NAMES)]
    delivery = {"files": files, "cents": 300, "coverage": COVERAGE}
    call(broker, "drafting_job_record", pid=1, uid=0, job_id=jid, state="delivered",
         fields={"cents": 300, "folder_id": "folder-s", "delivery": delivery})  # fmt: skip
    meta = {"lane": "drafting", "job_id": jid,
            "files": [{"file_id": f"s-{i}", "size": 1000 + i, "sha256": "0" * 64} for i in range(len(NAMES))]}  # fmt: skip
    writer.append({"action_type": "DELIVERY_PROVEN", "actor": "workspace-broker", "actor_role": "broker",
                   "metadata": json.dumps(meta)})  # fmt: skip
    return jid


def _reply(broker, text: str, **more) -> dict:
    env = _envelope(request_ref=REPLY, request_text=text, document_class="discovery_set")
    return call(broker, "drafting_job_submit", envelope={**env, **more}, **({"uid": 0, "pid": 1} if more else {}))


def test_the_reply_lines_parse_back_to_their_parties() -> None:
    """The broker's facts read the order's own fixed reply lines (records_contract.order ``reply_lines``)."""
    made = {"ending": order.PLANNED, "parties": [{"name_as_printed": "KIT VALE"}, {"name_as_printed": "ROE HAULING, INC."}],
            "excluded": [{"name": "OLA MARSH", "reason": "not_requested"}, {"name": "SAM IVES", "reason": "our_client"}]}  # fmt: skip
    got = facts_mod.party_lines(order.reply_lines(made))
    assert [(p["name"], p["covered"], p["askable"]) for p in got] == [
        ("KIT VALE", True, True), ("ROE HAULING, INC", True, True), ("OLA MARSH", False, True), ("SAM IVES", False, False)]  # fmt: skip


def test_a_reply_that_may_ask_for_a_new_set_is_its_own_job_carrying_the_delivery_and_its_facts(tmp_path) -> None:
    """FALSIFIER: return None for the fresh job (the old route) and the queue record carries no reply_of."""
    broker, _db, queue, writer = _seat(tmp_path, THREADS.__getitem__)
    delivered = _delivered(broker, writer)
    out = _reply(broker, "Fix RFA 5. Also prepare FROGs for him.")
    assert out["accepted"] and out["mode"] == "draft", out
    rec = _queued(queue, out["job_id"])
    assert rec["reply_of"] == delivered and "revise" not in rec
    facts = rec["reply_facts"]
    assert [p["name_as_printed"] for p in facts["parties"]] == ["KIT VALE", "VALE FREIGHT, INC"]  # our client left out
    assert {(d["set_type"], d["party"]) for d in facts["delivered"]} == {
        ("special_interrogatories", "p1"), ("requests_for_admission", "p1")}  # fmt: skip


def test_the_change_is_handed_back_once_as_the_attorneys_revision(tmp_path) -> None:
    """A hand-back routes as the revision of the delivery the reply job read (never the first cut again), is
    recorded as the attorney's request, and a second call answers the first's job. FALSIFIERS: keep the email's
    old unique index and the hand-back collides with its own reply job; drop ``existing`` and a retry queues a
    second revision."""
    broker, db, queue, writer = _seat(tmp_path, THREADS.__getitem__)
    delivered = _delivered(broker, writer)
    job = _reply(broker, "Fix RFA 5. Also prepare FROGs for him.")["job_id"]
    back = {"revise_of": delivered, "hand_back_of": job, "request_text": "Fix RFA 5."}
    first = _reply(broker, "Fix RFA 5.", **back)
    assert first["accepted"] and first["mode"] == "revise" and first["revise_of"] == delivered, first
    assert "started_by" not in json.dumps(first)
    units = [u["file_id"] for u in _queued(queue, first["job_id"])["revise"]["units"]]
    assert sorted(units) == ["s-0", "s-1"]
    again = _reply(broker, "Fix RFA 5.", **back)
    assert again["accepted"] and again["job_id"] == first["job_id"] and again["repeat"] is True


def test_a_hand_back_is_refused_unless_it_is_that_reply_jobs_own_words_from_root(tmp_path) -> None:
    broker, _db, _queue, writer = _seat(tmp_path, THREADS.__getitem__)
    delivered = _delivered(broker, writer)
    job = _reply(broker, "Fix RFA 5. Also prepare FROGs for him.")["job_id"]
    words = _reply(broker, "Add a request about the phone records.",
                   revise_of=delivered, hand_back_of=job, request_text="Add a request about the phone records.")  # fmt: skip
    assert words["accepted"] is False and words["code"] == "envelope_invalid"
    other = _reply(broker, "Fix RFA 5.", revise_of=job, hand_back_of=job, request_text="Fix RFA 5.")
    assert other["accepted"] is False
    env = {**_envelope(request_ref=REPLY, request_text="Fix RFA 5.", document_class="discovery_set"),
           "revise_of": delivered, "hand_back_of": job}  # fmt: skip
    agent = call(broker, "drafting_job_submit", envelope=env)  # not root
    assert agent["accepted"] is False and agent["code"] == "revise_of_root_only"


def test_a_reply_job_is_not_a_draft_against_the_allowance_until_it_delivers(tmp_path) -> None:
    """A reply's own job may only change the filed sets: it is never refused for a spent allowance at submit,
    and counts only once it delivers new sets."""
    broker, db, _queue, writer = _seat(tmp_path, THREADS.__getitem__)
    _delivered(broker, writer)
    before = call(broker, "drafting_allowance")
    out = _reply(broker, "Thanks. Please also do form interrogatories.")
    assert out["accepted"]
    assert call(broker, "drafting_allowance")["used"] == before["used"]
