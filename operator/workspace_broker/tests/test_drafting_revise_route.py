"""Revise or draft, decided by the broker from its own task store (2026-11-04).

A reply asking for changes to a brief the Operator filed must reach the brief,
not a fresh draft that re-reads the matter: on 299004 a fresh task re-read 3,631
pages and spent $56.64 on a draft its own gate refused. The model only passes
the request; these tests pin what the BROKER decides from it. Each fails if the
line it defends is removed.
"""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import pytest


sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from workspace_broker.audit_ledger import LedgerWriter
from workspace_broker.drafting_ledger import DraftingLedger
from workspace_broker.drafting_verbs import DraftingVerbs, ThreadUnknown
from workspace_broker.server import Broker

from test_drafting_verbs import ADMIN, AGENT_UID, GATEWAY_PID, MATTER, _envelope, _yaml, call

FIRST = "<first@mail.firm.example>"
REPLY = "<reply@mail.firm.example>"
ELSEWHERE = "<other@mail.firm.example>"
THREADS = {FIRST: "conv-1", REPLY: "conv-1", ELSEWHERE: "conv-2"}


def _seat(tmp_path, thread_of, allowance=25):
    db = str(tmp_path / "audit.db")
    writer = LedgerWriter(db)
    yaml_path = tmp_path / "customer.yaml"
    yaml_path.write_text(_yaml(allowance=allowance))
    queue = tmp_path / "drafting-queue"
    broker = Broker.__new__(Broker)
    broker.gateway_pid, broker.agent_uid, broker.ledger = GATEWAY_PID, AGENT_UID, writer
    broker.drafting = DraftingVerbs(
        DraftingLedger(db, queue), customer_yaml=str(yaml_path), audit_append=writer.append, thread_of=thread_of
    )
    return broker, db, queue, writer


def _deliver(broker, writer, ref=FIRST, proven=True) -> str:
    out = call(broker, "drafting_task_submit", envelope=_envelope(request_ref=ref))
    jid = out["task_id"]
    call(broker, "drafting_task_record", pid=1, uid=0, task_id=jid, state="running", fields={})
    files = [
        {"name": "Mediation Brief - 900201.docx", "size": 4100, "role": "draft"},
        {"name": "Mediation Brief - 900201 - attorney notes.docx", "size": 900, "role": "attorney_notes"},
    ]
    fields = {"cents": 300, "folder_id": "folder-0001", "delivery": {"files": files, "cents": 300}}
    call(broker, "drafting_task_record", pid=1, uid=0, task_id=jid, state="delivered", fields=fields)
    if proven:
        meta = {
            "work_kind": "drafting",
            "task_id": jid,
            "files": [
                {"file_id": "draft-0001", "size": 4100, "sha256": "a" * 64},
                {"file_id": "notes-0001", "size": 900, "sha256": "b" * 64},
            ],
        }
        writer.append(
            {
                "action_type": "DELIVERY_PROVEN",
                "actor": "workspace-broker",
                "actor_role": "broker",
                "metadata": json.dumps(meta),
            }
        )
    return jid


def _queued(queue: Path, jid: str) -> dict:
    return json.loads((queue / f"{jid}.json").read_text())


def test_a_reply_in_the_delivery_thread_revises_the_filed_brief_by_id(tmp_path) -> None:
    """FALSIFIER: drop _route and the reply queues a fresh draft of the whole file."""
    broker, _db, queue, writer = _seat(tmp_path, THREADS.__getitem__)
    prior = _deliver(broker, writer)
    out = call(
        broker, "drafting_task_submit", envelope=_envelope(request_ref=REPLY, request_text="Take out the cites.")
    )
    assert out["accepted"] and out["mode"] == "revise" and out["revise_of"] == prior
    rev = _queued(queue, out["task_id"])["revise"]
    assert rev == {
        "prior_task_id": prior,
        "folder_id": "folder-0001",
        "files": [
            {
                "role": "draft",
                "file_id": "draft-0001",
                "name": "Mediation Brief - 900201.docx",
                "size": 4100,
                "sha256": "a" * 64,
            },
            {
                "role": "attorney_notes",
                "file_id": "notes-0001",
                "name": "Mediation Brief - 900201 - attorney notes.docx",
                "size": 900,
                "sha256": "b" * 64,
            },
        ],
    }


