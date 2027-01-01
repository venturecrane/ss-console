"""Work SMD owes a firm person, recorded by the broker in the step it arose
(owner's ruling, 2026-11-19; ``workspace_broker/smd_owed.py``).

Every value is invented.
"""

from __future__ import annotations

import json
import sqlite3

import pytest

from workspace_broker import email_ref, smd_owed
from workspace_broker.tests.test_drafting_verbs import (  # noqa: F401 - pytest finds the imported fixture by name
    AGENT_UID,
    _envelope,
    call,
    seat,
    submit,
)

THIRD_MATTER = "5d7c1c55-0e0b-4a55-9a3e-0c4a5d1e2f30"
ASKING = "<CAhelp9q@mail.firm.example>"
REQUEST = "<CA1x2y3z@mail.firm.example>"


@pytest.fixture
def owed_seat(seat):
    broker, db, yaml_path, queue = seat
    broker.audit_db_path = db
    return broker, db, yaml_path, queue


def _alerts(db: str) -> list[dict]:
    conn = sqlite3.connect(db)
    try:
        rows = conn.execute("SELECT metadata FROM audit_log WHERE action_type = 'DELIVERY_PROOF_FAILED'").fetchall()
    finally:
        conn.close()
    return [json.loads(r[0]) for r in rows if json.loads(r[0]).get("code") == smd_owed.CODE]


def _open(db: str) -> list[dict]:
    return smd_owed.open_items(db)["owed"]


def _refuse_on_our_side(broker):
    return submit(broker, file_to={"id": THIRD_MATTER, "number": "900203"})


def test_an_our_side_refusal_is_recorded_in_the_same_step_and_says_so(owed_seat) -> None:
    """FALSIFIER: drop the record, and the overlay would tell the attorney it is
    with us while nothing tells SMD."""
    broker, db, _yaml, _q = owed_seat
    out = _refuse_on_our_side(broker)
    assert out["code"] == "filing_target" and out["smd_told"] is True
    (alert,) = _alerts(db)
    (row,) = _open(db)
    assert alert["task_id"] == row["id"] and alert["kind"] == row["kind"] == smd_owed.KIND_DRAFTING
    assert row["request_ref"] == REQUEST and row["refusal_code"] == "filing_target"
    assert "envelope_json" not in row  # the open read carries no request text


def test_a_firm_side_refusal_records_nothing(owed_seat) -> None:
    broker, db, _yaml, _q = owed_seat
    out = submit(broker, requested_by="staff@firm.example")
    assert out["code"] == "not_admin" and "smd_told" not in out
    assert _alerts(db) == [] and _open(db) == []


def test_a_record_that_cannot_be_written_says_smd_was_not_told(owed_seat) -> None:
    broker, _db, _yaml, _q = owed_seat

    def dead(_row):
        raise sqlite3.OperationalError("disk I/O error")

    broker.drafting._audit_append = dead
    assert _refuse_on_our_side(broker)["smd_told"] is False


def test_a_malformed_call_is_the_models_to_correct_once_then_owed(owed_seat) -> None:
    """Review 2026-11-19: envelope_invalid was owed on the first try, so the
    firm was acknowledged, the model corrected its call, a task ran, and the
    owed item said to draft it by hand. FALSIFIER: owe the first attempt."""
    broker, db, _yaml, _q = owed_seat
    bad = {**_envelope(), "document_class": "sonnet"}
    first = call(broker, "drafting_task_submit", envelope=bad)
    assert first["code"] == "envelope_invalid" and first["correct_call"] is True
    assert "smd_told" not in first and _open(db) == []
    again = call(broker, "drafting_task_submit", envelope=bad)
    assert again["smd_told"] is True and len(_open(db)) == 1


def test_a_task_accepted_later_for_the_same_request_closes_the_owed_item(owed_seat, tmp_path) -> None:
    """FALSIFIER: leave it open and the triage says "draft it by hand" while
    the task drafts it: two drafts."""
    broker, db, _yaml, _q = owed_seat
    _refuse_on_our_side(broker)
    assert len(_open(db)) == 1
    assert submit(broker)["accepted"] is True  # the same email and class, corrected
    assert _open(db) == []


