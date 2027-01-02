"""Each kind's REAL submit envelope reaches the firm's workspace at intake (workspace_broker/task_intake.py).

The envelopes here are not written by the test: each one is the dict the kind's own tool builds and hands the
broker client (medchron, demand, drafting, records), captured and passed to the broker's intake as the gateway's
submit would be. The 12-15 miss: the records tool writes the email's id as ``internet_message_id`` and the
matter number as ``matter_id``, the intake read only ``request_ref``, and every records request took the seat's
own route while the intake's tests, built on one invented envelope, passed. Every value is invented."""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import pytest
from core.gatekeeper import inbound

from tests.conftest import load_plugin

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from workspace_broker import (  # noqa: E402 - after the operator tree is on the path
    handed,
    task_intake,
)

IMID = "<CAintake-envelope@mail.firm.example>"
ASKER = "paralegal@firm.example"
WORDS = "Invented words: please do this on matter 9999-INV."
NUMBER = "9999-INV"
GATEWAY = 4242
WORK_KINDS = ("medchron", "demand", "drafting", "records", "litigation")

ORIGIN = inbound.InboundOrigin(
    sender_address=ASKER,
    message_id="AAMkGRAPH-intake=",
    internet_message_id=IMID,
    reply_text=WORDS,
    subject="Invented request",
)


class _Capture:
    """The broker client each tool calls: keeps the envelope and answers that the request was handed."""

    def __init__(self) -> None:
        self.envelopes: list[dict] = []

    def _took(self, envelope: dict) -> dict:
        self.envelopes.append(json.loads(json.dumps(envelope)))
        return {
            "ok": True,
            "accepted": False,
            "code": "handed_to_workspace",
            "handed_to_workspace": True,
        }

    submit = demand_submit = drafting_submit = records_submit = litigation_submit = _took


def _work_kinds(work_kinds) -> dict[str, tuple[object, str, dict]]:
    """Kind of work -> (the module the tool calls its client from, the tool's name, the model's own arguments)."""
    return {
        "medchron": (
            work_kinds,
            "_medchron_task_submit",
            {"client_name": "Dana Example", "surname": "Example", "matter_number": NUMBER},
        ),  # fmt: skip
        "demand": (work_kinds.demand, "demand_task_submit", {"matter_number": NUMBER}),
        "drafting": (
            work_kinds.drafting,
            "drafting_task_submit",
            {"document_class": "memo", "matter_number": NUMBER},
        ),
        "records": (work_kinds.records, "records_task_submit", {"matter_number": NUMBER}),
        "litigation": (work_kinds.litigation, "litigation_task_submit", {"all": True}),
    }


def _envelope(work_kind: str, monkeypatch: pytest.MonkeyPatch) -> dict:
    """The envelope the kind's real tool builds for this invented email."""
    work_kinds = load_plugin("hermes-smd-tasks")
    module, tool, args = _work_kinds(work_kinds)[work_kind]
    client = _Capture()
    for mod in (
        work_kinds,
        work_kinds.demand,
        work_kinds.drafting,
        work_kinds.records,
        work_kinds.litigation,
    ):
        monkeypatch.setattr(mod, "TasksBrokerClient", lambda *a, **k: client, raising=False)
        monkeypatch.setattr(mod, "_origin", lambda *a, **k: ORIGIN, raising=False)
    getattr(module, tool)(dict(args), session_id="mail-turn-intake")
    (envelope,) = client.envelopes
    return envelope