def test_a_request_in_another_thread_is_a_fresh_draft(tmp_path) -> None:
    broker, _db, queue, writer = _seat(tmp_path, THREADS.__getitem__)
    _deliver(broker, writer)
    out = call(broker, "drafting_task_submit", envelope=_envelope(request_ref=ELSEWHERE))
    assert out["accepted"] and out["mode"] == "draft" and "revise" not in _queued(queue, out["task_id"])


def test_a_change_asked_in_a_new_thread_revises_the_one_delivered_document(tmp_path) -> None:
    """2026-12-02: three of the firm's change asks, written as new emails, ran
    as fresh drafts. FALSIFIER: route only by thread and this queues a draft."""
    broker, _db, queue, writer = _seat(tmp_path, THREADS.__getitem__)
    prior = _deliver(broker, writer)
    text = "Please revise the mediation brief: take out the cites in section two."
    out = call(broker, "drafting_task_submit", envelope=_envelope(request_ref=ELSEWHERE, request_text=text))
    assert out["accepted"] and out["mode"] == "revise" and out["revise_of"] == prior
    assert _queued(queue, out["task_id"])["revise"]["files"][0]["file_id"] == "draft-0001"


@pytest.mark.parametrize(
    "text, mode",
    [
        ("Please draft a brief on the amended complaint.", "draft"),
        ("Here are the updated records; please prepare the opposition.", "draft"),
        ("Use the correct hearing date in the motion.", "draft"),
        ("Please send the amended mediation brief with the new figures.", "revise"),
        # Review r9: new paper served, in words that name the delivered document too.
        ("They served an amended mediation brief; please prepare our reply brief.", "draft"),
        ("Opposing counsel served revised discovery; please draft the mediation brief responses.", "draft"),
        ("Please revise the mediation brief, set two.", "draft"),
    ],
)
def test_amended_updated_or_correct_in_a_new_thread_is_a_change_only_naming_the_document(
    tmp_path, text: str, mode: str
) -> None:
    """Review, 2026-12-02: a fresh request using one of these words of NEW work
    revised the delivered brief. FALSIFIER: count the word alone as a change ask
    and the first three queue a revision of a document they never name."""
    broker, _db, queue, writer = _seat(tmp_path, THREADS.__getitem__)
    _deliver(broker, writer)
    out = call(broker, "drafting_task_submit", envelope=_envelope(request_ref=ELSEWHERE, request_text=text))
    assert out["accepted"] and out["mode"] == mode, out


def test_a_newly_served_set_to_answer_is_never_a_change_to_the_delivered_responses() -> None:
    """Review r9 (P2), its own example: the delivered file's name words match
    the email, and a fresh set to answer was taken as a change, which stopped,
    so the new set was never drafted. FALSIFIER: drop the new-paper check and
    the email (and the attached one) returns the delivery."""
    from workspace_broker.drafting_route import asked_delivery

    files = [{"name": "Responses to Defendant's Special Interrogatories, Set One.docx", "role": "draft"}]
    row = {"id": "job-1", "request_ref": FIRST, "delivery_json": json.dumps({"files": files})}
    one = {FIRST: "conv-1"}.get
    served = "Defendant served amended special interrogatories; please prepare responses."
    assert asked_delivery([row], one, served) is None
    attached = "Attached are amended special interrogatories responses; please draft them."
    assert asked_delivery([row], one, attached, attached=True) is None
    assert asked_delivery([row], one, attached) is row  # the same words, nothing attached: a change
    assert asked_delivery([row], one, "Please revise the special interrogatories responses.") is row


def test_a_change_asked_in_a_new_thread_naming_neither_of_two_deliveries_goes_to_smd(tmp_path) -> None:
    """Which of two requests' documents he means is not known: never a guess, and never a
    fresh draft of a document already filed (2026-12-08); SMD makes the change."""
    threads = {**THREADS, "<third@mail.firm.example>": "conv-3", "<fourth@mail.firm.example>": "conv-4"}
    broker, _db, queue, writer = _seat(tmp_path, threads.__getitem__)
    _deliver(broker, writer)
    _deliver(broker, writer, ref="<third@mail.firm.example>")
    text = "Please revise the mediation brief: take out the cites."
    before = sorted(queue.glob("*.json"))
    out = call(
        broker, "drafting_task_submit", envelope=_envelope(request_ref="<fourth@mail.firm.example>", request_text=text)
    )
    assert out["accepted"] is False and out["code"] == "prior_which_delivery" and out["smd_told"], out
    assert sorted(queue.glob("*.json")) == before  # nothing queued, fresh or otherwise


