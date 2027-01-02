"""The date, matter number or figure a refusal names is told to the model and kept nowhere.

A refusal that said "Not found: <values>" was stored whole on the blocked call's audit row, twice, and logged whole for
a send no turn made. Audit rows leave the seat daily and logged lines reach Sentry. These drive the real hooks in the
order the runtime fires them, and read EVERY field of every row and every logged line, whole.

FALSIFIER: with the values in the gate's own ``message``, each of these finds one. Every value is invented.
"""

from __future__ import annotations

import json
import logging

import pytest

from shared import (
    check_stalled,
    provenance,
    refusal_text,
    send_dispatch,
    space,
    written_messages,
)
from tests import couples_fixtures as cf
from tests import test_written_messages as scheduled
from tests.conftest import load_plugin
from tests.test_blocked_after_allow_row import (
    CLIENT,
    SEND,
    SID,
    audit,
    seat,  # noqa: F401 - the fixture
    trust,
)
from tests.test_calendar_copy_scan import real_gate  # noqa: F401 - the fixture

DRAFT = "mcp_agentmail_create_draft"
DAY, MATTER, FIGURE = "March 3, 2031", "2031-XY-417", "$88,000"
UNREAD = f"Matter {MATTER} is set for {DAY}. Her social is 123-45-6789."


class _Hooks:
    """What the plugin gives the runtime: the hook it calls is the one under test, not a function of this file's choice."""

    def __init__(self) -> None:
        self.hooks: dict[str, object] = {}

    def register_hook(self, name, fn) -> None:
        self.hooks.setdefault(name, fn)

    def __getattr__(self, _name):
        return lambda *_a, **_k: None


@pytest.fixture
def pre_hook():
    kept = send_dispatch._SENDER
    ctx = _Hooks()
    load_plugin("hermes-smd-trust").register(ctx)
    send_dispatch.set_sender(kept)
    return ctx.hooks["pre_tool_call"]


@pytest.mark.parametrize(
    "tool, text, told, kind, read",
    [
        (SEND, UNREAD, (DAY, MATTER), "date", True),
        (SEND, UNREAD, (DAY, MATTER), "date", False),
        (DRAFT, UNREAD, (DAY, MATTER), "date", True),
        (DRAFT, f"Pay {FIGURE}.", (FIGURE,), "dollar", True),
    ],
)
def test_a_refused_act_tells_the_model_and_stores_and_logs_no_value(
    seat,  # noqa: F811
    pre_hook,
    monkeypatch,
    caplog,
    tool,
    text,
    told,
    kind,
    read,
):
    caplog.set_level(logging.DEBUG)
    monkeypatch.setattr(trust.outbound, "_audit_client", lambda: (seat, "testco"))
    provenance._reset_for_tests()
    if read:
        provenance.record_read(SID, "Opened January 5, 2026.")
    args = {"to": CLIENT, "text": text}
    call = {"tool_name": tool, "args": args, "session_id": SID, "tool_call_id": "tc-1"}
    held = pre_hook(**call, customer_slug="testco")
    assert set(held) == {"action", "message"} and held["action"] == "block"
    assert [v for v in told if v not in held["message"]] == [], held["message"]
    assert "123-45-6789" not in held["message"]

    result = json.dumps({"error": held["message"]})
    # The runtime logs the start of a failed result itself.
    assert not any(value in result[:200] for value in told)
    audit.on_post_tool_call(
        **call,
        result=result,
        task_id="t",
        duration_ms=0,
        status="blocked",
        error_type="plugin_block",
    )
    rows = [json.dumps(r, default=str) for r in seat.rows()]
    completed = [r for r in seat.rows() if r["action_type"] == "TOOL_CALL_COMPLETED"]
    (md,) = [json.loads(r["metadata"]) for r in completed]
    for field in ("error_type", "trust_reason"):
        assert kind in md[field], "the row still says what kind was refused"
    logged = [record.getMessage() + str(record.exc_text or "") for record in caplog.records]
    for value in (*told, "123-45-6789"):
        assert not [line for line in rows + logged if value in line]


@pytest.mark.parametrize(
    "text, kind", [(UNREAD, "(case_number, date, ssn)"), (f"Pay {FIGURE}.", "dollar")]
)
def test_a_refused_send_no_turn_made_logs_and_keeps_no_value(
    real_gate,  # noqa: F811
    monkeypatch,
    tmp_path,
    caplog,
    text,
    kind,
):
    """A couples seat's scheduled message, whose refusal is logged at ERROR: Sentry takes that as an event."""
    caplog.set_level(logging.DEBUG)
    _plugin, wire = real_gate
    doc = cf.couples_yaml()
    doc["people"][1]["channel"] = "email"
    cf.write_seat(monkeypatch, tmp_path, doc)
    monkeypatch.setenv("SMD_COUPLES_SETTINGS_PATH", str(tmp_path / "state" / "settings.json"))
    provenance._reset_for_tests()
    due = scheduled.state(scheduled.routine(text=text))
    (record,) = written_messages.tick(
        scheduled.at(5, 14, 27), cfg=space.space_config(), state=due, telegram_send=None
    )
    assert wire == [] and kind in record.reason
    (error,) = [r.getMessage() for r in caplog.records if r.levelno == logging.ERROR]
    assert kind in error
    for line in [record.reason, *(r.getMessage() for r in caplog.records)]:
        assert not [v for v in (DAY, MATTER, FIGURE, "123-45-6789") if v in line], line


def test_a_check_that_stalls_is_a_stall_and_keeps_no_value(seat, pre_hook, monkeypatch, caplog):  # noqa: F811
    """Its refusal reaches the model word for word, so the audit plugin still knows it for a stall."""
    caplog.set_level(logging.DEBUG)

    def slow(**_kwargs):
        raise TimeoutError("timed out")

    monkeypatch.setattr(trust.outbound, "check_outbound_draft", slow)
    call = {"tool_name": DRAFT, "args": {"to": CLIENT, "text": UNREAD}, "session_id": SID}
    held = pre_hook(**call, tool_call_id="tc-1", customer_slug="testco")
    assert held == {"action": "block", "message": check_stalled.MESSAGE}
    audit.on_post_tool_call(
        **call,
        tool_call_id="tc-1",
        result=json.dumps({"error": held["message"]}),
        status="blocked",
        error_type="plugin_block",
    )
    (row,) = seat.rows()
    md = json.loads(row["metadata"])
    assert md["callback_timeout"] is True and "plugin_block" not in md
    assert md["trust_reason"].startswith(f"{check_stalled.CODE}:")
    logged = [r.getMessage() + str(r.exc_text or "") for r in caplog.records]
    for line in [json.dumps(row, default=str), *logged]:
        assert not [v for v in (DAY, MATTER, "123-45-6789") if v in line], line


def test_only_the_named_values_are_added_and_they_come_off_again():
    held = refusal_text.block("Refused (date).", ["a", "b", "a", "c", "d", "e", "f"])
    assert held["message"] == "Refused (date)."
    said = refusal_text.for_model(held)["message"]
    assert said.endswith("a; b; c; d; e and more.")
    assert refusal_text.for_record(said) == "Refused (date)."
    for other in (None, {"action": "block", "message": "x"}):
        assert refusal_text.for_model(other) == other
