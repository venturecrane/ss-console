"""A later version starts from the document as it sits in the matter now
(2026-12-02, the drafting side of the shared rule). Every value is invented.

G1: a change never runs on the older filed version while SMD still owes a
newer one (a failed or held revision SMD holds, stopped, began filing, or owes).
G2: the version to revise is the newest DELIVERY, and one document is revised
under one file id, never its superseded id beside it.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from workspace_broker import drafting_revise_units as ru, drafting_waiting, smd_owed
from workspace_broker.audit_ledger import LedgerWriter
from workspace_broker.drafting_ledger import DraftingLedger
from workspace_broker.drafting_verbs import DraftingVerbs
from workspace_broker.server import Broker

GATEWAY_PID, AGENT_UID = 4242, 10000
ADMIN = "admin@firm.example"
MATTER = {"id": "c1a2b3c4-0000-4000-8000-00000000abcd", "number": "700311"}
YAML = """
scope:
  admins:
    - admin@firm.example
personas:
  - slug: operator
    skills:
      - name: document-drafter
        enabled: true
        settings:
          drafting_allowance_per_cycle: 25
          enabled_classes: 'discovery_response'
"""
DRAFT_REF = "<first-ask@mail.firm.example>"


@pytest.fixture
def seat(tmp_path, monkeypatch):
    db = str(tmp_path / "audit.db")
    writer = LedgerWriter(db)
    (tmp_path / "customer.yaml").write_text(YAML)
    broker = Broker.__new__(Broker)
    broker.gateway_pid, broker.agent_uid, broker.ledger = GATEWAY_PID, AGENT_UID, writer
    broker.drafting = DraftingVerbs(
        DraftingLedger(db, tmp_path / "q"), customer_yaml=str(tmp_path / "customer.yaml"), audit_append=writer.append
    )
    delivered: list[str] = []

    def route(envelope, revise_of, _uid):  # every change revises the delivered draft (the route's rule)
        if envelope["request_ref"] == DRAFT_REF:
            return None
        return {"prior_job_id": revise_of or delivered[-1], "units": []}

    monkeypatch.setattr(broker.drafting, "_route", route)
    return broker, db, writer, delivered


def call(broker, action, *, uid=AGENT_UID, **req):
    return broker.handle({"action": action, **req}, peer_pid=GATEWAY_PID, peer_uid=uid)


def submit(broker, ref, text="Please change response 2."):
    env = {"matter": MATTER, "file_to": None, "requested_by": ADMIN, "request_ref": ref,
           "request_text": text, "document_class": "discovery_response"}  # fmt: skip
    return call(broker, "drafting_job_submit", envelope=env)


def record(broker, job_id, state, **fields):
    if state == "delivered":
        fields = {"folder_id": "f", "delivery": {"files": []}, **fields}
    return call(broker, "drafting_job_record", uid=0, job_id=job_id, state=state, fields=fields)


def _first_revision(broker, delivered) -> str:
    draft = submit(broker, DRAFT_REF, "Please draft the responses.")["job_id"]
    record(broker, draft, "running")
    record(broker, draft, "delivered")
    delivered.append(draft)
    first = submit(broker, "<change-one@mail.firm.example>")
    assert first["accepted"] and first["mode"] == "revise", first
    record(broker, first["job_id"], "running")
    return first["job_id"]


@pytest.mark.parametrize(
    "ending",
    [
        {"reason": "stopped_by_smd: taken over by hand"},
        {"reason": "held_for_smd: the brief reads past its rule"},
        {"reason": "runner_error: render", "delivery": {"files": [], "uploads_started": True}},
        {"reason": "runner_error: render", "owed": True},
    ],
    ids=["stopped_by_smd", "held_for_smd", "uploads_started", "owed_item"],
)
def test_a_change_waits_for_the_revision_smd_still_owes_never_runs_on_the_older_version(seat, ending) -> None:
    """FALSIFIER: drop ``_owed_revision`` from ``_collisions`` and the second
    change queues a fresh revision of the original draft, filing a version that
    lacks the first change the attorney is still owed."""
    broker, db, writer, delivered = seat
    first = _first_revision(broker, delivered)
    fields = {k: v for k, v in ending.items() if k != "owed"}
    record(broker, first, "failed", **fields)
    if ending.get("owed"):
        assert smd_owed.record(db, writer.append, smd_owed.KIND_DRAFTING, "<x@y>", f"redo job {first} by hand")
    second = submit(broker, "<change-two@mail.firm.example>", "Also change response 5.")
    assert second["accepted"] is True and second["state"] == "waiting", second
    assert second["waiting_for"] == first
    assert [w["request_ref"] for w in drafting_waiting.waiting_on(broker.drafting.ledger, first)] == [
        "<change-two@mail.firm.example>"
    ]


def test_an_unowed_failure_or_one_a_later_delivery_followed_does_not_hold_a_change(seat) -> None:
    """The bound: a failure of our machinery SMD does not owe (resumable, the
    firm told nothing) and a failure a later delivery came after are history.
    FALSIFIER: count every failed revision and every later change on the
    matter waits on a job nobody will finish."""
    broker, _db, _writer, delivered = seat
    first = _first_revision(broker, delivered)
    record(broker, first, "failed", reason="runner_error: render")
    second = submit(broker, "<change-two@mail.firm.example>")
    assert second["accepted"] and second["state"] == "submitted", second


def test_a_stopped_revision_recorded_as_getting_no_hand_filing_does_not_hold_a_change(seat) -> None:
    broker, _db, writer, delivered = seat
    first = _first_revision(broker, delivered)
    record(broker, first, "failed", reason="stopped_by_smd: withdrawn")
    meta = json.dumps({"job_id": first, "reason": "withdrawn"})
    writer.append({"action_type": "HAND_FILING_NONE", "actor": "root", "actor_role": "smd", "metadata": meta})
    got = submit(broker, "<change-two@mail.firm.example>")
    assert got["accepted"] and got["state"] == "submitted", got


def test_a_stopped_revision_a_later_delivery_followed_does_not_hold_a_change(seat) -> None:
    """FALSIFIER: drop the later-delivery bound and a change waits on a
    stopped job whose work a newer filed version already carries."""
    broker, _db, _writer, delivered = seat
    first = _first_revision(broker, delivered)
    record(broker, first, "failed", reason="stopped_by_smd: redone as a new job")
    conn = broker.drafting.ledger._connect()
    with conn:
        _job(conn, "01JREDONEAAAAAAAAAAAAAAAAA", "2099-01-01T00:00:00Z")
    conn.close()
    got = submit(broker, "<change-two@mail.firm.example>")
    assert got["accepted"] and got["state"] == "submitted", got


# -- G2a: the newest delivery is the newest proof --------------------------------
def _job(conn, jid: str, created: str) -> None:
    conn.execute(
        "INSERT INTO drafting_jobs (id, created_at, updated_at, state, matter_id, matter_number, file_to_matter_id, "
        "document_class, requester, request_ref, envelope_digest) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (jid, created, created, "delivered", MATTER["id"], MATTER["number"], MATTER["id"], "discovery_response",
         ADMIN, f"<{jid}@mail.firm.example>", "d" * 64),
    )  # fmt: skip


def test_a_version_smd_filed_by_hand_last_is_the_newest_delivery(tmp_path) -> None:
    """The job SMD delivered by hand was made first (its created_at is older),
    but its proof was written last. FALSIFIER: order by created_at and the
    revision starts from the version the hand filing replaced."""
    db = str(tmp_path / "audit.db")
    writer = LedgerWriter(db)
    ledger = DraftingLedger(db, tmp_path / "q")
    conn = ledger._connect()
    with conn:
        _job(conn, "01JHANDAAAAAAAAAAAAAAAAAAA", "2026-11-20T10:00:00Z")
        _job(conn, "01JOPERATORBBBBBBBBBBBBBBB", "2026-11-25T10:00:00Z")
    conn.close()
    for jid in ("01JOPERATORBBBBBBBBBBBBBBB", "01JHANDAAAAAAAAAAAAAAAAAAA"):
        meta = json.dumps({"lane": "drafting", "job_id": jid, "files": []})
        writer.append({"action_type": "DELIVERY_PROVEN", "actor": "b", "actor_role": "broker", "metadata": meta})
    got = [r["id"] for r in ledger.delivered_on_matter(MATTER["id"], "discovery_response")]
    assert got == ["01JHANDAAAAAAAAAAAAAAAAAAA", "01JOPERATORBBBBBBBBBBBBBBB"]


def test_without_an_audit_table_the_order_is_by_when_made(tmp_path) -> None:
    ledger = DraftingLedger(str(tmp_path / "audit.db"), tmp_path / "q")
    conn = ledger._connect()
    with conn:
        _job(conn, "01JOLDAAAAAAAAAAAAAAAAAAAA", "2026-11-20T10:00:00Z")
        _job(conn, "01JNEWBBBBBBBBBBBBBBBBBBBB", "2026-11-25T10:00:00Z")
        assert not conn.execute("SELECT 1 FROM sqlite_master WHERE name='audit_log'").fetchone()
    conn.close()
    got = [r["id"] for r in ledger.delivered_on_matter(MATTER["id"], "discovery_response")]
    assert got == ["01JNEWBBBBBBBBBBBBBBBBBBBB", "01JOLDAAAAAAAAAAAAAAAAAAAA"]


# -- G2b: one document, one file id ------------------------------------------------
NEWER, OLDER = "01JNEWERAAAAAAAAAAAAAAAAAA", "01JOLDERBBBBBBBBBBBBBBBBBB"
FORM = "Responses to Form Interrogatories, Set One.docx"
SPECIAL = "Responses to Special Interrogatories, Set One.docx"


def _f(fid: str, name: str) -> dict:
    return {"role": "draft", "file_id": fid, "name": name, "size": 100, "sha256": "a" * 64}


def _rows(*jids: str) -> list[dict]:
    return [{"id": j, "folder_id": "folder-0001", "delivery_json": "{}"} for j in jids]


def test_a_document_refiled_under_a_new_id_is_revised_once_from_the_newest_proof() -> None:
    """FALSIFIER: de-duplicate by file id alone and the old id is revised too,
    a second version of a document the firm already replaced."""
    db = SimpleNamespace(proven_files={NEWER: [_f("new-0001", FORM)],
                                       OLDER: [_f("old-0001", FORM.lower()), _f("old-0002", SPECIAL)]}.get)  # fmt: skip
    block, bad = ru.collect(db, _rows(NEWER, OLDER), lambda r: True)
    assert bad == "" and block is not None
    assert sorted((u["file_id"], u["prior_job_id"]) for u in block["units"]) == [
        ("new-0001", NEWER),
        ("old-0002", OLDER),
    ]


def test_two_ids_for_one_document_in_one_delivery_stop_for_smd() -> None:
    db = SimpleNamespace(proven_files={NEWER: [_f("a-0001", FORM), _f("a-0002", " " + FORM)]}.get)
    assert ru.collect(db, _rows(NEWER), lambda r: True) == (None, NEWER)


def test_two_sets_of_one_kind_are_two_documents() -> None:
    db = SimpleNamespace(proven_files={NEWER: [_f("a-0001", SPECIAL), _f("a-0002", SPECIAL.replace("One", "Two"))]}.get)
    block, _bad = ru.collect(db, _rows(NEWER), lambda r: True)
    assert block is not None and len(block["units"]) == 2


def test_the_route_reads_the_same_name_rule() -> None:
    from workspace_broker import drafting_route

    assert drafting_route._stem is ru.stem


@pytest.mark.parametrize(
    ("state", "fields", "kept"),
    [
        ("delivered", {"by": "smd:pat"}, {"by": "smd:pat"}),
        ("delivered", {"finished_by": "operator"}, {"finished_by": "operator"}),
        ("delivered", {"by": "pat"}, {}),  # never a name without SMD's mark
        ("delivered", {"by": "smd:pat\nthe client said"}, {}),  # the audit row carries no text
        ("failed", {"by": "smd:pat"}, {}),
    ],
)
def test_who_filed_a_version_reaches_its_delivered_row_only(state, fields, kept) -> None:
    from workspace_broker import drafting_finish

    left = dict(fields)
    assert drafting_finish.take_finished_by(state, left) == kept
    assert "by" not in left and "finished_by" not in left  # never a ledger column