def test_a_thread_the_mailbox_cannot_read_queues_nothing(tmp_path) -> None:
    """FALSIFIER: treat 'could not look' as 'not a reply' and the $56 fresh draft runs."""

    def broken(ref: str) -> str:
        raise ThreadUnknown("graph timed out")

    broker, _db, _queue, writer = _seat(tmp_path, THREADS.__getitem__)
    _deliver(broker, writer)
    broker.drafting.thread_of = broken
    out = call(broker, "drafting_task_submit", envelope=_envelope(request_ref=REPLY))
    assert out["accepted"] is False and "could not be matched" in out["reason"]


def test_verbs_built_before_the_mailbox_still_route_a_revision(tmp_path, monkeypatch) -> None:
    """The broker builds DraftingVerbs (server.py) BEFORE it sets ``msgraph``.
    A lookup captured at build time was None for the broker's whole life: no
    request on the A&P seat was routed as a revision from 11-05 to 11-21.
    FALSIFIER: capture ``graph_thread_of(broker.msgraph)`` in ``build`` again
    and this reply queues a fresh draft."""
    from workspace_broker import msgraph_lookup

    broker, db, queue, writer = _seat(tmp_path, None)
    broker.customer_path = tmp_path / "customer.yaml"
    broker.msgraph = None  # the server's order: verbs first, mailbox after
    broker.drafting = DraftingVerbs.build(broker, audit_db_path=db, queue_dir=str(queue))
    broker.msgraph = object()  # the mailbox connects after the verbs exist
    monkeypatch.setattr(msgraph_lookup, "find_received", lambda _ops, ref: {"conversation_id": THREADS[ref]})
    prior = _deliver(broker, writer)
    out = call(broker, "drafting_task_submit", envelope=_envelope(request_ref=REPLY, request_text="Apply the rules."))
    assert out["accepted"] and out["mode"] == "revise" and out["revise_of"] == prior


SETS = ("Form Interrogatories", "Special Interrogatories", "Requests for Production")
KINDS = ("form_interrogatories", "special_interrogatories", "requests_for_production")
RESPONSE = "discovery_response"


def _deliver_set(broker, writer, ref, ids, *, sha="0", klass=RESPONSE, proven=True, served=True) -> str:
    """A delivered response task filing one document per id (``ids`` index ``SETS``)."""
    out = call(broker, "drafting_task_submit", envelope=_envelope(request_ref=ref, document_class=klass))
    jid = out["task_id"]
    call(broker, "drafting_task_record", pid=1, uid=0, task_id=jid, state="running", fields={})
    names = [f"Responses to {SETS[i]}, Set One.docx" for i in ids]
    files = [{"name": n, "size": 1000 + i, "role": "draft"} for n, i in zip(names, ids)]
    rows = [{"set": f"Responses to {SETS[i]}, Set One", "status": "filed", "document": n} for n, i in zip(names, ids)]
    delivery = {"files": files, "cents": 300, **({"served_sets": rows} if served else {})}
    fields = {"cents": 300, "folder_id": "folder-0001", "delivery": delivery}
    call(broker, "drafting_task_record", pid=1, uid=0, task_id=jid, state="delivered", fields=fields)
    if proven:
        meta = {
            "work_kind": "drafting",
            "task_id": jid,
            "files": [{"file_id": f"d-{i}", "size": 1000 + i, "sha256": sha * 64} for i in ids],
        }
        row = {"action_type": "DELIVERY_PROVEN", "actor": "workspace-broker", "actor_role": "broker"}
        writer.append({**row, "metadata": json.dumps(meta)})
    return jid