def test_the_agent_records_a_help_question_keyed_on_its_email(owed_seat) -> None:
    broker, db, _yaml, _q = owed_seat
    out = call(broker, "smd_owed_record", pid=1, uid=AGENT_UID, kind="help_question", request_ref=ASKING)
    assert out["ok"] and out["smd_told"] is True
    (alert,) = _alerts(db)
    assert (alert["kind"], alert["request_ref"], alert["work_kind"]) == ("help_question", ASKING, "operator")
    assert [r["kind"] for r in _open(db)] == ["help_question"]
    with pytest.raises(Exception):
        smd_owed.record_verb(broker, "smd_owed_record", {"kind": "drafting_refused", "request_ref": ASKING}, 1, 0)
    broker.ledger = None
    assert smd_owed.record_verb(broker, "x", {"kind": "help_question", "request_ref": ASKING}, 1, 0) == {
        "ok": True,
        "smd_told": False,
    }


def test_a_reply_that_left_the_person_waiting_is_owed_once_per_email(owed_seat) -> None:
    """2026-11-25: a "Let me look into that" reply wrote no owed item and sat 19
    hours. FALSIFIER: drop the reply_not_fulfilled branch and the verb refuses
    the kind (no row); drop the open-item check and the second reply to the
    same email writes a second row."""
    broker, db, _yaml, _q = owed_seat
    out = call(
        broker,
        "smd_owed_record",
        pid=1,
        uid=AGENT_UID,
        kind="reply_not_fulfilled",
        request_ref=REQUEST,
        code="looking_into",
    )
    assert out == {"ok": True, "smd_told": True}
    (row,) = _open(db)
    assert (row["kind"], row["request_ref"], row["refusal_code"]) == ("reply_not_fulfilled", REQUEST, "looking_into")
    (alert,) = _alerts(db)
    assert alert["kind"] == "reply_not_fulfilled" and alert["task_id"] == row["id"]
    again = call(
        broker,
        "smd_owed_record",
        pid=1,
        uid=AGENT_UID,
        kind="reply_not_fulfilled",
        request_ref=REQUEST,
        code="cannot_find",
    )
    assert again["smd_told"] is True and len(_open(db)) == 1 and len(_alerts(db)) == 1


def test_a_reply_not_fulfilled_after_an_open_help_question_adds_nothing(owed_seat) -> None:
    broker, db, _yaml, _q = owed_seat
    call(broker, "smd_owed_record", pid=1, uid=AGENT_UID, kind="help_question", request_ref=ASKING)
    out = call(
        broker,
        "smd_owed_record",
        pid=1,
        uid=AGENT_UID,
        kind="reply_not_fulfilled",
        request_ref=ASKING,
        code="Bad Code!",
    )
    assert out["smd_told"] is True and [r["kind"] for r in _open(db)] == ["help_question"]
    # A code outside the stamp's shape is kept as "other", never as given.
    assert smd_owed.owe_not_fulfilled(db, broker.ledger.append, REQUEST, "Bad Code!")
    assert {r["refusal_code"] for r in _open(db) if r["request_ref"] == REQUEST} == {"other"}


def test_a_rule_not_recorded_is_the_agents_and_an_install_failure_is_the_brokers(owed_seat) -> None:
    """2026-11-20: the person is told "is not recorded yet. I'm looking into
    it" only once this row exists; an install that fails after "recorded" is
    the broker's own (own_rule_verbs). Both are listed for the triage."""
    broker, db, _yaml, _q = owed_seat
    out = call(broker, "smd_owed_record", pid=1, uid=AGENT_UID, kind="rule_not_recorded", request_ref=ASKING)
    assert out["ok"] and out["smd_told"] is True
    with pytest.raises(Exception):
        smd_owed.record_verb(broker, "x", {"kind": "rule_install_failed", "request_ref": ASKING}, 1, 0)
    assert smd_owed.record(db, broker.ledger.append, smd_owed.KIND_INSTALL, ASKING, "rule 1a1a1a1a failed")
    assert sorted(r["kind"] for r in _open(db)) == ["rule_install_failed", "rule_not_recorded"]


