"""The ``records_job_submit`` broker verb (records_verbs.py): who may ask, the hand-over to the firm's
workspace, and the one item SMD is given when a request was not handed over."""

from __future__ import annotations

import base64
import hashlib
import importlib.util
import json
import sqlite3
import sys
import threading
from pathlib import Path

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from workspace_broker import handover, records_verbs, smd_owed, verbs
from workspace_broker.audit_ledger import LedgerWriter
from workspace_broker.records_verbs import staff_list
from workspace_broker.server import Broker

GATEWAY_PID = 4242
AGENT_UID = 10000
STAFF = "chris@firm.example"
REF = "AAMkAGI2TG93AAA=" + "x" * 40
RFC = "<CArecords-1@mail.firm.example>"

YAML = """
matter_file_delivery:
  recipients:
    - '@firm.example'
    - Outside.Paralegal@other.example
personas:
  - slug: operator
    skills:
      - name: matter-records
        initiation: {{manual: {manual}, scheduled: false, webhook: false}}
        enabled: {enabled}
"""


@pytest.fixture
def seat(tmp_path, monkeypatch):
    db = str(tmp_path / "audit.db")
    yaml_path = tmp_path / "customer.yaml"
    yaml_path.write_text(YAML.format(manual="true", enabled="true"))
    broker = Broker.__new__(Broker)
    broker.gateway_pid = GATEWAY_PID
    broker.agent_uid = AGENT_UID
    broker.customer_path = yaml_path
    broker.ledger = LedgerWriter(db)
    broker.audit_db_path = db
    broker.escalation_ledger_path = None
    broker._escalation_lock = threading.Lock()
    monkeypatch.setattr(handover, "switched_on", lambda: frozenset({handover.REQUEST}))
    return {"broker": broker, "db": db, "yaml": yaml_path, "tmp": tmp_path}


@pytest.fixture
def off(monkeypatch):
    """The seat's switch for handing requests over is off."""
    monkeypatch.setattr(handover, "switched_on", frozenset)


def submit(broker, *, pid=GATEWAY_PID, uid=AGENT_UID, **over):
    env = {
        "trigger": "request",
        "requester": STAFF,
        "message_ref": REF,
        "internet_message_id": RFC,
        "request_text": "Please send the ER records and the imaging.",
        "matter_id": "100123",
    }
    env = {k: v for k, v in {**env, **over}.items() if v is not None}
    return broker.handle({"action": "records_job_submit", "envelope": env}, peer_pid=pid, peer_uid=uid)


def owed(db: str) -> list[dict]:
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    try:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE name='smd_owed'").fetchone():
            return []
        return [dict(r) for r in conn.execute("SELECT * FROM smd_owed ORDER BY created_at")]
    finally:
        conn.close()


def pages(db: str) -> list[dict]:
    """The audit rows that page SMD about an owed item."""
    conn = sqlite3.connect(db)
    try:
        rows = conn.execute("SELECT metadata FROM audit_log WHERE action_type = ?", (smd_owed.AUDIT_TYPE,)).fetchall()
    finally:
        conn.close()
    return [json.loads(r[0]) for r in rows]


def test_a_staff_request_is_handed_to_the_workspace_and_no_job_is_made(seat):
    """FALSIFIER: leave records off ``straight_to_workspace`` and SMD gets it instead."""
    got = submit(seat["broker"])
    assert got["accepted"] is False and got["code"] == "handed_to_workspace" and got["handed_to_workspace"] is True
    (row,) = owed(seat["db"])
    env = json.loads(row["envelope_json"])
    assert env["lane"] == "records" and "imaging" in env["request_text"] and env["matter"]["number"] == "100123"
    assert row["reason"] == handover.REQUEST and pages(seat["db"]) == []
    conn = sqlite3.connect(seat["db"])
    assert conn.execute("SELECT 1 FROM sqlite_master WHERE name LIKE 'records%'").fetchall() == []
    conn.close()


def test_the_same_email_submitted_twice_is_one_row(seat):
    assert submit(seat["broker"])["handed_to_workspace"] and submit(seat["broker"])["handed_to_workspace"]
    assert len(owed(seat["db"])) == 1


# ---- the safeguards, handing or not ------------------------------------------------------------


@pytest.mark.parametrize(
    "who", ["stranger@nowhere.example", "chris@firm.example.evil.example", "chris@notfirm.example"]
)
def test_a_requester_off_the_recipients_list_is_refused(seat, who):
    out = submit(seat["broker"], requester=who)
    assert out == {"ok": True, "accepted": False, "reason": records_verbs.NOT_STAFF} and owed(seat["db"]) == []