def test_a_delivery_of_several_drafts_is_revised_in_every_document(tmp_path) -> None:
    """2026-11-21: a reply asking to change a three-document discovery delivery.
    FALSIFIER: keep the one-draft guard for responses and it queues a fresh
    draft; take one task's first file and two documents go unrevised."""
    broker, _db, queue, writer = _seat(tmp_path, THREADS.__getitem__)
    prior = _deliver_set(broker, writer, FIRST, [0, 1, 2])
    reply = _envelope(request_ref=REPLY, document_class=RESPONSE, request_text="Apply all new rules to them.")
    out = call(broker, "drafting_task_submit", envelope=reply)
    assert out["accepted"] and out["mode"] == "revise" and out["revise_of"] == prior
    rev = _queued(queue, out["task_id"])["revise"]
    assert set(rev) == {"prior_task_id", "folder_id", "units"} and rev["prior_task_id"] == prior
    assert [u["file_id"] for u in rev["units"]] == ["d-0", "d-1", "d-2"]
    assert [u["set_type"] for u in rev["units"]] == list(KINDS)
    assert all(u["prior_task_id"] == prior and u["folder_id"] == "folder-0001" for u in rev["units"])


def test_the_threads_attorney_notes_ride_with_the_revision_and_another_threads_never(tmp_path) -> None:
    """The runner files a new version of the delivery's notes (2026-11-23).
    FALSIFIER: drop notes_from and the revision's notes start from nothing."""
    broker, _db, queue, writer = _seat(tmp_path, THREADS.__getitem__)
    out = call(broker, "drafting_task_submit", envelope=_envelope(request_ref=FIRST, document_class=RESPONSE))
    jid = out["task_id"]
    call(broker, "drafting_task_record", pid=1, uid=0, task_id=jid, state="running", fields={})
    files = [
        {"name": "Responses to Form Interrogatories, Set One.docx", "size": 1000, "role": "draft"},
        {"name": "Attorney Notes.docx", "size": 500, "role": "attorney_notes"},
    ]
    fields = {"cents": 300, "folder_id": "folder-0001", "delivery": {"files": files, "cents": 300}}
    call(broker, "drafting_task_record", pid=1, uid=0, task_id=jid, state="delivered", fields=fields)
    meta = {"work_kind": "drafting", "task_id": jid, "files": [{"file_id": "d-0", "size": 1000, "sha256": "0" * 64},
                                                         {"file_id": "n-0", "size": 500, "sha256": "0" * 64}]}  # fmt: skip
    writer.append({"action_type": "DELIVERY_PROVEN", "actor": "workspace-broker", "actor_role": "broker",
                   "metadata": json.dumps(meta)})  # fmt: skip
    reply = _envelope(request_ref=REPLY, document_class=RESPONSE)
    rev = _queued(queue, call(broker, "drafting_task_submit", envelope=reply)["task_id"])["revise"]
    assert rev["notes"]["file_id"] == "n-0" and [u["file_id"] for u in rev["units"]] == ["d-0"]


def test_a_file_refiled_by_a_later_task_is_one_unit_from_the_newest_proof(tmp_path) -> None:
    """On the seat 7 tasks map to 8 file ids: a later task re-filed into the same
    ids. FALSIFIER: keep the oldest proof (or both) and the stale bytes win, or
    one file is revised twice."""
    broker, _db, queue, writer = _seat(tmp_path, THREADS.__getitem__)
    first = _deliver_set(broker, writer, FIRST, [0, 1], sha="1")
    again = _deliver_set(broker, writer, REPLY, [1, 2], sha="2")
    reply = _envelope(request_ref="<third@mail.firm.example>", document_class=RESPONSE)
    broker.drafting.thread_of = {**THREADS, "<third@mail.firm.example>": "conv-1"}.__getitem__
    rev = _queued(queue, call(broker, "drafting_task_submit", envelope=reply)["task_id"])["revise"]
    got = {u["file_id"]: (u["prior_task_id"], u["sha256"][0]) for u in rev["units"]}
    assert got == {"d-1": (again, "2"), "d-2": (again, "2"), "d-0": (first, "1")}
    assert rev["prior_task_id"] == again


