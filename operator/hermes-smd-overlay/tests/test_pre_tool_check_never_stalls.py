"""The pre-tool check answers quickly, and a check that did not finish is not a no.

On one seat Hermes gave up on the trust hook three times and refused 11 tool
calls, a hand-over among them, and every one was filed as refused by a safety rule.
"""

from __future__ import annotations

import json
import os
import socket
import tempfile
import threading
import time
from pathlib import Path

import pytest
from core.caretaker import heartbeat

from shared import check_stalled, gateway_identity, seat_config, seat_file
from shared.customer_config import CustomerConfig, CustomerConfigError, CustomerConfigMissingError
from shared.trust_decision import TRUST_DECISIONS
from shared.workspace_broker import GRANT_ARG
from tests.conftest import load_plugin
from tests.test_audit_emit import FakeD1Client
from tests.test_audit_shortfall import _ledger_from
from tests.test_loop_brake_arms import _RecordingBreaker

trust = load_plugin("hermes-smd-trust")
audit = load_plugin("hermes-smd-audit")

READ = "workspace_drive_list"
WRITE = "workspace_docs_create"
ORDINARY = "mcp_smokeball_list_matters"
# Hermes v1.0.1 (1432f26), hermes_cli/plugins_dispatch.py: the two forms of
# ``_pre_tool_call_timeout_block_message``, and the block for a hook that raised.
HERMES_NAMED = (
    "pre_tool_call plugin 'hermes-smd-trust' timed out or is still running "
    "(disable or fix plugin 'hermes-smd-trust' if tools remain blocked)"
)
HERMES_UNNAMED = "pre_tool_call plugin callback timed out or is still running"
HERMES_RAISED = (
    "pre_tool_call plugin callback on_pre_tool_call (plugin 'hermes-smd-trust') "
    "raised RuntimeError: the vendor timed out or is still running"
)

SEAT = """\
customer_id: testco
vertical: law-firm
personas:
  - slug: marcus
    entitlements:
      exposure: {internal_write: autonomous, external_send: approval}
"""


@pytest.fixture()
def config(tmp_path, monkeypatch) -> Path:
    path = tmp_path / "customer.yaml"
    path.write_text(SEAT)
    time.sleep(seat_file._SETTLE_SECONDS * 1.5)
    monkeypatch.setenv("SMD_CUSTOMER_YAML_PATH", str(path))
    monkeypatch.setenv("SMD_EXPOSURE_OVERRIDE_DB_PATH", str(tmp_path / "ovr.db"))
    monkeypatch.setenv("SMD_CUSTOMER_SLUG", "testco")
    monkeypatch.setenv("HERMES_ACTIVE_PROFILE", "marcus")
    monkeypatch.setattr(trust, "_paused_hard", lambda: False)
    TRUST_DECISIONS.clear()
    gateway_identity._reset_for_tests()
    yield path
    TRUST_DECISIONS.clear()
    gateway_identity._reset_for_tests()


@pytest.fixture()
def parses(monkeypatch) -> list[int]:
    seen: list[int] = []
    real = seat_config.parse
    monkeypatch.setattr(seat_config, "parse", lambda source: (seen.append(1), real(source))[1])
    return seen


def _check(tool: str, args: dict | None = None, call_id: str = "call-1") -> dict | None:
    return trust.on_pre_tool_call(
        tool_name=tool,
        args={} if args is None else args,
        session_id="s-1",
        tool_call_id=call_id,
        customer_slug="testco",
    )


# -- the config is parsed once per version of the file ----------------------


def test_many_calls_parse_an_unchanged_config_once(config, parses):
    for n in range(20):
        assert _check(ORDINARY, call_id=f"c{n}") is None
    assert len(parses) == 1


def test_calls_that_arrive_together_share_one_parse(config, parses):
    threads = [threading.Thread(target=CustomerConfig.from_volume) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(parses) == 1


def _vertical() -> str:
    return CustomerConfig.from_volume().vertical


def _same_mtime(path: Path, before: os.stat_result) -> None:
    os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))


def test_a_file_replaced_by_rename_with_the_same_time_and_size_is_read_again(config):
    before = config.stat()
    assert _vertical() == "law-firm"
    new = config.with_name("next.yaml")
    new.write_text(SEAT.replace("law-firm", "farm-law"))
    _same_mtime(new, before)
    os.replace(new, config)
    assert (config.stat().st_size, config.stat().st_mtime_ns) == (
        before.st_size,
        before.st_mtime_ns,
    )
    assert _vertical() == "farm-law"


