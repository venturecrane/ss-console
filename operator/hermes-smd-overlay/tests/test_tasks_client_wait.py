"""A call that saves what someone asked outlasts the broker's own work on it (``shared.tasks_client``): on
2026-12-29 requests were saved after this side had stopped listening, and the turn said nothing about them."""

from __future__ import annotations

import inspect
import json
import re

import pytest

from shared import broker_socket, tasks_client
from shared.tasks_client import SAVE_SECONDS, TasksBrokerClient, TasksBrokerError

#: Each saving call, what it is given, and the broker verb it must send.
SAVES = {
    "submit": (({},), "medchron_task_submit"),
    "demand_submit": (({},), "demand_task_submit"),
    "drafting_submit": (({},), "drafting_task_submit"),
    "drafting_add_to_request": ((), "drafting_task_add_to_request"),
    "library_setup_submit": (({},), "library_setup_submit"),
    "library_setup_choose": (({},), "library_setup_choose"),
    "drafting_usage": (("drafting_usage_approve", {}), "drafting_usage_approve"),
    "litigation_submit": (({},), "litigation_task_submit"),
    "staff_reassign": (("staff_reassign_go", {}), "staff_reassign_go"),
    "records_submit": (({},), "records_task_submit"),
}


@pytest.fixture
def slow_broker(monkeypatch):
    """A broker that answers after 6 seconds of the caller's patience, without the test waiting for it."""

    def send(_path, frame, *, timeout):
        if timeout < 6:
            raise TimeoutError("timed out")
        return json.dumps(
            {"ok": True, "accepted": True, "asked": json.loads(frame)["action"]}
        ).encode()

    monkeypatch.setattr(broker_socket, "send_frame", send)
    return TasksBrokerClient(socket_path="/tmp/none.sock")


@pytest.mark.parametrize("name", sorted(SAVES))
def test_a_request_the_broker_is_slow_to_save_is_answered(slow_broker, name):
    given, verb = SAVES[name]
    assert getattr(slow_broker, name)(*given)["asked"] == verb


def test_a_read_still_gives_up_soon(slow_broker):
    with pytest.raises(TasksBrokerError):
        slow_broker.drafting_status("01J")


def test_every_submit_verb_is_one_that_waits():
    """A kind of work added later cannot send its request on the short wait."""
    source = inspect.getsource(tasks_client)
    assert re.findall(r'_request\(\{"action": "\w+_(?:submit|add_to_request|choose)"', source) == []
    assert SAVE_SECONDS > 30


def test_a_caller_that_asked_for_longer_keeps_it(monkeypatch):
    waits = []
    monkeypatch.setattr(
        broker_socket,
        "send_frame",
        lambda _p, _f, *, timeout: waits.append(timeout) or b'{"ok": true}',
    )
    TasksBrokerClient(socket_path="/tmp/none.sock", timeout=90).drafting_submit({})
    assert waits == [90]
