"""The pre-tool check answers quickly, and a check that did not finish is not a no.

On one seat Hermes gave up on the trust hook three times and refused 11 tool
calls, a hand-over among them, and every one was filed as refused by a safety rule.
"""

from __future__ import annotations

import json
import logging
import os
import socket
import tempfile
import threading
import time
from pathlib import Path

import pytest

from shared import check_stalled, gateway_identity, heartbeat, seat_config, seat_file
from shared.cost_breaker import clear_hard_stops
from shared.customer_config import CustomerConfig, CustomerConfigError, CustomerConfigMissingError
from shared.sticky_stop import DEFAULT_THRESHOLDS
from shared.trust_decision import TRUST_DECISIONS
from shared.workspace_broker import GRANT_ARG
from tests.conftest import load_plugin
from tests.test_audit_emit import FakeD1Client
from tests.test_audit_shortfall import _ledger_from
from tests.test_loop_brake_arms import _breaker, _RecordingBreaker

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
    # Asked for by name: the decision corpus also runs these tests on the code of before.
    for kept in ("_runs", "_reported"):
        getattr(check_stalled, kept, {}).clear()
    monkeypatch.setattr(check_stalled, "_last_success", float("-inf"), raising=False)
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


# -- a check that keeps stalling --------------------------------------------

LIMIT = DEFAULT_THRESHOLDS.tool_failure_hard_stop
LASTING = DEFAULT_THRESHOLDS.tool_failure_window_seconds / 2
# Seconds between calls: LIMIT stalls SLOW apart last long enough, QUICK apart do not.
SLOW, QUICK = LASTING / (LIMIT - 2) + 1, 5.0
SECRET = "the client's own words"


class _Seat:
    """Calls through both hooks, as Hermes makes them, over a real breaker."""

    def __init__(self, broker: dict, client: FakeD1Client, breaker) -> None:
        self.broker, self.client, self.breaker = broker, client, breaker
        self.good, self.calls = broker["authorize"], 0
        self.now, self.step = 1000.0, SLOW

    def call(self, tool: str, *, stalls: bool, session: str = "s-1") -> str | None:
        """One call; the refusal's words, or None when it ran."""
        self.broker["authorize"] = None if stalls else self.good
        self.calls += 1
        call_id, args = f"c-{self.calls}", {"title": SECRET}
        sent = {"tool_name": tool, "args": args, "session_id": session, "tool_call_id": call_id}
        verdict = trust.on_pre_tool_call(**sent, customer_slug="testco")
        self.post(sent, verdict["message"] if verdict else None)
        return verdict["message"] if verdict else None

    def hermes_gives_up(self, tool: str, session: str = "s-1") -> None:
        """Hermes' own refusal: the check timed out, or did within the last minute."""
        self.calls += 1
        call_id = f"c-{self.calls}"
        sent = {"tool_name": tool, "args": {}, "session_id": session, "tool_call_id": call_id}
        self.post(sent, HERMES_NAMED)

    def post(self, sent: dict, refusal: str | None) -> None:
        self.now += self.step
        if refusal is None:
            audit.on_post_tool_call(**sent, result='{"ok": true}', status="ok")
            return
        audit.on_post_tool_call(
            **sent,
            result=json.dumps({"error": refusal}),
            status="blocked",
            error_type="plugin_block",
        )

    @property
    def stopped(self) -> bool:
        try:
            self.breaker.assert_allowed()
        except Exception:  # noqa: BLE001 - the stop
            return True
        return False

    def codes(self, path: Path) -> list[str]:
        conn = _ledger_from(self.client, path)
        now = heartbeat.datetime.now(heartbeat.timezone.utc)
        return [e["code"] for e in heartbeat.count_shortfalls(conn, now).events]


@pytest.fixture()
def seat(config, broker, monkeypatch, tmp_path) -> _Seat:
    client, breaker = FakeD1Client(), _breaker(tmp_path)
    monkeypatch.setattr(check_stalled, "WAIT_SECONDS", 0.02)
    monkeypatch.setattr(check_stalled, "_LEAST_SECONDS", 0.02)
    monkeypatch.setattr(audit, "_WRITER", audit.AuditLogWriter(client))
    monkeypatch.setattr(audit, "_CUSTOMER_SLUG", "testco")
    monkeypatch.setattr(audit, "_cost_breaker", lambda: breaker)
    made = _Seat(broker[0], client, breaker)
    monkeypatch.setattr(check_stalled, "_clock", lambda: made.now, raising=False)
    return made


def _errors(caplog) -> list[str]:
    found = [r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR]
    return [text for text in found if "not answering" in text]


def _let_it_answer(monkeypatch) -> None:
    monkeypatch.setattr(check_stalled, "WAIT_SECONDS", 5.0)


def test_a_slow_minute_that_ends_stops_nothing(seat, monkeypatch, tmp_path, caplog):
    """One short of the count, a success, then as many again: the turn keeps going."""
    for _round in range(2):
        for _ in range(LIMIT - 1):
            assert seat.call(READ, stalls=True) == check_stalled.MESSAGE
        with monkeypatch.context() as m:
            _let_it_answer(m)
            assert seat.call(READ, stalls=False) is None
        assert not check_stalled._runs
    assert not seat.stopped and _errors(caplog) == []
    assert set(seat.codes(tmp_path / "l.db")) == {"callback_timeout"}


def test_stalls_in_a_row_over_two_tools_end_the_turn_and_stop_the_seat(seat, tmp_path, caplog):
    said = []
    for n in range(LIMIT):
        assert not seat.stopped
        said.append(seat.call((READ, WRITE)[n % 2], stalls=True))
    assert said == [check_stalled.MESSAGE] * (LIMIT - 1) + [check_stalled.STOP_MESSAGE]
    assert "Make the same call again" not in check_stalled.STOP_MESSAGE
    assert seat.stopped
    (error,) = _errors(caplog)
    assert str(LIMIT) in error and SECRET not in error and WRITE not in error
    codes = seat.codes(tmp_path / "l.db")
    assert sorted(codes) == ["callback_timeout"] * (LIMIT - 1) + ["callback_timeout_repeated"]