def test_a_file_rewritten_in_place_is_read_again_whatever_its_times_say(config):
    before = config.stat()
    assert _vertical() == "law-firm"
    config.write_text(SEAT.replace("law-firm", "farm-law"))
    _same_mtime(config, before)
    assert _vertical() == "farm-law"


def test_a_change_of_size_or_time_is_read_again(config, parses):
    _vertical()
    config.write_text(SEAT.replace("law-firm", "a-longer-word"))
    assert _vertical() == "a-longer-word"
    time.sleep(seat_file._SETTLE_SECONDS * 1.5)
    _vertical()
    settled = len(parses)
    _vertical()
    assert len(parses) == settled
    os.utime(config, (1, 1))
    _vertical()
    assert len(parses) == settled + 1


def test_a_file_written_a_moment_ago_is_not_kept(config):
    """Two writes inside one tick of the filesystem clock leave every stamp equal."""
    config.write_text(SEAT)
    _vertical()
    assert (str(config), seat_config.parse) not in seat_file._kept


def test_a_broken_or_missing_file_raises_even_after_a_good_read(config):
    assert _vertical() == "law-firm"
    config.write_text("personas: [unclosed\n")
    for _ in range(2):
        with pytest.raises(CustomerConfigError, match="not valid YAML"):
            CustomerConfig.from_volume()
    config.write_text("")
    with pytest.raises(CustomerConfigError, match="is empty"):
        CustomerConfig.from_volume()
    config.unlink()
    with pytest.raises(CustomerConfigMissingError):
        CustomerConfig.from_volume()


def test_what_one_reader_does_to_the_config_never_reaches_the_next(config):
    first = CustomerConfig.from_volume().personas[0]
    first["entitlements"]["exposure"]["external_send"] = "autonomous"
    second = CustomerConfig.from_volume().personas[0]
    assert second["entitlements"]["exposure"]["external_send"] == "approval"


# -- a broker that does not answer ------------------------------------------


@pytest.fixture()
def broker(monkeypatch):
    """A broker socket. ``answers`` maps an action to a reply, to None (never
    answers) or to a list of bytes sent one at a time; ``asked`` is what arrived."""
    with tempfile.TemporaryDirectory(dir="/tmp") as folder:
        path = f"{folder}/b.sock"
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        server.bind(path)
        server.listen(8)
        stop = threading.Event()
        answers: dict = {
            "health": {"ok": True, "caller_is_gateway": True},
            "authorize": {"ok": True, "grant": "g-1", "payload_digest": "d-1"},
            "audit_append": {"ok": True},
        }
        asked: list[str] = []

        def serve(conn: socket.socket) -> None:
            with conn:
                line = conn.makefile("rb").readline()
                action = json.loads(line)["action"]
                asked.append(action)
                reply = answers[action]
                try:
                    if reply is None:
                        stop.wait(20)
                    elif isinstance(reply, list):
                        for piece in reply:
                            conn.sendall(piece)
                            stop.wait(0.1)
                    else:
                        conn.sendall(json.dumps(reply).encode() + b"\n")
                except OSError:
                    pass

        def accept() -> None:
            while True:
                try:
                    conn, _ = server.accept()
                except OSError:
                    return
                threading.Thread(target=serve, args=(conn,), daemon=True).start()

        threading.Thread(target=accept, daemon=True).start()
        monkeypatch.setenv("SMD_WORKSPACE_BROKER_SOCKET", path)
        monkeypatch.setenv("SMD_AUDIT_BROKER_SOCKET", path)
        monkeypatch.setattr(check_stalled, "WAIT_SECONDS", 0.4)
        yield answers, asked
        stop.set()
        server.close()