@pytest.mark.parametrize("session", ["agent:main:telegram:dm:7001", "20261230_x1"])
def test_a_rule_said_in_a_chat_is_recorded_by_its_session_and_nothing_else_is(owed_seat, session) -> None:
    """FALSIFIER: the broker refused every reference but an email's, so SMD was never told of it."""
    broker, db, _yaml, _q = owed_seat
    ref = f"{email_ref.CHAT_REF}{session}"
    for detail in ("one", "one", "two"):
        out = call(broker, "smd_owed_record", pid=1, uid=AGENT_UID, kind="rule_stated", request_ref=ref, detail=detail)
        assert out["ok"] and out["smd_told"] is True
    assert [(r["kind"], r["request_ref"]) for r in _open(db)] == [("rule_stated", ref)] * 2
    for kind, bad in (("help_question", ref), ("rule_stated", session), ("rule_stated", "session:a b")):
        with pytest.raises(ValueError):
            smd_owed.record_verb(broker, "x", {"kind": kind, "request_ref": bad}, 1, 0)


@pytest.mark.parametrize("again", [ASKING, ASKING.strip("<>")])
def test_the_same_rule_told_again_under_either_spelling_of_its_email_is_one_item(owed_seat, again) -> None:
    """The row is keyed on the id in its brackets. FALSIFIER: compare the id as it was sent, and SMD is told twice."""
    broker, db, _yaml, _q = owed_seat
    for ref in (ASKING.strip("<>"), again):
        out = call(broker, "smd_owed_record", pid=1, uid=AGENT_UID, kind="rule_stated", request_ref=ref, detail="one")
        assert out["ok"] and out["smd_told"] is True
    assert len(_open(db)) == 1


@pytest.mark.parametrize("kind", [smd_owed.KIND_RULE, smd_owed.KIND_NEEDS_PERSON])
def test_a_rule_to_record_is_smds_own_task_and_pages_nobody(owed_seat, kind) -> None:
    """Captain, 2026-12-02: a firm person who states a rule is told once "Got
    it, we'll do it that way from now on." and waits on nothing. Recording it is
    SMD's own task: kept and listed by the open read, so it is never lost; its
    audit row names its kind, which the heartbeat does not send up
    (``test_heartbeat`` ``test_a_rule_to_record_pages_nobody...``); and it never
    stands in for a reply the same email is owed. FALSIFIER: count
    ``rule_needs_person`` in ``_open_for`` and the could-not reply is lost."""
    broker, db, _yaml, _q = owed_seat
    assert kind in smd_owed.INTERNAL_KINDS
    assert smd_owed.record(db, broker.ledger.append, kind, ASKING, "rule stated; record it by hand")
    assert [r["kind"] for r in _open(db)] == [kind]
    assert [a["kind"] for a in _alerts(db)] == [kind]
    # A could-not reply to the same email is still owed, on its own row.
    assert smd_owed.owe_not_fulfilled(db, broker.ledger.append, ASKING, "looking_into")
    assert sorted(r["kind"] for r in _open(db)) == sorted([kind, smd_owed.KIND_NOT_FULFILLED])


