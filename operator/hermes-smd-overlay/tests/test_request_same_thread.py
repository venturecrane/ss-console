"""One email in a thread where a task is already open, end to end at $0 (the 2026-12-15 3:01 PM miss).

A matter's memo task is open. A second email in the same thread asks for a different memo and a letter. The
Operator's turn calls the drafting submit (memo) and then the demand submit (the letter), through the kinds' REAL
tools, against the broker's REAL drafting and demand verbs and ledgers over one audit database. Before the fix the
memo submit was refused ``underway``, its words went to the running memo, and nothing reached the workspace.

Only what code decides is tested here: one handed request row for the email, the running memo's words unchanged and
nothing refused underway; a resend joining the open row; a request answered by no one (its replies held) handed to
the workspace with no SMD card; and one email's second submit opening no second row. Each row the workspace
takes goes through the four steps (the route ends ``to_monitor``, a stand-in worker's result passes code's check,
the finish files once and replies once). What the runner's agent judges (what the email asks for, what is
already done on the matter) is not tested at $0: no model runs. Every value is invented."""

from __future__ import annotations

import dataclasses
import hashlib
import json
import sqlite3
import sys
from pathlib import Path

import pytest

from shared import inbound
from shared import smd_owed as owed_client
from tests.conftest import load_plugin

OPERATOR = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(OPERATOR))

from document_deliverables.support import (  # noqa: E402
    finish_from,
    handed_from_worker,
    handed_task,
    result_check,
)
from workspace_broker import answered_since, handed, handed_return, task_intake  # noqa: E402
from workspace_broker.audit_ledger import LedgerWriter  # noqa: E402
from workspace_broker.demand_ledger import DemandLedger  # noqa: E402
from workspace_broker.demand_verbs import DemandVerbs  # noqa: E402
from workspace_broker.drafting_ledger import DraftingLedger  # noqa: E402
from workspace_broker.drafting_verbs import DraftingVerbs  # noqa: E402
from workspace_broker.server import Broker  # noqa: E402

from tests import test_request_to_finish as harness  # noqa: E402

GATEWAY, AGENT = 4242, 10000
ASKER = "paralegal@firm.example"
MATTER_ID, NUMBER = harness.MATTER_ID, "9999-INV"
FIRST = "<CAfirst-memo@mail.firm.example>"
ASKED = "<CAsecond-ask@mail.firm.example>"
RESEND = "<CAsecond-resend@mail.firm.example>"
FIRST_WORDS = "Please draft a memo on the invented venue question."
#: The 3:01 shape: a different memo and a letter, in one email.
WORDS = (
    "Please draft a memo on the invented lien question, and a letter to the client explaining it."
)
YAML = f"""
scope:
  admins:
    - {ASKER}
personas:
  - slug: operator
    skills:
      - name: medical-chronology-maintainer
        enabled: true
        settings:
          chronology_package_page_allowance_per_month: 1000
      - name: document-drafter
        enabled: true
        settings:
          drafting_allowance_per_cycle: 25
          enabled_classes: 'mediation_brief, discovery_set, discovery_response, memo, depo_outline'
          rehearsal_matter_id: '1dad2f6b-7c5b-4cee-a06d-aab9e1e91a23'
      - name: demand-letter-drafter
        enabled: true
        settings:
          demand_allowance_per_cycle: 25
          rehearsal_matter_id: '1dad2f6b-7c5b-4cee-a06d-aab9e1e91a23'
self_initiation:
  document_library:
    operator_matter:
      number: 'OPS-OPERATOR-LIBRARY'
"""


class Client:
    """The kinds' broker client, answered by the broker's own ``handle``; every action it sent is kept."""

    def __init__(self, broker: Broker) -> None:
        self.broker, self.actions = broker, []

    def _request(self, payload: dict) -> dict:
        self.actions.append(payload["action"])
        return self.broker.handle(json.loads(json.dumps(payload)), peer_pid=GATEWAY, peer_uid=AGENT)

    def drafting_submit(self, envelope: dict) -> dict:
        return self._request({"action": "drafting_task_submit", "envelope": envelope})

    def demand_submit(self, envelope: dict) -> dict:
        return self._request({"action": "demand_task_submit", "envelope": envelope})

    def drafting_add_to_request(self, **fields) -> dict:
        return self._request({"action": "drafting_task_add_to_request", **fields})

    def __getattr__(self, name: str):  # any other call the tools make: kept, and nothing to say
        def call(*_a, **_k) -> dict:
            self.actions.append(name)
            return {"ok": False, "error": "not_in_this_test"}

        return call