@pytest.mark.parametrize("tool", [READ, WRITE])
@pytest.mark.parametrize(
    "silent",
    [
        {"authorize": None},
        {"audit_append": None},
        {"authorize": [b" "] * 50},
        {"health": None, "authorize": None, "audit_append": None},
    ],
    ids=["authorize", "record", "trickle", "everything"],
)
def test_a_silent_broker_is_a_quick_refusal_that_may_be_tried_again(
    config, broker, monkeypatch, tool, silent
):
    monkeypatch.setenv("SMD_GATEWAY_PID", str(os.getpid()))
    broker[0].update(silent)
    args: dict = {"title": "Test"} if tool == WRITE else {}
    started = time.monotonic()
    verdict = _check(tool, args)
    assert time.monotonic() - started < 1.5
    assert verdict == {"action": "block", "message": check_stalled.MESSAGE}
    assert GRANT_ARG not in args
    decision = TRUST_DECISIONS.peek("call-1", tool)
    assert decision is not None and not decision.allowed
    assert check_stalled.stalled(json.dumps({"error": verdict["message"]}), decision)


def test_a_broker_that_answers_decides_as_before(config, broker):
    answers, asked = broker
    args = {"title": "Test"}
    assert _check(WRITE, args) is None
    assert args[GRANT_ARG] == "g-1"
    assert asked == ["health", "authorize", "audit_append"]
    answers["authorize"] = {"ok": False, "error": "PermissionError", "message": "not this caller"}
    refused = _check(WRITE, {"title": "Test"}, call_id="call-2")
    assert refused is not None and refused["message"] != check_stalled.MESSAGE
    decision = TRUST_DECISIONS.peek("call-2", WRITE)
    assert decision is not None
    assert not check_stalled.stalled(json.dumps({"error": refused["message"]}), decision)


def test_the_call_tried_again_goes_through_once_the_broker_answers(config, broker):
    answers, _ = broker
    good, answers["authorize"] = answers["authorize"], None
    assert _check(READ) is not None
    answers["authorize"] = good
    assert _check(READ, call_id="call-2") is None


def test_the_wait_is_the_checks_alone():
    """Outside a check every client keeps its own limit; a new check starts afresh."""

    @check_stalled.bounded
    def hook(**_: object) -> list[float]:
        given = []
        for _n in range(2):
            with check_stalled.waiting(30.0) as seconds:
                given.append(seconds)
                time.sleep(0.05)
        return given

    first = hook()
    assert first[0] == check_stalled.WAIT_SECONDS and first[1] < first[0]
    assert hook()[0] == check_stalled.WAIT_SECONDS
    with check_stalled.waiting(30.0) as seconds:
        assert seconds == 30.0


# -- how the call is filed --------------------------------------------------


def _file(monkeypatch, tmp_path, tool: str, message: str) -> tuple[list, dict, list]:
    """Hermes' post_tool_call for a blocked call: (brake, the row, the shortfalls)."""
    client, brake = FakeD1Client(), _RecordingBreaker()
    monkeypatch.setattr(audit, "_WRITER", audit.AuditLogWriter(client))
    monkeypatch.setattr(audit, "_CUSTOMER_SLUG", "testco")
    monkeypatch.setattr(audit, "_cost_breaker", lambda: brake)
    audit.on_post_tool_call(
        tool_name=tool,
        args={},
        result=json.dumps({"error": message}),
        session_id="s-1",
        tool_call_id="call-1",
        status="blocked",
        error_type="plugin_block",
    )
    conn = _ledger_from(client, tmp_path / "ledger.db")
    row = json.loads(conn.execute("SELECT metadata FROM audit_log").fetchone()[0])
    facts = heartbeat.count_shortfalls(conn, heartbeat.datetime.now(heartbeat.timezone.utc))
    return brake.calls, row, [(e["class"], e["code"]) for e in facts.events]


@pytest.mark.parametrize("message", [HERMES_NAMED, HERMES_UNNAMED])
@pytest.mark.parametrize("tool", [ORDINARY, "mcp_msgraph_mail_create_draft", "web_search"])
def test_a_hook_hermes_gave_up_on_is_filed_as_a_stall(config, monkeypatch, tmp_path, tool, message):
    brake, row, events = _file(monkeypatch, tmp_path, tool, message)
    assert brake == []
    assert row["callback_timeout"] is True and "plugin_block" not in row
    assert events == [("failed", "callback_timeout")]


def test_our_own_stall_is_filed_the_same_way(config, broker, monkeypatch, tmp_path):
    broker[0]["authorize"] = None
    verdict = _check(READ)
    assert verdict is not None
    brake, row, events = _file(monkeypatch, tmp_path, READ, verdict["message"])
    assert brake == []
    assert row["callback_timeout"] is True and "plugin_block" not in row
    assert events == [("failed", "callback_timeout")]