def test_a_task_in_another_thread_is_not_part_of_the_set(tmp_path) -> None:
    broker, _db, queue, writer = _seat(tmp_path, THREADS.__getitem__)
    _deliver_set(broker, writer, FIRST, [0])
    _deliver_set(broker, writer, ELSEWHERE, [2])
    out = call(broker, "drafting_task_submit", envelope=_envelope(request_ref=REPLY, document_class=RESPONSE))
    assert [u["file_id"] for u in _queued(queue, out["task_id"])["revise"]["units"]] == ["d-0"]


def test_one_unidentifiable_task_in_the_thread_refuses_the_whole_set(tmp_path) -> None:
    """FALSIFIER: skip the task with no proof and its document goes unrevised, silently."""
    broker, _db, _queue, writer = _seat(tmp_path, THREADS.__getitem__)
    broker.drafting.thread_of = {**THREADS, FIRST.replace("first", "second"): "conv-1"}.__getitem__
    _deliver_set(broker, writer, FIRST, [0])
    _deliver_set(broker, writer, FIRST.replace("first", "second"), [1], proven=False)
    out = call(broker, "drafting_task_submit", envelope=_envelope(request_ref=REPLY, document_class=RESPONSE))
    assert out["accepted"] is False and out["code"] == "prior_unidentified"


def test_the_set_type_comes_from_the_served_row_then_the_name() -> None:
    from workspace_broker.drafting_revise_units import set_type_of

    rows = [{"set": "Responses to Special Interrogatories, Set One", "document": "Responses A"}]
    assert set_type_of("Responses A.docx", rows) == "special_interrogatories"
    assert set_type_of("Responses to Requests for Admission.docx", []) == "requests_for_admission"
    assert (
        set_type_of("Responses to Interrogatories Set One.docx", []) == ""
    )  # neither says: the file's headings decide


def test_a_brief_delivered_in_several_drafts_still_drafts_afresh(tmp_path) -> None:
    """Only a discovery response is revised whole; another class keeps the one-draft guard."""
    broker, _db, queue, writer = _seat(tmp_path, THREADS.__getitem__)
    _deliver_set(broker, writer, FIRST, [0, 1, 2], klass="mediation_brief")
    out = call(broker, "drafting_task_submit", envelope=_envelope(request_ref=REPLY))
    assert out["accepted"] and out["mode"] == "draft" and "revise" not in _queued(queue, out["task_id"])


def test_a_seat_with_no_mailbox_thread_drafts_as_before(tmp_path) -> None:
    broker, _db, _queue, writer = _seat(tmp_path, None)
    _deliver(broker, writer)
    assert call(broker, "drafting_task_submit", envelope=_envelope(request_ref=REPLY))["mode"] == "draft"


def test_a_delivery_without_proven_file_ids_is_never_revised_on_a_guess(tmp_path) -> None:
    broker, _db, _queue, writer = _seat(tmp_path, THREADS.__getitem__)
    _deliver(broker, writer, proven=False)
    out = call(broker, "drafting_task_submit", envelope=_envelope(request_ref=REPLY))
    assert out["accepted"] is False and "by file id" in out["reason"]


def test_a_spent_allowance_never_blocks_a_revision(tmp_path) -> None:
    broker, _db, _queue, writer = _seat(tmp_path, THREADS.__getitem__, allowance=1)
    _deliver(broker, writer)
    assert call(broker, "drafting_task_submit", envelope=_envelope(request_ref=REPLY))["mode"] == "revise"
    fresh = call(broker, "drafting_task_submit", envelope=_envelope(request_ref=ELSEWHERE))
    assert fresh["accepted"] is False and "allowance is spent" in fresh["reason"]