def test_the_open_read_has_no_lookback_and_lists_owed_served_sets(owed_seat) -> None:
    """Review 2026-11-19: owed work fell off the triage after the 192-hour
    ledger window. FALSIFIER: read the audit window instead of the table."""
    broker, db, _yaml, _q = owed_seat
    _refuse_on_our_side(broker)
    conn = sqlite3.connect(db)
    try:
        with conn:
            conn.execute("UPDATE smd_owed SET created_at='2026-01-02T00:00:00.000Z'")
            conn.execute(
                "INSERT INTO drafting_tasks (id, created_at, updated_at, state, matter_id, matter_number, "
                "file_to_matter_id, document_class, requester, request_ref, envelope_digest, delivery_json) "
                "VALUES ('01JSERVEDAAAAAAAAAAAAAAAAA','t','t','delivered','m','900201','m','discovery_response',"
                "'admin@firm.example','<CAsrv@mail.firm.example>','d',?)",
                (json.dumps({"served_sets": [{"set": "RFP 1", "status": "owed", "told": True}]}),),
            )
    finally:
        conn.close()
    out = call(broker, "smd_owed_open", pid=1, uid=AGENT_UID)
    assert [r["created_at"] for r in out["owed"]] == ["2026-01-02T00:00:00.000Z"]
    (task,) = out["owed_tasks"]
    assert task["id"] == "01JSERVEDAAAAAAAAAAAAAAAAA" and task["message_ref"] == "<CAsrv@mail.firm.example>"


def test_staff_open_a_refused_request_as_a_failed_task_and_a_rerun_finishes_it(owed_seat, tmp_path) -> None:
    """Nothing else could record a hand delivery for a request that never became
    a task: deliver_by_smd needs a ledger row and a task dir."""
    broker, db, _yaml, _q = owed_seat
    _refuse_on_our_side(broker)
    (row,) = _open(db)
    tasks = tmp_path / "jobs"
    owed_id = smd_owed.open_task(db, str(tasks), row["id"])
    status = broker.drafting.ledger.read(owed_id)
    assert status["state"] == "failed" and status["request_ref"] == REQUEST
    env = json.loads((tasks / owed_id / "envelope.json").read_text())
    assert (env["task_id"], env["requester"], env["message_ref"]) == (owed_id, "admin@firm.example", REQUEST)
    # A part-way failure (the daemon state lost) is finished by running again.
    (tasks / owed_id / "daemon.json").unlink()
    assert smd_owed.open_task(db, str(tasks), owed_id) == owed_id
    assert json.loads((tasks / owed_id / "daemon.json").read_text())["state"] == "failed"
    conn = sqlite3.connect(db)
    try:
        with conn:
            conn.execute("UPDATE drafting_tasks SET state='delivered' WHERE id=?", (owed_id,))
    finally:
        conn.close()
    with pytest.raises(ValueError):
        smd_owed.open_task(db, str(tasks), owed_id)
    assert _open(db) == []  # delivered: no longer owed
    # typed from a runbook or an alert of this release or of the one before (review 2026-12-30)
    for word, folder in (("open-task", "--tasks-dir"), ("open-job", "--jobs-dir"), ("open-job", "--tasks-dir")):
        assert smd_owed.main([word, "01JNOTRECORDEDXXXXXXXXXXXX", "--db", db, folder, str(tasks)]) == 2


def test_a_task_on_another_matter_from_the_same_email_leaves_the_owed_item_open(owed_seat) -> None:
    """Review 2026-11-19: one email asking for the same kind of document on two
    matters, the first refused on our side and the second accepted; the second
    task closed the first's owed item and SMD never saw it. FALSIFIER: match on
    the email and class alone."""
    from workspace_broker.tests.test_drafting_verbs import OTHER_MATTER

    broker, db, _yaml, _q = owed_seat
    _refuse_on_our_side(broker)
    second = submit(broker, matter={"id": OTHER_MATTER, "number": "900202"}, request_ref=REQUEST)
    assert second["accepted"] is True
    assert [r["matter_number"] for r in _open(db)] == ["900201"]


def test_an_envelope_with_no_request_ref_is_always_the_models_to_correct(owed_seat) -> None:
    """Review 2026-11-19: keyed on "", only the first ref-less envelope ever got
    correct_call and every later one was owed with no email to answer.
    FALSIFIER: key the attempt mark on the empty ref."""
    broker, db, _yaml, _q = owed_seat
    for _ in range(3):
        out = call(broker, "drafting_task_submit", envelope={**_envelope(), "request_ref": ""})
        assert out["code"] == "envelope_invalid" and out["correct_call"] is True
    assert _open(db) == []