@pytest.mark.parametrize("who", ["Anyone@Firm.example", "outside.paralegal@other.example"])
def test_a_domain_or_exact_recipient_is_accepted(seat, who):
    assert submit(seat["broker"], requester=who)["handed_to_workspace"] is True


@pytest.mark.parametrize(
    ("manual", "enabled", "why"),
    [("true", "false", records_verbs.NOT_ENABLED), ("false", "true", records_verbs.NOT_BY_REQUEST)],
)
def test_a_disabled_or_unswitched_skill_is_refused(seat, manual, enabled, why):
    seat["yaml"].write_text(YAML.format(manual=manual, enabled=enabled))
    assert submit(seat["broker"])["reason"] == why and owed(seat["db"]) == []


@pytest.mark.parametrize("text", ["personas: []\n", "personas: [\n"])
def test_an_unlisted_skill_or_an_unreadable_config_is_refused(seat, text):
    seat["yaml"].write_text(text)
    assert submit(seat["broker"])["reason"] == records_verbs.NOT_ENABLED


@pytest.mark.parametrize(
    "over",
    [
        {"extra": "x"},
        {"request_text": None},
        {"request_text": "  "},
        {"trigger": "schedule"},
        {"requester": "not an address"},
        {"message_ref": "short"},
        {"internet_message_id": "not an id"},
        {"matter_id": "<b>"},
        {"subject": "x" * 999},
    ],
)
def test_a_malformed_envelope_is_refused_and_nothing_is_recorded(seat, over):
    out = submit(seat["broker"], **over)
    assert out["accepted"] is False and out["reason"] and owed(seat["db"]) == []


def test_the_staff_list_reads_as_the_overlays_does(monkeypatch):
    overlay = Path(__file__).resolve().parents[2] / "hermes-smd-overlay"
    monkeypatch.syspath_prepend(str(overlay))
    spec = importlib.util.spec_from_file_location("_mfr", overlay / "shared" / "matter_file_reply.py")
    mod = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, mod)
    spec.loader.exec_module(mod)
    doc = yaml.safe_load(YAML.format(manual="true", enabled="true"))
    assert staff_list(doc) == mod.staff_list(doc) and staff_list({}) == mod.staff_list({})


# ---- not handed over: one item for SMD, and silence ------------------------------------------------


def test_with_the_switch_off_smd_gets_one_item_and_one_page(seat, off):
    """FALSIFIER: drop ``_held`` from ``records_owed.owe`` and the second submit pages again."""
    got = submit(seat["broker"])
    assert got == {"ok": True, "accepted": False, "code": "with_smd", "smd_told": True}
    assert submit(seat["broker"])["smd_told"] is True
    (row,) = owed(seat["db"])
    assert (row["kind"], row["request_ref"], row["matter_number"], row["reason"]) == (
        smd_owed.KIND_RECORDS, RFC, "100123", "",
    )  # fmt: skip
    assert len(pages(seat["db"])) == 1 and "imaging" not in json.dumps(pages(seat["db"]))


def test_a_closed_item_is_not_opened_and_paged_again_for_the_same_email(seat, off):
    submit(seat["broker"])
    conn = sqlite3.connect(seat["db"])
    with conn:
        conn.execute("UPDATE smd_owed SET closed_at = '2026-12-25T00:00:00.000Z', closed_why = 'answered'")
    conn.close()
    submit(seat["broker"])
    assert len(owed(seat["db"])) == 1 and len(pages(seat["db"])) == 1


def test_an_email_with_no_rfc_id_is_smds_keyed_on_the_transports_id(seat):
    """The workspace finds an email by its RFC id, so one without it cannot be handed over."""
    assert submit(seat["broker"], internet_message_id="")["code"] == "with_smd"
    assert [r["request_ref"] for r in owed(seat["db"])] == [REF]


def test_the_item_recorded_for_the_same_email_under_either_id_is_not_doubled(seat, off):
    """Recorded on the transport's id (no RFC id that time), then submitted with both ids."""
    submit(seat["broker"], internet_message_id="")
    assert submit(seat["broker"])["smd_told"] is True
    assert [r["request_ref"] for r in owed(seat["db"])] == [REF] and len(pages(seat["db"])) == 1


OTHERS = sorted(k for k in smd_owed._LANE if k not in smd_owed.INTERNAL_KINDS | {smd_owed.KIND_RECORDS})


@pytest.mark.parametrize("ref", [RFC, REF])
@pytest.mark.parametrize("kind", OTHERS)
def test_an_open_item_of_another_kind_does_not_stand_for_the_papers(seat, off, kind, ref):
    """FALSIFIER: skip on any open item for the email and the papers are owed nowhere once that item closes."""
    assert smd_owed.record(seat["db"], seat["broker"].ledger.append, kind, ref, "something else it asked")
    assert submit(seat["broker"])["smd_told"] is True and submit(seat["broker"])["smd_told"] is True
    assert sorted(r["kind"] for r in owed(seat["db"])) == sorted([kind, smd_owed.KIND_RECORDS])


