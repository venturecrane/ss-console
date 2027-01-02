"""A yes to a list of cases, from the email that says it to the act's own record.

The seat's real plugins (the establishment plugin reads the yes, the trust plugin takes the act and records how its call
ended, the tasks plugin makes the call) against the broker's real verbs, act table and litigation ledger, each request
and answer as its JSON on the wire. Stood in for: what the reader says they meant, and the list a first run made.
Every name, id and address is invented."""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path
from typing import Any

import pytest
from core.gatekeeper.inbound import SESSION_INBOUND_ORIGIN, InboundOrigin

from shared import act_broker, broker_socket, smd_owed
from shared.pending_acts import PENDING_ACTS
from tests.conftest import load_plugin
from tests.test_event_deletion_act import (  # noqa: F401 - the fixture is used by name
    _clean_state,
    _FakeCustomerConfig,
    _gate,
)

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from workspace_broker import litigation_asks  # noqa: E402
from workspace_broker.request_errors import error_response_for  # noqa: E402
from workspace_broker.tests import test_litigation_reassign_submit as submit  # noqa: E402
from workspace_broker.tests.test_litigation_reassign_submit import moving, seat  # noqa: E402, F401
from workspace_broker.tests.test_litigation_verbs import (  # noqa: E402
    ADMIN,
    AGENT_UID,
    GATEWAY_PID,
    audit_rows,
)

REAL_VERDICT = act_broker.verdict  # before a fixture replaces it
MOVE = "staff_reassign_move"
SESSION = "sess-yes"
GRAPH_ID, YES_REF = "AAMkYES=", "<the-yes@firm.example>"
TO = "aaaaaaaa-0000-4000-8000-000000000002"
PLAN: dict[str, Any] = {
    "from": ["Pat Doe"],
    "to": "Dana Roe",
    "from_ids": [submit.STAFF],
    "to_id": TO,
    "attorneys": [],
    "cases": [{"id": submit.M1, "number": "2291", "from": ["Pat Doe"], "attorney": "Ed Lawyer"}],
    "left": [],
    "idle": [],
    "unresolved": [],
    "unread": [],
    "outside": [],
    "tasks": 1,
    "events": {
        "on_cases": 1,
        "another_case": 0,
        "no_case": 0,
        "repeating": 0,
        "staying": 0,
        "ids": [submit.E1],
    },
    "seen": [submit.M1],
}


class Seat:
    """The seat's plugins on the broker's socket, with a list of Pat Doe's waiting for a yes."""

    def __init__(self, moving: Any, monkeypatch: pytest.MonkeyPatch, reader: Any) -> None:  # noqa: F811
        self.broker, self.db, _yaml, self.queue = moving
        self.lost: str = ""  # an action whose answer never comes back
        self.actions: list[str] = []
        self.owed: list[dict] = []
        self.trust, self.enforce, _calls = _gate(
            monkeypatch, lambda e: {e.ActionClass.COMMITMENT: e.Ceiling.CONFIRM}
        )
        self.work_kinds = load_plugin("hermes-smd-tasks").staff_reassign
        self.establishment = load_plugin("hermes-smd-establishment")
        monkeypatch.setattr(act_broker, "verdict", REAL_VERDICT)
        monkeypatch.setattr(broker_socket, "request", self._request)
        monkeypatch.setattr(broker_socket, "send_frame", lambda _p, frame, **_k: self.wire(frame))
        monkeypatch.setenv("SMD_WORKSPACE_BROKER_SOCKET", "/nowhere.sock")
        monkeypatch.setattr(
            smd_owed, "_request", lambda p: self.owed.append(p) or {"ok": True, "smd_told": True}
        )
        monkeypatch.setattr(_FakeCustomerConfig, "admins", [ADMIN])
        monkeypatch.setattr(self.establishment, "CustomerConfig", _FakeCustomerConfig)
        self.reader = reader
        self.first = self._list()

    def _request(self, _path: str, payload: Any, **_k: Any) -> bytes:
        return self.wire(broker_socket.encode(payload, lone_surrogates="raise"))

    def wire(self, frame: bytes) -> bytes:
        request = json.loads(frame)
        self.actions.append(request["action"])
        try:
            answer = self.broker.handle(request, peer_pid=GATEWAY_PID, peer_uid=AGENT_UID)
        except Exception as exc:  # noqa: BLE001 - as the broker's own handler does
            answer = error_response_for(exc)
        if request["action"] == self.lost:
            raise TimeoutError("timed out")
        return json.dumps(answer).encode() + b"\n"

    def _record(self, task: str, state: str, **fields: Any) -> None:
        req = {
            "action": "litigation_task_record",
            "task_id": task,
            "state": state,
            "fields": fields,
        }
        self.broker.handle(req, peer_pid=1, peer_uid=0)

    def _list(self) -> str:
        task = submit.ask(self.broker)["task_id"]
        self._record(task, "running")
        self._record(task, "held", reason="awaiting_go: the list waits for a yes", plan=PLAN)
        row = litigation_asks.ready(self.broker, self.task(task), "AAMkASK=")
        self.act = row["ask_id"]
        self.email = litigation_asks.words(row, "America/Phoenix")
        return task

    def task(self, task: str) -> dict[str, Any]:
        return self.broker.litigation._db.read(task)

    def held(self) -> dict[str, Any]:
        return self.broker.establishment.pending.get(self.act)

    def moves(self) -> list[dict[str, Any]]:
        return self.broker.litigation._db.reassignments("answering", self.act)

    def told(self) -> str:
        """An administrator writes yes under the list: what the agent is told."""
        SESSION_INBOUND_ORIGIN._origins.pop(SESSION, None)
        SESSION_INBOUND_ORIGIN._prompt_ids_seen.pop(SESSION, None)
        origin = InboundOrigin(
            sender_address=ADMIN,
            message_id=GRAPH_ID,
            inbox_id="op@x",
            internet_message_id=YES_REF,
            reply_text="Yes, go ahead.",
        )
        SESSION_INBOUND_ORIGIN.record(SESSION, origin)
        SESSION_INBOUND_ORIGIN.note_turn_prompt(SESSION, GRAPH_ID)
        self.reader.says = {self.act: "yes_as_asked"}
        quoted = "\n".join(f"> {line}" for line in self.email.splitlines())
        said = f"Yes, go ahead.\n\nOn Mon, 28 Dec 2026, Operator wrote:\n{quoted}\n"
        out = self.establishment.on_pre_llm_call(
            session_id=SESSION, sender_id=ADMIN, user_message=said
        )
        return (out or {}).get("context", "")

    def call(self, args: dict[str, Any]) -> dict[str, Any]:
        """The model's call, as the runtime makes it: the gate, the tool, then the hook after it."""
        verdict = self.enforce.evaluate_tool_call(MOVE, args, "smd", session_id=SESSION)
        if verdict is not None:
            return verdict
        result = self.work_kinds.staff_reassign_move(args, session_id=SESSION)
        self.trust.on_post_tool_call(
            tool_name=MOVE, args=args, result=result, session_id=SESSION, status="ok"
        )
        return json.loads(result)