def test_stalls_past_the_count_stay_blocked_and_are_reported_once(seat, caplog):
    for _ in range(LIMIT * 2):
        last = seat.call(READ, stalls=True)
    assert last == check_stalled.STOP_MESSAGE
    assert seat.stopped and len(_errors(caplog)) == 1


def test_stalls_hermes_gave_up_on_count_the_same(seat, caplog):
    for _ in range(LIMIT - 1):
        seat.hermes_gives_up(ORDINARY)
    assert not seat.stopped
    assert seat.call(READ, stalls=True) == check_stalled.STOP_MESSAGE
    assert seat.stopped and len(_errors(caplog)) == 1


def test_a_rules_refusal_between_stalls_neither_resets_nor_counts(seat, tmp_path):
    for _ in range(LIMIT - 1):
        seat.call(READ, stalls=True)
    refused = seat.call("mcp_smokeball_delete_events", stalls=True)
    assert refused not in (None, check_stalled.MESSAGE, check_stalled.STOP_MESSAGE)
    assert not seat.stopped
    assert seat.call(READ, stalls=True) == check_stalled.STOP_MESSAGE
    assert seat.stopped
    conn = _ledger_from(seat.client, tmp_path / "l.db")
    rows = [json.loads(m) for (m,) in conn.execute("SELECT metadata FROM audit_log")]
    assert len([r for r in rows if r.get("plugin_block")]) == 1


def test_stalls_of_different_sessions_are_not_one_run(seat, caplog):
    for n in range(LIMIT * 2):
        assert seat.call(READ, stalls=True, session=f"s-{n % 4}") == check_stalled.MESSAGE
    assert not seat.stopped and _errors(caplog) == []


def test_a_seat_with_no_breaker_still_tells(seat, monkeypatch, caplog):
    monkeypatch.setattr(audit, "_cost_breaker", lambda: None)
    for _ in range(LIMIT):
        last = seat.call(READ, stalls=True)
    assert last == check_stalled.STOP_MESSAGE and len(_errors(caplog)) == 1


def test_one_hermes_timeout_and_the_minute_it_refuses_stop_nothing(
    seat, monkeypatch, tmp_path, caplog
):
    """One timeout, ten more refused inside its minute in the same words, a success."""
    seat.step = QUICK
    for n in range(11):
        seat.hermes_gives_up((ORDINARY, READ)[n % 2])
    assert seat.call(READ, stalls=True) == check_stalled.MESSAGE
    _let_it_answer(monkeypatch)
    assert seat.call(READ, stalls=False) is None
    assert not check_stalled._runs
    assert not seat.stopped and _errors(caplog) == []
    assert set(seat.codes(tmp_path / "l.db")) == {"callback_timeout"}


def test_a_full_broker_queue_refusing_at_once_stops_nothing(seat, monkeypatch, tmp_path, caplog):
    def full(*_args: object, **_kwargs: object) -> None:
        raise BlockingIOError(11, "busy")

    monkeypatch.setattr(trust, "authorize", full)
    seat.step = 0.002
    said = {seat.call(READ, stalls=False) for _ in range(LIMIT * 3)}
    assert said == {check_stalled.MESSAGE}
    assert not seat.stopped and _errors(caplog) == []
    assert set(seat.codes(tmp_path / "l.db")) == {"callback_timeout"}


def test_a_quick_run_that_goes_on_is_told_once_it_has_lasted(seat, tmp_path, caplog):
    """However far past the count, the words, the mark, the error and the stop come together."""
    seat.step = QUICK
    for _ in range(LIMIT * 2 + 1):
        assert seat.call(READ, stalls=True) == check_stalled.MESSAGE
    assert not seat.stopped and _errors(caplog) == []
    seat.now += LASTING - QUICK * LIMIT
    assert seat.call(READ, stalls=True) == check_stalled.STOP_MESSAGE
    assert seat.stopped and len(_errors(caplog)) == 1
    assert seat.codes(tmp_path / "l.db").count("callback_timeout_repeated") == 1


def test_two_slow_moments_far_apart_are_two_runs(seat, caplog):
    seat.step = QUICK
    for _ in range(2):
        for _n in range(LIMIT):
            assert seat.call(READ, stalls=True) == check_stalled.MESSAGE
        seat.now += LASTING
    assert check_stalled._runs["s-1"].stalls == LIMIT
    assert not seat.stopped and _errors(caplog) == []


def test_a_seat_where_another_session_gets_through_is_answering(seat, monkeypatch, caplog):
    for n in range(LIMIT + 2):
        assert seat.call(READ, stalls=True) == check_stalled.MESSAGE
        if n == LIMIT // 2:
            with monkeypatch.context() as m:
                _let_it_answer(m)
                assert seat.call(READ, stalls=False, session="s-2") is None
    assert check_stalled._runs["s-1"].stalls == LIMIT + 2
    assert not seat.stopped and _errors(caplog) == []


def test_the_first_stall_after_a_person_resumes_the_seat_is_a_first(seat, tmp_path):
    for _ in range(LIMIT):
        seat.call(READ, stalls=True)
    assert seat.stopped
    clear_hard_stops(captain_id="c", reason="resumed", path=str(tmp_path / "sticky.db"))
    assert seat.call(READ, stalls=True) == check_stalled.MESSAGE
    assert not seat.stopped
    assert seat.codes(tmp_path / "l.db")[-1] == "callback_timeout"