def test_a_draft_refused_then_papers_in_one_email_are_each_owed_and_the_draft_closes_only_its_own(seat):
    """The switch is on: the refused draft keeps the email from the workspace, so the papers are SMD's too, and
    stay SMD's when a corrected draft is accepted."""
    append = seat["broker"].ledger.append
    draft = {"document_class": "memo", "matter_number": "100123", "refusal_code": "not_a_handed_code"}
    assert smd_owed.record(seat["db"], append, smd_owed.KIND_DRAFTING, RFC, "a draft was refused", **draft)
    got = submit(seat["broker"])
    assert (got["code"], got["smd_told"]) == ("with_smd", True)
    assert smd_owed.close_for_job(seat["db"], RFC, "memo", "100123", "job-1") == 1
    assert [r["kind"] for r in owed(seat["db"]) if r["closed_at"] is None] == [smd_owed.KIND_RECORDS]


def test_an_open_hand_over_row_holds_the_email_and_a_closed_one_does_not(seat, monkeypatch):
    """The workspace has the whole email, the papers with it."""
    assert submit(seat["broker"])["handed_to_workspace"] is True
    monkeypatch.setattr(handover, "switched_on", frozenset)
    assert submit(seat["broker"])["smd_told"] is True and len(owed(seat["db"])) == 1
    conn = sqlite3.connect(seat["db"])
    with conn:
        conn.execute("UPDATE smd_owed SET closed_at = '2026-12-25T00:00:00.000Z', closed_why = 'delivered'")
    conn.close()
    assert submit(seat["broker"])["smd_told"] is True
    assert [r["kind"] for r in owed(seat["db"])][1:] == [smd_owed.KIND_RECORDS]


def test_a_row_that_could_not_be_opened_is_smds(seat, monkeypatch):
    from workspace_broker import job_intake

    monkeypatch.setattr(job_intake, "hand", lambda *_a, **_k: None)
    assert submit(seat["broker"])["code"] == "with_smd" and len(pages(seat["db"])) == 1


def test_when_nothing_could_be_recorded_the_answer_says_so(seat, off):
    seat["broker"].ledger = None
    assert submit(seat["broker"]) == {"ok": True, "accepted": False, "code": "with_smd", "smd_told": False}


# ---- the verb table and the spool -----------------------------------------------------------------


def test_the_submit_is_the_gateways_alone_and_the_only_records_job_verb(seat):
    """FALSIFIER: admit the agent uid and an execute_code child could ask for a firm's papers."""
    gates = {v.name: v.auth for v in verbs.VERBS if v.name.startswith("records_job")}
    assert gates == {"records_job_submit": frozenset({verbs.GATEWAY})}
    for pid, uid in ((1, 0), (7, AGENT_UID)):
        with pytest.raises(PermissionError):
            submit(seat["broker"], pid=pid, uid=uid)


def test_the_parity_assert_fires_when_a_row_is_missing(monkeypatch):
    """The import-time parity check exists and fails on a mismatch."""
    monkeypatch.setattr(records_verbs, "VERBS", (*records_verbs.VERBS, "records_job_extra"))
    spec = importlib.util.spec_from_file_location("workspace_broker._verbs_probe", verbs.__file__)
    mod = importlib.util.module_from_spec(spec)
    mod.__package__ = "workspace_broker"
    monkeypatch.setitem(sys.modules, spec.name, mod)
    with pytest.raises(RuntimeError, match="records rows"):
        spec.loader.exec_module(mod)


def _put_request(data: bytes) -> dict:
    return {
        "action": "attachment_put",
        "payload": {
            "offset": 0,
            "chunk_b64": base64.b64encode(data).decode(),
            "final": True,
            "sha256": hashlib.sha256(data).hexdigest(),
        },
    }


@pytest.mark.parametrize(("pid", "uid"), [(1, 0), (GATEWAY_PID, AGENT_UID)])
def test_attachment_put_admits_root_and_the_gateway(seat, pid, uid):
    data = b"%PDF-1.4 cut"
    out = verbs.dispatch(seat["broker"], _put_request(data), pid, uid)
    assert out["ok"] and (seat["tmp"] / "attachment-spool" / f"{out['handle']}.bin").read_bytes() == data


def test_attachment_put_refuses_the_agent_uid_off_the_gateway(seat):
    with pytest.raises(PermissionError):
        verbs.dispatch(seat["broker"], _put_request(b"%PDF-1.4 x"), 7, AGENT_UID)
    assert not (seat["tmp"] / "attachment-spool").exists() or not list((seat["tmp"] / "attachment-spool").glob("*"))
