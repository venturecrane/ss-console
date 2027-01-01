"""An email about drafting documents ALREADY FILED on the matter (2026-11-24).

An attorney replied in the thread of propounded special interrogatories SMD
had filed by hand (the Operator's own task for them had failed): "the
interrogatories need follow-up questions". His words went only into a
different draft still running, and nothing revised the sets he was reading;
another reply in that thread earlier had started a fresh redraft that pulled
502 files. These tests pin what the BROKER decides. Each fails if the line it
defends is removed. Names, matters and ids are invented.
"""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from workspace_broker.audit_ledger import LedgerWriter
from workspace_broker.drafting_ledger import DraftingLedger
from workspace_broker.drafting_verbs import DraftingVerbs
from workspace_broker.server import Broker

from test_drafting_verbs import AGENT_UID, GATEWAY_PID, _envelope, _yaml, call

SETS = "discovery_set"
ASKED = "<asked-sets@mail.firm.example>"
COMMENT = "<follow-up@mail.firm.example>"
OTHER = "<other-thread@mail.firm.example>"
LATER = "<later-comment@mail.firm.example>"
THREADS = {ASKED: "conv-sets", COMMENT: "conv-sets", LATER: "conv-sets", OTHER: "conv-other"}


def _seat(tmp_path, thread_of=THREADS.__getitem__):
    db = str(tmp_path / "audit.db")
    writer = LedgerWriter(db)
    yaml_path = tmp_path / "customer.yaml"
    yaml_path.write_text(_yaml())
    queue = tmp_path / "drafting-queue"
    broker = Broker.__new__(Broker)
    broker.gateway_pid, broker.agent_uid, broker.ledger = GATEWAY_PID, AGENT_UID, writer
    broker.drafting = DraftingVerbs(
        DraftingLedger(db, queue), customer_yaml=str(yaml_path), audit_append=writer.append, thread_of=thread_of
    )
    return broker, db, queue, writer


def _sets(ref: str, text: str = "Draft special interrogatories to each defendant.") -> dict:
    return _envelope(request_ref=ref, document_class=SETS, request_text=text)


def _failed(broker, ref=ASKED, reason="stopped_by_smd: SMD took the sets over by hand") -> str:
    """A failed task. By default SMD stopped it to file its sets by hand."""
    jid = call(broker, "drafting_task_submit", envelope=_sets(ref))["task_id"]
    call(broker, "drafting_task_record", pid=1, uid=0, task_id=jid, state="running", fields={})
    fields = {"cents": 0, "reason": reason}
    call(broker, "drafting_task_record", pid=1, uid=0, task_id=jid, state="failed", fields=fields)
    return jid


def _delivered(broker, writer, ref=ASKED, drafts=5) -> str:
    jid = call(broker, "drafting_task_submit", envelope=_sets(ref))["task_id"]
    call(broker, "drafting_task_record", pid=1, uid=0, task_id=jid, state="running", fields={})
    files = [
        {"name": f"Special Interrogatories Set {i}.docx", "size": 2000 + i, "role": "draft"} for i in range(drafts)
    ]
    fields = {"cents": 300, "folder_id": "folder-sets", "delivery": {"files": files, "cents": 300}}
    call(broker, "drafting_task_record", pid=1, uid=0, task_id=jid, state="delivered", fields=fields)
    meta = {
        "work_kind": "drafting",
        "task_id": jid,
        "files": [{"file_id": f"s-{i}", "size": 2000 + i, "sha256": "c" * 64} for i in range(drafts)],
    }
    row = {"action_type": "DELIVERY_PROVEN", "actor": "workspace-broker", "actor_role": "broker"}
    writer.append({**row, "metadata": json.dumps(meta)})
    return jid


def _owed(db: str) -> list[tuple[str, str]]:
    conn = sqlite3.connect(db)
    try:
        return [(r[0], r[1]) for r in conn.execute("SELECT refusal_code, detail FROM smd_owed")]
    finally:
        conn.close()


def test_a_comment_in_the_thread_of_sets_smd_filed_by_hand_never_redrafts_them(tmp_path) -> None:
    """FALSIFIER: drop the failed-task match in drafting_route.route and this
    comment queues a fresh draft that pulls the whole file again (11:25, 502 files)."""
    broker, db, queue, _writer = _seat(tmp_path)
    failed = _failed(broker)
    out = call(broker, "drafting_task_submit", envelope=_sets(COMMENT, "The interrogatories need follow-ups."))
    assert out["accepted"] is False and out["code"] == "prior_filed_by_smd"
    assert out["smd_told"] is True  # recorded as work SMD owes, so the overlay says it owns it
    assert not [p for p in queue.glob("*.json") if p.name != f"{failed}.json"]
    ((code, detail),) = _owed(db)
    assert code == "prior_filed_by_smd" and failed in detail


def test_a_request_in_another_thread_still_drafts(tmp_path) -> None:
    broker, _db, _queue, _writer = _seat(tmp_path)
    _failed(broker)
    out = call(broker, "drafting_task_submit", envelope=_sets(OTHER))
    assert out["accepted"] and out["mode"] == "draft"