def test_revise_of_is_root_only_and_names_a_delivered_draft(tmp_path) -> None:
    broker, _db, _queue, writer = _seat(tmp_path, None)
    prior = _deliver(broker, writer)
    agent = call(broker, "drafting_task_submit", envelope=_envelope(request_ref=REPLY, revise_of=prior))
    assert agent["accepted"] is False and "root only" in agent["reason"]
    other = call(
        broker,
        "drafting_task_submit",
        pid=1,
        uid=0,
        envelope=_envelope(request_ref=REPLY, revise_of="01JZZZZZZZZZZZZZZZZZZZZZZZ"),
    )
    assert other["accepted"] is False and "not a delivered draft" in other["reason"]
    with pytest.raises(ValueError, match="requires by"):  # SMD's redo is never recorded as the attorney's request
        call(broker, "drafting_task_submit", pid=1, uid=0, envelope=_envelope(request_ref=REPLY, revise_of=prior))
    env = _envelope(request_ref=REPLY, revise_of=prior)
    ok = call(broker, "drafting_task_submit", pid=1, uid=0, envelope=env, by="pat")
    assert ok["mode"] == "revise"
    conn = sqlite3.connect(_db)
    rows = [json.loads(r[0]) for r in conn.execute("SELECT metadata FROM audit_log WHERE action_type=?",
                                                   ("DRAFTING_TASK_SUBMITTED",))]  # fmt: skip
    conn.close()
    assert [m.get("started_by") for m in rows] == [None, "smd:pat"]  # the attorney's draft, then SMD's redo


def test_an_old_ledger_gains_the_revise_column(tmp_path) -> None:
    db = str(tmp_path / "audit.db")
    LedgerWriter(db)
    conn = sqlite3.connect(db)
    conn.execute(
        "CREATE TABLE drafting_tasks (id TEXT PRIMARY KEY, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, "
        "state TEXT NOT NULL, matter_id TEXT NOT NULL, matter_number TEXT NOT NULL, file_to_matter_id TEXT NOT NULL, "
        "document_class TEXT NOT NULL, requester TEXT NOT NULL, request_ref TEXT NOT NULL, envelope_digest TEXT NOT NULL, "
        "cents INTEGER NOT NULL DEFAULT 0, reason TEXT, folder_id TEXT, delivery_json TEXT, reply_sent_at TEXT, "
        "attempt INTEGER NOT NULL DEFAULT 1, reply_key TEXT)"
    )
    conn.commit()
    conn.close()
    DraftingLedger(db, tmp_path / "q")
    conn = sqlite3.connect(db)
    cols = {r[1] for r in conn.execute("PRAGMA table_info(drafting_tasks)")}
    conn.close()
    assert "revise_of" in cols
    assert ADMIN and MATTER  # the shared fixtures this file builds on


def test_after_an_answered_revision_the_next_reply_revises_the_same_files(tmp_path) -> None:
    """2026-12-14 (document_deliverables/support/seat_answered.py): a formatting revision code proved needs nothing is
    recorded as delivered with the delivered files themselves, by the same ids and sha256s. The next reply in the
    thread revises those same files, never a delivery of nothing. FALSIFIER: record the answered task with no
    files and the next reply has nothing to revise."""
    later = "<later@mail.firm.example>"
    broker, _db, queue, writer = _seat(tmp_path, {**THREADS, later: "conv-1"}.__getitem__)
    _deliver(broker, writer)
    out = call(broker, "drafting_task_submit", envelope=_envelope(request_ref=REPLY, request_text="Double space it."))
    answered = out["task_id"]
    before = _queued(queue, answered)["revise"]["files"]
    call(broker, "drafting_task_record", pid=1, uid=0, task_id=answered, state="running", fields={})
    files = [{"name": f["name"], "size": f["size"], "role": f["role"]} for f in before]
    fields = {"cents": 0, "folder_id": "folder-0001", "delivery": {"files": files, "cents": 0}}
    call(broker, "drafting_task_record", pid=1, uid=0, task_id=answered, state="delivered", fields=fields)
    proven = [{"file_id": f["file_id"], "size": f["size"], "sha256": f["sha256"]} for f in before]
    meta = {"work_kind": "drafting", "task_id": answered, "files": proven}
    writer.append({"action_type": "DELIVERY_PROVEN", "actor": "workspace-broker", "actor_role": "broker",
                   "metadata": json.dumps(meta)})  # fmt: skip
    nxt = call(
        broker, "drafting_task_submit", envelope=_envelope(request_ref=later, request_text="Take out the cites.")
    )
    assert nxt["accepted"] and nxt["mode"] == "revise" and nxt["revise_of"] == answered
    again = _queued(queue, nxt["task_id"])["revise"]["files"]
    assert [(f["file_id"], f["sha256"]) for f in again] == [(f["file_id"], f["sha256"]) for f in before]