def test_a_rules_refusal_is_still_a_refusal_whatever_words_it_carries(
    config, monkeypatch, tmp_path
):
    verdict = _check("mcp_smokeball_delete_events", {"note": HERMES_NAMED})
    assert verdict is not None
    brake, row, events = _file(
        monkeypatch, tmp_path, "mcp_smokeball_delete_events", verdict["message"]
    )
    assert brake == [("refusal", "mcp_smokeball_delete_events")]
    assert row["plugin_block"] is True and "callback_timeout" not in row
    assert [klass for klass, _ in events] == ["not_allowed"]


@pytest.mark.parametrize("message", [HERMES_RAISED, f"Refused: {HERMES_NAMED}", "Refused: no"])
def test_a_hook_that_raised_or_quotes_the_words_did_not_stall(message):
    assert not check_stalled.hermes_gave_up(json.dumps({"error": message}))


def test_a_refusal_recorded_after_hermes_stopped_waiting_stays_a_refusal(
    config, monkeypatch, tmp_path
):
    assert _check("mcp_smokeball_delete_events") is not None
    brake, row, _ = _file(monkeypatch, tmp_path, "mcp_smokeball_delete_events", HERMES_NAMED)
    assert brake == [("refusal", "mcp_smokeball_delete_events")]
    assert row["plugin_block"] is True and "callback_timeout" not in row


@pytest.mark.parametrize(
    ("delivered", "filed"),
    [
        ("Refused: this conversation's space could not be resolved.", "plugin_block"),
        (HERMES_NAMED, "callback_timeout"),
    ],
    ids=["another plugin refused", "hermes gave up too"],
)
def test_what_was_delivered_decides_when_our_own_check_also_stalled(
    config, broker, monkeypatch, tmp_path, delivered, filed
):
    """Hermes runs every plugin's hook and delivers the first block."""
    broker[0]["authorize"] = None
    assert _check(WRITE, {"title": "Test"}) is not None
    brake, row, events = _file(monkeypatch, tmp_path, WRITE, delivered)
    refused = filed == "plugin_block"
    assert brake == ([("refusal", WRITE)] if refused else [])
    assert [key for key in ("plugin_block", "callback_timeout") if key in row] == [filed]
    assert [klass for klass, _ in events] == (["not_allowed"] if refused else ["failed"])


SEND_A = {"to": "a@x.test", "subject": "A", "body": "first"}


@pytest.mark.parametrize(
    ("tool", "stalled", "later"),
    [
        ("smd_send_message", SEND_A, {"to": "b@x.test", "subject": "B", "body": "second"}),
        ("smd_send_message", SEND_A, SEND_A),
        (
            "mcp_smokeball_create_task",
            {"matter_id": "m-1", "subject": "one"},
            {"matter_id": "m-1", "subject": "two"},
        ),
    ],
    ids=["another send", "the same send", "another task on the matter"],
)
def test_a_stalled_call_is_reported_whatever_worked_later(
    config, monkeypatch, tmp_path, tool, stalled, later
):
    """The row cannot say a later call was the same one, so none clears it."""
    client = FakeD1Client()
    monkeypatch.setattr(audit, "_WRITER", audit.AuditLogWriter(client))
    monkeypatch.setattr(audit, "_CUSTOMER_SLUG", "testco")
    monkeypatch.setattr(audit, "_cost_breaker", _RecordingBreaker)
    blocked = {"status": "blocked", "error_type": "plugin_block"}
    for call_id, args, result, ending in (
        ("call-1", stalled, {"error": HERMES_NAMED}, blocked),
        ("call-2", later, {"ok": True}, {"status": "ok"}),
    ):
        audit.on_post_tool_call(
            tool_name=tool,
            args=args,
            result=json.dumps(result),
            session_id="s-1",
            tool_call_id=call_id,
            **ending,
        )
    conn = _ledger_from(client, tmp_path / "ledger.db")
    facts = heartbeat.count_shortfalls(conn, heartbeat.datetime.now(heartbeat.timezone.utc))
    assert [(e["class"], e["code"]) for e in facts.events] == [("failed", "callback_timeout")]