def test_the_failed_tasks_own_email_asked_again_still_drafts(tmp_path) -> None:
    """A failed task does not hold its email (the ledger's unique index): the
    same request read again is that request, not a comment on filed documents."""
    broker, _db, _queue, _writer = _seat(tmp_path)
    _failed(broker)
    out = call(broker, "drafting_task_submit", envelope=_sets(ASKED))
    assert out["accepted"] and out["mode"] == "draft"


def test_a_comment_on_several_delivered_sets_revises_them_never_a_redraft(tmp_path) -> None:
    """FALSIFIER: let a propounded delivery of several drafts fall through to
    ``return None`` and the comment redrafts all five sets from the file. Since
    2026-11-26 the propounded runner revises them (test_drafting_route_propounded)."""
    broker, _db, queue, writer = _seat(tmp_path)
    prior = _delivered(broker, writer, drafts=5)
    out = call(broker, "drafting_task_submit", envelope=_sets(COMMENT))
    assert out["accepted"] and out["mode"] == "revise" and out["revise_of"] == prior
    assert len(json.loads((queue / f"{out['task_id']}.json").read_text())["revise"]["units"]) == 5


def test_the_hold_names_the_draft_still_running_on_the_matter(tmp_path) -> None:
    """The overlay carries the comment to it (``underway_task_id``).
    FALSIFIER: drop ``also`` from the hand refusal and it reaches nothing."""
    broker, _db, _queue, _writer = _seat(tmp_path)
    _failed(broker)
    running = call(broker, "drafting_task_submit", envelope=_sets(OTHER))["task_id"]
    out = call(broker, "drafting_task_submit", envelope=_sets(COMMENT))
    assert out["code"] == "prior_filed_by_smd" and out["underway_task_id"] == running


def test_a_revision_is_queued_beside_a_fresh_draft_of_the_class_and_names_it(tmp_path) -> None:
    """FALSIFIER: keep the twin check blind to ``revise`` and the comment is
    refused ``underway``: it lands only in the running draft, and the filed
    document he was reading is never changed."""
    broker, _db, queue, writer = _seat(tmp_path)
    prior = _delivered(broker, writer, drafts=1)
    running = call(broker, "drafting_task_submit", envelope=_sets(OTHER))["task_id"]
    out = call(broker, "drafting_task_submit", envelope=_sets(COMMENT, "Add follow-up questions."))
    assert out["accepted"] and out["mode"] == "revise" and out["revise_of"] == prior
    assert out["underway_task_id"] == running
    assert json.loads((queue / f"{out['task_id']}.json").read_text())["revise"]["prior_task_id"] == prior


def test_a_second_revision_in_flight_still_holds_the_next(tmp_path) -> None:
    broker, _db, _queue, writer = _seat(tmp_path)
    _delivered(broker, writer, drafts=1)
    assert call(broker, "drafting_task_submit", envelope=_sets(COMMENT))["mode"] == "revise"
    again = call(broker, "drafting_task_submit", envelope=_sets(LATER))
    # Never "underway" (the running revision reads only its own email, 2026-11-26)
    # and never SMD's by hand: it waits for that revision (``drafting_waiting``, 2026-12-02).
    assert again["accepted"] is True and again["state"] == "waiting" and "smd_told" not in again


def _add(broker, task_id, ref, thread, **over):
    req = {"task_id": task_id, "request_ref": ref, "requested_by": "admin@firm.example", "thread_refs": thread}
    return call(broker, "drafting_task_add_to_request", **{**req, "words": "Add follow-ups.", **over})


def test_about_filed_reaches_a_running_draft_from_another_thread_only_through_a_filed_task(tmp_path) -> None:
    """The overlay's carry after a hold: the email's thread holds the filed (failed,
    hand-filed) task; the running draft is from another thread. FALSIFIER: drop the
    ``about_filed`` branch and it is refused ``other_thread``; drop ``filed_task``
    and any thread reaches any running draft."""
    broker, _db, _queue, _writer = _seat(tmp_path)
    broker.drafting.add_wait_seconds = 0.2  # no daemon here: past the checks it is not_confirmed
    _failed(broker)
    running = call(broker, "drafting_task_submit", envelope=_sets(OTHER))["task_id"]
    got = _add(broker, running, COMMENT, [ASKED, COMMENT], about_filed=True)
    assert got["result"] == "not_confirmed"  # every check passed; it asked the runner
    assert _add(broker, running, COMMENT, [ASKED, COMMENT])["result"] == "other_thread"
    stray = _add(broker, running, "<stray@mail.firm.example>", ["<stray@mail.firm.example>"], about_filed=True)
    assert stray["result"] == "other_thread"
    someone = _add(broker, running, COMMENT, [ASKED, COMMENT], about_filed=True, requested_by="b@firm.example")
    assert someone["result"] == "other_thread"