@pytest.fixture
def yes(moving, monkeypatch, reader) -> Seat:  # noqa: F811
    return Seat(moving, monkeypatch, reader)


def test_a_yes_takes_the_act_moves_the_list_and_is_recorded_done(yes: Seat) -> None:
    told = yes.told()
    wanted = yes.held()["payload"]["list"]
    assert f'Call {MOVE} with exactly: {{"list": "{wanted}"}}' in told
    yes.actions.clear()
    out = yes.call({"list": "whatever the model wrote", "cases": ["another"]})
    assert out["accepted"] is True, out
    assert yes.actions == ["act_claim", "staff_reassign_go", "act_commit"]
    (task,) = yes.moves()
    env = json.loads((yes.queue / f"{task['id']}.json").read_text())
    assert env["reassign"] == yes.held()["payload"]["reassign"]
    assert env["reassign"]["approved"]["cases"] == [submit.M1]
    assert yes.held()["act_state"] == "done"
    assert yes.task(yes.first)["close_reason"] == litigation_asks.ENDED["approved"]
    committed = [m for kind, m in audit_rows(yes.db) if kind == "ACT_COMMITTED"]
    assert [
        (m["proposal_id"], m["confirmed_by"], m["confirmed_message_id"]) for m in committed
    ] == [(yes.act, ADMIN, GRAPH_ID)]
    assert not PENDING_ACTS.has_open(SESSION) and yes.owed == []
    again = yes.call({"list": wanted})  # the yes is spent
    assert again["action"] == "block" and len(yes.moves()) == 1


def test_a_move_the_broker_refuses_leaves_the_act_open_and_smd_hears(yes: Seat) -> None:
    yes.told()
    other = {**submit.ASKED, "from": [{"name": "Sam Poe", "words": "Sam Poe's"}]}
    del other["leave"]
    text = "Move Sam Poe's cases to Dana Roe"
    running = submit.ask(yes.broker, other, text, ref="<another@firm.example>")["task_id"]
    spec = {**json.loads(yes.task(running)["reassign_json"]), "approved": {"cases": []}}
    conn = sqlite3.connect(yes.db)
    conn.execute(
        "UPDATE litigation_tasks SET reassign_json=? WHERE id=?", (json.dumps(spec), running)
    )
    conn.commit()
    conn.close()
    out = yes.call({"list": ""})
    assert out["accepted"] is False and "already underway" in out["reason"]
    assert litigation_asks.is_open(yes.held()) and yes.task(yes.first)["state"] == "held"
    assert [a.proposal_id for a in PENDING_ACTS.put_uncalled_again(SESSION)] == [yes.act]


def test_a_move_whose_answer_was_lost_is_recorded_done_and_smd_is_not_told_it_is_unknown(
    yes: Seat,
) -> None:
    yes.told()
    yes.lost = "staff_reassign_go"
    yes.call({"list": ""})
    assert len(yes.moves()) == 1 and yes.held()["act_state"] == "done"
    assert not PENDING_ACTS.has_open(SESSION) and yes.owed == []


def test_an_act_that_ended_before_its_call_moves_nothing(yes: Seat) -> None:
    yes.told()
    yes.broker.handle(
        {
            "action": "act_decline",
            "proposal_id": yes.act,
            "declined_by": ADMIN,
            "source_ref": "a no from another email",
        },
        peer_pid=GATEWAY_PID,
        peer_uid=AGENT_UID,
    )
    out = yes.call({"list": ""})
    assert out["action"] == "block" and "declined" in out["message"]
    assert yes.moves() == [] and "staff_reassign_go" not in yes.actions