class Seat(harness.Seat):
    """The workspace's seat (test_request_to_finish's), with the email read by id."""

    def __init__(self, db: str, mail: dict[str, str]) -> None:
        super().__init__(db)
        self.words = (
            mail  # the harness's own ``mail`` is the thread's later firm emails (none here)
        )
        self.matter_set = ""

    def _op(self, op: str, args: dict) -> dict:
        if op == "handover_mail":
            row = handed_return.read_open(self.db, args["owed_id"])
            words = self.words.get(str(row["request_ref"]))
            if words is None:
                return {"ok": False, "error": "not_resolved"}
            mail = {
                "sender": ASKER,
                "received_at": "2026-12-15T22:01:00Z",
                "subject": "Invented",
                "text": words,
            }
            return {"ok": True, "request": mail, "thread": []}
        got = super()._op(op, args)
        if (
            op == "handover_row" and self.matter_set and got.get("ok")
        ):  # the case the lead set (row_tools matter)
            got = {**got, "row": {**got["row"], "matter_id": self.matter_set}}
        return got


@pytest.fixture
def world(tmp_path, monkeypatch):
    # The Operator's mailbox sent nothing in the thread after the claim (test_request_to_finish's own stand-in).
    monkeypatch.setattr(
        answered_since, "in_mailbox", lambda _conn, _row, ops: ops is not harness.MAILBOX
    )
    db = str(tmp_path / "audit.db")
    writer = LedgerWriter(db)
    (tmp_path / "customer.yaml").write_text(YAML)
    broker = Broker.__new__(Broker)
    broker.gateway_pid, broker.agent_uid, broker.ledger, broker.audit_db_path = (
        GATEWAY,
        AGENT,
        writer,
        db,
    )
    yaml = str(tmp_path / "customer.yaml")
    broker.drafting = DraftingVerbs(
        DraftingLedger(db, tmp_path / "dq"), customer_yaml=yaml, audit_append=writer.append
    )
    broker.demand = DemandVerbs(
        DemandLedger(db, tmp_path / "mq"), customer_yaml=yaml, audit_append=writer.append
    )
    proofs = tmp_path / "proofs"
    proofs.mkdir()
    monkeypatch.setenv("SMD_KIND_PROOFS_DIR", str(proofs))
    monkeypatch.setenv("OPS_INBOX", str(tmp_path / "inbox"))
    # Every email here is in one thread (the mailbox's "which thread", msgraph_lookup).
    monkeypatch.setattr(
        task_intake, "_threads", lambda _b: lambda _ref: frozenset({"conv-invented"})
    )
    client = Client(broker)
    work_kinds = load_plugin("hermes-smd-tasks")
    for mod in (work_kinds, work_kinds.demand, work_kinds.drafting):
        monkeypatch.setattr(mod, "TasksBrokerClient", lambda *a, **k: client, raising=False)

    def switch(on: bool) -> None:
        reasons = f"\n  - {handed.REQUEST}\n  - {handed.NO_REPLY}\n" if on else " []\n"
        (proofs / "kind-proofs.yaml").write_text(
            f"schema: 1\nlanes: {{}}\nrevoked: []\nhandover_reasons:{reasons}"
        )

    def turn(ref: str, words: str, *calls: tuple[str, dict]) -> list[dict]:
        """One email's turn: the kinds' real tools, called as the model would, in order."""
        origin = inbound.InboundOrigin(sender_address=ASKER, message_id=f"AAMk{hashlib.sha256(ref.encode()).hexdigest()[:16]}=",
                                       internet_message_id=ref, reply_text=words, subject="Invented")  # fmt: skip
        for mod in (work_kinds, work_kinds.demand, work_kinds.drafting):
            monkeypatch.setattr(mod, "_origin", lambda *a, **k: origin, raising=False)
        out = []
        for tool, args in calls:
            called = getattr(module_of(tool), tool)
            out.append(json.loads(called(dict(args), session_id="mail-turn-invented")))
        return out

    def module_of(tool: str):
        return work_kinds.drafting if tool.startswith("drafting") else work_kinds.demand

    return {
        "db": db,
        "client": client,
        "switch": switch,
        "turn": turn,
        "module": module_of,
        "dq": tmp_path / "dq",
        "tmp": tmp_path,
    }


