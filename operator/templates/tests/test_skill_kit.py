"""Where the skills that share a helper are NOT the same, each keeps its own.

The kit (``skill_helpers.py``, ``failure_note.py``, ``handoff_writer.py``,
``shared/task_starter.py``) replaced hand-kept copies. Where the copies differed
the difference became an argument; these tests hold each skill to its own side
of it, driving the skill's real ``pre_run.py`` against a real unix socket.
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import shutil
import socket
import sys
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path

import pytest

SKILLS = Path(__file__).resolve().parents[2] / "skills"
AUDIT, WORKSPACE = "SMD_AUDIT_BROKER_SOCKET", "SMD_WORKSPACE_BROKER_SOCKET"
SENDERS = {
    "operator-help": ("note_recipient", "_wake_row"),
    "post-intake-daily-list": ("list_recipient", "_wake_row"),
    "records-order-chase": ("chase_recipient", "_row"),
    "statute-watch": ("report_recipient", "_heartbeat"),
}


def _load(skill: str):
    name = "skill_kit_" + skill.replace("-", "_")
    spec = importlib.util.spec_from_file_location(name, SKILLS / skill / "pre_run.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


class Broker:
    def __init__(self, answer: bytes) -> None:
        self.dir = tempfile.mkdtemp(prefix="kit")
        self.path = self.dir + "/b"
        self.got: list[dict] = []
        self._answer = answer
        self._sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._sock.bind(self.path)
        self._sock.listen(8)
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self) -> None:
        while True:
            try:
                conn, _ = self._sock.accept()
            except OSError:
                return
            with conn, conn.makefile("rb") as lines:
                self.got.append(json.loads(lines.readline()))
                conn.sendall(self._answer)

    def close(self) -> None:
        self._sock.close()
        shutil.rmtree(self.dir, ignore_errors=True)


@pytest.fixture
def broker():
    made: list[Broker] = []

    def make(answer: bytes = b'{"ok":true}\n') -> Broker:
        made.append(Broker(answer))
        return made[-1]

    yield make
    for one in made:
        one.close()


@pytest.fixture(autouse=True)
def _bare_seat(monkeypatch, tmp_path):
    for name in (AUDIT, WORKSPACE, "HERMES_TIMEZONE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("CUSTOMER_SLUG", "a-seat")
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    monkeypatch.setenv("SMD_CUSTOMER_YAML_PATH", str(tmp_path / "customer.yaml"))


@pytest.mark.parametrize("skill", SENDERS)
def test_a_comma_in_the_recipient_is_read_the_way_each_skill_always_read_it(skill, monkeypatch) -> None:
    module = _load(skill)

    def read(recipient: object) -> str | None:
        monkeypatch.setattr(module._H, "find_skill_settings", lambda *_args: {"recipient": recipient})
        return getattr(module, SENDERS[skill][0])({})

    two = "a@firm.test,b@firm.test"
    assert read(two) == (two if skill in ("operator-help", "statute-watch") else None)
    assert read(" a@firm.test ") == "a@firm.test"
    assert read("a@firm.test b") is None
    assert read(None) is None


@pytest.mark.parametrize("skill", SENDERS)
def test_a_seat_with_no_broker_is_quiet_except_where_the_skill_always_warned(skill, capsys) -> None:
    row = getattr(_load(skill), SENDERS[skill][1])
    assert row("emitted_wake_append", "EMITTED_WAKE", "b", {}) is False
    warned = skill + " heartbeat" in capsys.readouterr().err
    assert warned is (skill == "records-order-chase")


@pytest.mark.parametrize("skill", SENDERS)
def test_a_wake_row_reaches_the_audit_socket_first_and_needs_an_ack(skill, broker, monkeypatch) -> None:
    row = getattr(_load(skill), SENDERS[skill][1])
    audit, workspace = broker(), broker()
    monkeypatch.setenv(AUDIT, audit.path)
    monkeypatch.setenv(WORKSPACE, workspace.path)
    assert row("emitted_wake_append", "EMITTED_WAKE", "ready", {"k": "é"}) is True
    assert workspace.got == []
    sent = audit.got[0]
    assert (sent["action"], sent["row"]["skill_name"]) == ("emitted_wake_append", skill)
    expected = {"decision_basis": "ready", "platform": "cron-pre-run", "customer": "a-seat", "k": "é"}
    assert json.loads(sent["row"]["metadata"]) == expected
    monkeypatch.setenv(AUDIT, broker(b'{"ok":false}\n').path)
    assert row("emitted_wake_append", "EMITTED_WAKE", "ready", {}) is False


def test_only_the_statute_watch_says_it_does_not_know_a_timezone(capsys) -> None:
    moment = datetime(2026, 10, 1, 5, tzinfo=timezone.utc)
    for skill in SENDERS:
        helpers = _load(skill)._H
        assert helpers.at_seat(moment, "America/Phoenix").day == 30
        assert helpers.at_seat(moment, "Not/AZone") == moment
    assert capsys.readouterr().err == ""
    assert _load("statute-watch").local_today(moment, "Not/AZone") == moment.date()
    assert "unknown timezone, using UTC" in capsys.readouterr().err


@pytest.mark.parametrize("skill", ["litigation-status", "negotiation-watch", "connector-auth-check"])
def test_a_starter_asks_the_workspace_socket_first(skill, broker, monkeypatch, capsys) -> None:
    audit, workspace = broker(), broker(b'{"ok":true,"accepted":true,"task_id":"T1"}\n')
    monkeypatch.setenv(AUDIT, audit.path)
    monkeypatch.setenv(WORKSPACE, workspace.path)
    module = _load(skill)
    if skill == "connector-auth-check":
        module.record("b", "detail")
    else:
        assert module.main() == 0
        assert json.loads(capsys.readouterr().out)["task_id"] == "T1"
    assert workspace.got and audit.got == []


@pytest.mark.parametrize(
    ("skill", "mode"),
    [("client-verification-tracker", "slot-templated"), ("deadline-miss-escalator", "templated")],
)
def test_a_blind_wake_sends_the_note_leaves_a_row_and_tells_the_turn_only_that(
    skill, mode, broker, monkeypatch, capsys, tmp_path
) -> None:
    (tmp_path / "customer.yaml").write_text("escalation: {red_flag_recipients: [a@firm.test]}\n")
    row = broker()
    monkeypatch.setenv(AUDIT, row.path)
    module = _load(skill)

    async def inside_a_loop() -> int:
        return module._blind_wake("ledger_unavailable_fail_open")

    assert asyncio.run(inside_a_loop()) == 0
    line = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    metadata = json.loads(row.got[0]["row"]["metadata"])
    assert metadata["blind_wake"] is True and metadata["render_mode"] == mode
    assert line == {
        "wakeAgent": True,
        "decision_basis": "ledger_unavailable_fail_open",
        "dispatch_expected": True,
        "dispatch_variant": "failure_note",
    }


@pytest.mark.parametrize("basis", ["no_audit_writer_fail_open", "suppress_heartbeat_failed_fail_open"])
def test_a_basis_that_means_the_writer_is_broken_asks_it_for_no_row(basis, broker, monkeypatch) -> None:
    row = broker()
    monkeypatch.setenv(AUDIT, row.path)
    assert _load("deadline-miss-escalator")._blind_wake(basis) == 0
    assert row.got == []


@pytest.mark.parametrize("skill", ["lien-ledger-tracker", "medical-records-chaser"])
def test_a_missing_writer_file_reads_as_no_writer_wired(skill, monkeypatch) -> None:
    monkeypatch.setenv(AUDIT, "/tmp/unused")
    module = _load(skill)
    assert module._writer_factory() is not None
    monkeypatch.setattr(module._H, "load_sibling", lambda *_args: None)
    assert module._writer_factory() is None
