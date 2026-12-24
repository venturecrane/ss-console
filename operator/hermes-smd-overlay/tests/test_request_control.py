"""The seat's way to the request control: nothing changes where the image has none, and where it has one the poller
does what it says with each new email."""

from __future__ import annotations

import sys
import types
from pathlib import Path

import pytest

from shared import msgraph_poller, request_control
from shared.release_hold import Waiting
from tests.test_msgraph_poller import _FakeClient, _Forwarder, _poller, _raw


@pytest.fixture(autouse=True)
def _baseline(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(msgraph_poller, "_baseline_now", lambda: "2026-01-01T00:00:00Z")


@pytest.fixture
def control(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> types.ModuleType:
    """An image that carries the control, its answer set by the test."""
    (tmp_path / "root/control/live").mkdir(parents=True)
    monkeypatch.setenv(request_control.ROOT_ENV, str(tmp_path / "root"))
    monkeypatch.setattr(sys, "path", list(sys.path))
    says = types.ModuleType("control.live.listed")
    says.HOLD, says.TAKEN = "hold", "taken"
    says.listed = lambda dto: "forward"
    for name in ("control", "control.live"):
        monkeypatch.setitem(sys.modules, name, types.ModuleType(name))
    monkeypatch.setitem(sys.modules, "control.live.listed", says)
    return says


def test_an_image_without_the_control_forwards_and_its_loop_idles(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv(request_control.ROOT_ENV, str(tmp_path / "none"))
    path = list(sys.path)
    assert request_control.taken({"message_id": "m"}) is False
    turns = []
    request_control.run(lambda: len(turns) > 2, turns.append)
    assert turns == [1.0] * 3 and sys.path == path


def test_a_control_that_cannot_be_loaded_never_stops_mail(control, monkeypatch) -> None:
    monkeypatch.setitem(sys.modules, "control.live.listed", None)
    assert request_control.taken({"message_id": "m"}) is False


@pytest.mark.parametrize(("says", "gone"), [("forward", False), ("taken", True), ("other", False)])
def test_what_it_says_is_what_is_done(control, says: str, gone: bool) -> None:
    control.listed = lambda dto: says
    assert request_control.taken({}) is gone


def test_hold_waits(control) -> None:
    control.listed = lambda dto: "hold"
    with pytest.raises(Waiting):
        request_control.taken({})


def _polled(tmp_path, answers: list[str], control):
    """A poller with one email in its mailbox, and what the control says at each ask."""
    control.listed = lambda dto: answers.pop(0) if len(answers) > 1 else answers[0]
    client = _FakeClient(
        "op@client.example", [([_raw("m1", "a@firm.test")], "cursor-1", False)] * 4
    )
    forwarder = _Forwarder()
    poller = _poller(tmp_path, client, forwarder)
    assert poller._ready()
    return poller, forwarder


def test_a_held_email_is_asked_again_and_then_goes_once(tmp_path, control) -> None:
    poller, forwarder = _polled(tmp_path, ["hold", "hold", "forward"], control)
    for expected in (0, 0, 1, 1):
        poller.poll_once()
        assert len(forwarder.posts) == expected


def test_a_taken_email_starts_no_turn_and_is_not_asked_about_again(tmp_path, control) -> None:
    poller, forwarder = _polled(tmp_path, ["taken", "forward"], control)
    poller.poll_once()
    poller.poll_once()
    assert forwarder.posts == []