MEMO = (
    "drafting_task_submit",
    {"document_class": "memo", "matter_number": NUMBER, "matter_id": MATTER_ID},
)
LETTER = ("demand_task_submit", {"matter_number": NUMBER, "matter_id": MATTER_ID})


def _rows(db: str) -> list[dict]:
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    try:
        return [
            dict(r)
            for r in conn.execute("SELECT * FROM smd_owed WHERE reason != '' ORDER BY created_at")
        ]
    finally:
        conn.close()


def _open_memo(world) -> bytes:
    """The memo task already open on the matter (the 2:59 task), submitted with the switch off; its queued
    envelope's bytes."""
    world["switch"](False)
    (got,) = world["turn"](FIRST, FIRST_WORDS, MEMO)
    assert got.get("accepted") is True, got
    (queued,) = sorted(world["dq"].glob("*.json"))
    world["switch"](True)
    return queued.read_bytes()


@pytest.fixture(autouse=True)
def prepared(monkeypatch):
    """A stand-in prepare with prepare_matter's interface: the matter is prepared, READY, at $0."""
    import types

    def prepare(row_home, _matter_dir, _seat, _row, _cap):
        (row_home / "prepared").mkdir(parents=True, exist_ok=True)
        (row_home / "prepared" / "READY").write_text("")
        return {"state": "ready", "marker": "", "spent_usd": 0.0, "code": None}

    module = types.ModuleType("document_deliverables.support.prepare_matter")
    module.prepare = prepare
    monkeypatch.setitem(sys.modules, "document_deliverables.support.prepare_matter", module)
    real = (
        result_check.flow.checks_for
    )  # the pack's format check needs libraries this environment lacks
    monkeypatch.setattr(result_check.flow, "checks_for",
                        lambda *a: dataclasses.replace(real(*a), format=lambda _n, _d, _e: []))  # fmt: skip


def _claim(seat: Seat, owed_id: str, homes: Path) -> Path:
    end = handed_task.run_task(owed_id, home_root=homes, seat=seat)
    assert end == "to_monitor"
    return homes / owed_id


def _result(home: Path, tmp: Path, classes: list[str]) -> dict:
    harness._prepared(home, harness.LIVE)
    files = []
    for i, klass in enumerate(classes):
        saved = tmp / "worker" / f"doc-{i}.docx"
        saved.parent.mkdir(exist_ok=True)
        saved.write_bytes(harness.DRAFT)
        files.append(
            {
                "path": str(saved),
                "name": f"Draft {i}.docx",
                "folder_name": "Requested",
                "class": klass,
            }
        )
    return {"form": "new_document", "files": files, "claims": harness.CLAIMS}


def _finish(seat: Seat, home: Path, owed_id: str, tmp: Path, classes: list[str]) -> str:
    staged = handed_from_worker.stage_result(seat, home, owed_id, _result(home, tmp, classes))
    assert staged == "staged_for_check", (home / "check.json").read_text()
    return finish_from.finish(
        owed_id, out=home / "staged", home_root=home.parent, seat=seat, claims=tmp / "claims"
    )


def _handed(world, results: list[dict]) -> None:
    """Every submit of the turn was handed to the workspace: none refused (underway or otherwise), none turned
    into words for a running task, and the turn's tools called nothing but the submits."""
    assert [r.get("reason") or r.get("code") for r in results] == ["handed_to_workspace"] * len(
        results
    ), results
    assert set(world["client"].actions) <= {"drafting_task_submit", "demand_task_submit"}, world[
        "client"
    ].actions