def test_an_addition_in_a_thread_that_holds_filed_documents_says_so(tmp_path) -> None:
    """The model added the comment to a running draft of the thread (the 11:25
    redraft): the answer says filed documents of its class are in the thread
    too, so the overlay also submits it. FALSIFIER: drop the ``filed_in_thread``
    flag and the filed sets are never revised (12:05)."""
    broker, _db, _queue, _writer = _seat(tmp_path)
    broker.drafting.add_wait_seconds = 0.2
    _failed(broker)
    redraft = call(broker, "drafting_task_submit", envelope=_sets(OTHER))["task_id"]
    got = _add(broker, redraft, COMMENT, [ASKED, OTHER, COMMENT])
    assert got["filed_in_thread"] is True and got["matter_number"] == "900201" and got["matter_id"]
    alone = _add(broker, redraft, COMMENT, [OTHER, COMMENT])
    assert "filed_in_thread" not in alone


#: The attorney's real ask in that thread, with the parties invented.
MORE_SETS = "Please also prepare sets of discovery to the Hillcrest middle school and the Ashby school district."
FOLLOW_UPS = (
    "The interrogatories need to have follow up questions to provide useful information. If trained, describe "
    "the training; if they saw it deleted, who deleted it and what."
)


def test_a_request_for_more_sets_in_the_thread_drafts_them_after_a_hand_filing(tmp_path) -> None:
    """Review 2026-11-24: this held for SMD. FALSIFIER: drop ``asks_new`` from the
    route and the new sets wait for a person instead of being drafted."""
    broker, _db, _queue, _writer = _seat(tmp_path)
    _failed(broker)
    out = call(broker, "drafting_task_submit", envelope=_sets(COMMENT, MORE_SETS))
    assert out["accepted"] and out["mode"] == "draft" and "underway_task_id" not in out


def test_a_request_for_more_sets_beside_several_delivered_sets_drafts_them(tmp_path) -> None:
    broker, _db, _queue, writer = _seat(tmp_path)
    _delivered(broker, writer, drafts=5)
    out = call(broker, "drafting_task_submit", envelope=_sets(COMMENT, MORE_SETS))
    assert out["accepted"] and out["mode"] == "draft"


def test_a_party_already_served_is_not_a_new_ask() -> None:
    from workspace_broker.drafting_new_ask import asks_new

    prior = [{"request_words": "Draft special interrogatories to Dana Ruiz and Lee Ortiz.", "delivery_json": None}]
    assert asks_new("Revise the interrogatories to Dana Ruiz so they are shorter.", prior) is False
    assert asks_new("Prepare interrogatories to Hillcrest Middle School.", prior) is True
    assert asks_new(FOLLOW_UPS, prior) is False


def test_the_follow_up_comment_still_holds_for_smd(tmp_path) -> None:
    broker, _db, _queue, _writer = _seat(tmp_path)
    _failed(broker)
    out = call(broker, "drafting_task_submit", envelope=_sets(COMMENT, FOLLOW_UPS))
    assert out["accepted"] is False and out["code"] == "prior_filed_by_smd"


def test_a_retry_after_an_unfiled_failure_drafts_afresh(tmp_path) -> None:
    """Nothing says SMD filed it (no proof, not stopped by SMD, nothing owed).
    FALSIFIER: drop ``_smd_filed`` and "please try again" waits for a person."""
    broker, _db, _queue, _writer = _seat(tmp_path)
    _failed(broker, reason="runner_error: the render step failed")
    out = call(broker, "drafting_task_submit", envelope=_sets(COMMENT, "Please try again."))
    assert out["accepted"] and out["mode"] == "draft"


def test_a_hand_filing_proof_makes_the_failed_task_smds(tmp_path) -> None:
    broker, _db, _queue, writer = _seat(tmp_path)
    jid = _failed(broker, reason="runner_error: the render step failed")
    meta = {"work_kind": "drafting", "task_id": jid, "files": [{"file_id": "s-0", "size": 10, "sha256": "d" * 64}]}
    row = {"action_type": "DELIVERY_PROVEN", "actor": "workspace-broker", "actor_role": "broker"}
    writer.append({**row, "metadata": json.dumps(meta)})
    out = call(broker, "drafting_task_submit", envelope=_sets(COMMENT, FOLLOW_UPS))
    assert out["code"] == "prior_filed_by_smd"


def test_more_sets_never_reach_a_running_draft_as_its_words(tmp_path) -> None:
    """FALSIFIER: drop the ``new_ask`` check in ``_whose`` and the new parties'
    sets are folded into a draft of other parties' sets."""
    broker, _db, _queue, _writer = _seat(tmp_path)
    broker.drafting.add_wait_seconds = 0.2
    _failed(broker)
    running = call(broker, "drafting_task_submit", envelope=_sets(OTHER))["task_id"]
    got = _add(broker, running, COMMENT, [ASKED, COMMENT], about_filed=True, words=MORE_SETS)
    assert got["result"] == "new_ask"