@pytest.fixture
def seat(tmp_path, monkeypatch):
    """The seat's switch with ``request`` on, and its audit database."""
    proofs = tmp_path / "proofs"
    proofs.mkdir()
    (proofs / "kind-proofs.yaml").write_text(
        f"schema: 1\nlanes: {{}}\nrevoked: []\nhandover_reasons:\n  - {handed.REQUEST}\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("SMD_KIND_PROOFS_DIR", str(proofs))
    return str(tmp_path / "audit.db")


@pytest.mark.parametrize("work_kind", WORK_KINDS)
def test_each_work_kinds_real_envelope_opens_the_workspace_row(
    work_kind, seat, monkeypatch
) -> None:
    """FALSIFIER: drop the kind of work from task_intake.WORK_KINDS and its handler writes its task; no row opens."""
    envelope = _envelope(work_kind, monkeypatch)
    action = f"{work_kind}_task_submit"
    calls: list[str] = []

    def work_kind_handler(_broker, act, _request, _pid, _uid):
        task_intake.at_create()  # every check passed: where the kind's ledger would write its task
        calls.append(act)
        return {"ok": True, "accepted": True, "task_id": "JOB-INVENTED"}

    broker = type("B", (), {"audit_db_path": seat, "gateway_pid": GATEWAY})()
    got = task_intake.straight_to_workspace(work_kind_handler)(
        broker, action, {"envelope": envelope}, GATEWAY, 1000
    )
    assert got.get("handed_to_workspace") is True and calls == [], (work_kind, got)
    conn = sqlite3.connect(seat)
    conn.row_factory = sqlite3.Row
    try:
        (row,) = [dict(r) for r in conn.execute("SELECT * FROM smd_owed")]
    finally:
        conn.close()
    assert row["request_ref"] == IMID and row["reason"] == handed.REQUEST
    kept = json.loads(row["envelope_json"])
    number = (
        "" if work_kind == "litigation" else NUMBER
    )  # a list names no matter: the broker's own checks say it
    assert row["matter_number"] == number and kept["work_kind"] == work_kind
    assert (kept.get("matter") or {}).get("number", "") == number
    # The request's words, where the kind's tool sends them (the chronology tool sends none).
    assert kept.get("request_text", WORDS) == WORDS


def test_the_one_reader_reads_the_same_request_from_every_work_kinds_envelope(monkeypatch) -> None:
    """Who asked, the email and the matter number come out the same from every kind's own envelope."""
    for work_kind in WORK_KINDS:
        got = task_intake.asked(_envelope(work_kind, monkeypatch))
        number = "" if work_kind == "litigation" else NUMBER
        assert (got.ref, got.sender, got.matter_number) == (IMID, ASKER, number), work_kind


def test_every_work_kind_a_firm_email_asks_through_is_driven_here_with_its_own_envelope() -> None:
    """The 12-15 miss, held for the next kind of work too: a kind of work added to the declaration and not driven here
    fails."""
    assert set(WORK_KINDS) == set(task_intake.WORK_KINDS.values())


def _broker(seat: str):
    return type("B", (), {"audit_db_path": seat, "gateway_pid": GATEWAY})()


def _rows(seat: str) -> int:
    conn = sqlite3.connect(seat)
    try:
        return conn.execute("SELECT count(*) FROM smd_owed").fetchone()[0]
    except sqlite3.OperationalError:
        return 0
    finally:
        conn.close()


def test_a_request_the_work_kind_refuses_opens_no_row(seat, monkeypatch) -> None:
    """A kind check that refuses before its task's write is the kind's own answer, and nothing is handed."""
    envelope = _envelope("drafting", monkeypatch)
    refused = {"ok": True, "accepted": False, "reason": "not enabled"}
    got = task_intake.straight_to_workspace(lambda *_a: dict(refused))(
        _broker(seat), "drafting_task_submit", {"envelope": envelope}, GATEWAY, 1000
    )
    assert got == refused and _rows(seat) == 0


def test_with_the_switch_off_every_work_kind_takes_todays_path(seat, monkeypatch, tmp_path) -> None:
    """With ``request`` off, the kind's handler writes its task as today, records included."""
    written: list[str] = []

    def work_kind_handler(_b, act, _r, _p, _u):
        task_intake.at_create()
        written.append(act)
        return {"ok": True, "accepted": True}

    (tmp_path / "proofs" / "kind-proofs.yaml").write_text(
        "schema: 1\nlanes: {}\nrevoked: []\nhandover_reasons: []\n", encoding="utf-8"
    )
    actions = [f"{work_kind}_task_submit" for work_kind in ("records", "drafting")]
    for work_kind, action in zip(("records", "drafting"), actions, strict=True):
        envelope = _envelope(work_kind, monkeypatch)
        task_intake.straight_to_workspace(work_kind_handler)(
            _broker(seat), action, {"envelope": envelope}, GATEWAY, 1000
        )
    assert written == actions and _rows(seat) == 0


def test_a_records_request_with_no_rfc_id_takes_todays_path(seat, monkeypatch) -> None:
    """The workspace's row is keyed on the email's RFC id: without one the seat's own records task is written."""
    envelope = {**_envelope("records", monkeypatch), "internet_message_id": ""}
    queued = {"ok": True, "accepted": True, "task_id": "JOB-INVENTED"}

    def work_kind_handler(*_a):
        task_intake.at_create()
        return dict(queued)

    got = task_intake.straight_to_workspace(work_kind_handler)(
        _broker(seat), "records_task_submit", {"envelope": envelope}, GATEWAY, 1000
    )
    assert got == queued and _rows(seat) == 0