def test_the_301_email_is_one_row_and_the_running_memo_is_untouched(world) -> None:
    """FALSIFIER (origin/main): the memo submit is refused ``underway`` and its words are added to the running
    memo; the letter's submit opens the only row, or no row opens at all."""
    before = _open_memo(world)
    _handed(world, world["turn"](ASKED, WORDS, MEMO, LETTER))
    (row,) = _rows(world["db"])
    assert row["request_ref"] == ASKED and row["reason"] == handed.REQUEST
    assert "drafting_task_add_to_request" not in world["client"].actions
    (queued,) = sorted(world["dq"].glob("*.json"))
    assert queued.read_bytes() == before  # the running memo's envelope and words untouched
    seat, homes = Seat(world["db"], {ASKED: WORDS}), world["tmp"] / "workrunner"
    home = _claim(seat, row["id"], homes)
    seat.matter_set = MATTER_ID  # a no-reply row names no case: the lead sets it before it files
    assert _finish(seat, home, row["id"], world["tmp"], ["memo", "demand_letter"]) == "delivered"
    assert seat.filed == ["file-new-1", "file-new-2"] and seat.replies == 1


def test_a_resend_joins_the_open_row(world) -> None:
    _open_memo(world)
    world["turn"](ASKED, WORDS, MEMO, LETTER)
    # a new id, the same words, before the workspace claimed the row
    _handed(world, world["turn"](RESEND, WORDS, MEMO, LETTER))
    (row,) = _rows(world["db"])
    env = json.loads(row["envelope_json"])
    assert [a["request_ref"] for a in env["also"]] == [RESEND] and row["request_ref"] == ASKED


def test_one_emails_second_submit_opens_no_second_row(world) -> None:
    """The variation: no task was open. The first email's memo opened its row; a second email's memo joined that
    row, and the second email's letter submit then comes, in another kind of work. FALSIFIER (origin/main): attach looks
    only at rows of the submit's own kind of work and class, so the letter opens a second row whose agent works the
    second email again."""
    world["switch"](True)
    _handed(world, world["turn"](ASKED, WORDS, MEMO))
    (row,) = _rows(world["db"])
    _handed(world, world["turn"](RESEND, WORDS, MEMO, LETTER))
    assert [r["id"] for r in _rows(world["db"])] == [row["id"]]
    assert [
        a["request_ref"] for a in json.loads(_rows(world["db"])[0]["envelope_json"])["also"]
    ] == [RESEND]


def test_the_same_email_answered_by_no_one_goes_to_the_workspace_not_to_smd(
    world, monkeypatch
) -> None:
    """No submit at all, only a held reply past NO_REPLY_AFTER: the no-reply handed request opens one row, no SMD card
    is posted, and the row takes the four steps. FALSIFIER (origin/main): a held card is not offered, nothing
    opens, and SMD gets the card."""
    from shared import no_reply_handed
    from shared import request_cards as rc

    world["switch"](True)
    monkeypatch.setattr(owed_client, "_request",
                        lambda payload: world["client"]._request(payload))  # fmt: skip
    vid = "AAMkHELD="
    card = {"card_key": rc.card_key(vid, "no_reply"), "kind": "no_reply", "held": True}
    done: list[str] = []
    store = type("S", (), {"mark_done": lambda _s, key, _now: done.append(key)})()
    posted = no_reply_handed.offer([card], [{"vendor_message_id": vid, "internet_message_id": ASKED}], store,
                                     0.0, lambda: 0.0)  # fmt: skip
    assert posted == [] and done == [card["card_key"]]
    (row,) = _rows(world["db"])
    assert row["reason"] == handed.NO_REPLY and row["request_ref"] == ASKED
    seat, homes = Seat(world["db"], {ASKED: WORDS}), world["tmp"] / "workrunner"
    home = _claim(seat, row["id"], homes)
    seat.matter_set = MATTER_ID  # a no-reply row names no case: the lead sets it before it files
    assert _finish(seat, home, row["id"], world["tmp"], ["memo", "demand_letter"]) == "delivered"
    assert seat.filed == ["file-new-1", "file-new-2"] and seat.replies == 1
