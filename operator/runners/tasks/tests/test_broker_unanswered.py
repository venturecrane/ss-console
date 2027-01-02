"""A plan read whose broker did not answer is asked again; one the broker refused, or answered badly, is not.

WHY (2026-12-31): a scheduled offer check asked the seat's broker for its plan, got no answer within the client's wait,
and ended failed having read nothing, with the ending of a refusal. The broker here is a real socket; what it does with
each request is given, the last thing for every later one. Every name and answer is invented.
"""

from __future__ import annotations

import json
import socket
import subprocess
import sys
import tempfile
import threading
from document_deliverables.seat.calls import seat_errors
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from negotiation_ws_kit import Seat

from tasks import broker_socket, workspace_plan
from document_deliverables.seat.wire.broker_client import BrokerClient, BrokerError, BrokerUnanswered
from tasks.negotiation import plan_by_workspace as pbw
from tasks.negotiation_work_kind import NegotiationBroker

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from document_deliverables.seat.calls import seat_calls
from document_deliverables.seat.calls.seat_errors import unreachable
from document_deliverables.support.sitting_end import read_ending

WAIT_S = 0.3
#: What the broker does with one request: answers it, never answers, or sends these bytes and closes.
ANSWERS, SILENT = "answers", "silent"
HALF, NOTHING = b'{"ok": true, "job": {"sta', b""
REFUSAL = b'{"ok": false, "error": "not_allowed", "message": "no"}\n'
#: A whole reply (its newline came) that is not JSON, and one that lacks what was asked for.
GARBLED, LACKING = b"not json at all\n", b'{"ok": true}\n'


class Broker:
    def __init__(self, path: str, does: list[Any], verbs: Callable[[dict[str, Any]], dict[str, Any]]) -> None:
        self.path, self.does, self.verbs, self.asked = path, does, verbs, 0
        self.open: list[socket.socket] = []
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.bind(path)
        self.sock.listen(8)
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self) -> None:
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            what = self.does[min(self.asked, len(self.does) - 1)]
            self.asked += 1
            asked = conn.makefile("rb").readline()
            if what == SILENT:
                self.open.append(conn)  # held open: the client's own wait is what ends it
                continue
            with conn:
                conn.sendall(
                    what if isinstance(what, bytes) else json.dumps(self.verbs(json.loads(asked))).encode() + b"\n"
                )

    def close(self) -> None:
        for s in (self.sock, *self.open):
            s.close()


class Rig:
    """A made-up seat with one offer check waiting, its broker reached over a real socket."""

    def __init__(self, tmp: Path, folder: str, monkeypatch: pytest.MonkeyPatch) -> None:
        self.seat = Seat(tmp, monkeypatch)
        self.seat.sb.matter()
        self.task = self.seat.submit()
        self.path = f"{folder}/b"
        self.verbs = self.seat.client._request
        self.seat.work_kind.broker = NegotiationBroker(BrokerClient(self.path, timeout=WAIT_S))
        self.broker: Broker | None = None

    def serve(self, *does: Any) -> Broker:
        self.broker = Broker(self.path, list(does), self.verbs)
        return self.broker

    def plan(self) -> int:
        return workspace_plan.run(self.seat.work_kind, self.task, pbw.READER, by="workrunner")


@pytest.fixture
def rig(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Rig]:
    with tempfile.TemporaryDirectory(prefix="bun", dir="/tmp") as d:  # a socket's path has a short limit
        made = Rig(tmp_path, d, monkeypatch)
        yield made
        if made.broker:
            made.broker.close()


def _line(capsys: pytest.CaptureFixture[str]) -> dict[str, Any]:
    return json.loads(capsys.readouterr().out.strip().splitlines()[-1])


#: The run asks its broker three times: twice before it reads, and once after, for the month's spend.
@pytest.mark.parametrize("before", [0, 1, 2])
@pytest.mark.parametrize("fault", [SILENT, HALF, NOTHING], ids=["silent", "half", "nothing"])
def test_a_plan_whose_broker_did_not_answer_is_to_be_asked_again(
    rig: Rig, capsys: pytest.CaptureFixture[str], fault: Any, before: int
) -> None:
    rig.serve(*[ANSWERS] * before, fault, ANSWERS)
    assert rig.plan() == workspace_plan.RETRY
    line = _line(capsys)
    assert line["retry"] is True and "refused" not in line
    assert rig.plan() == workspace_plan.DONE and _line(capsys)["task_id"] == rig.task


def test_a_connection_refused_or_with_no_broker_there_is_to_be_asked_again(rig: Rig, capsys: Any) -> None:
    assert rig.plan() == workspace_plan.RETRY  # no socket yet: the broker is starting
    rig.serve(ANSWERS).close()  # its file is there and nobody listens
    assert rig.plan() == workspace_plan.RETRY


def test_a_connect_that_timed_out_is_to_be_asked_again(rig: Rig, monkeypatch: Any, capsys: Any) -> None:
    def connect(path: str, *, timeout: float | None) -> socket.socket:
        raise TimeoutError("timed out")

    monkeypatch.setattr(broker_socket, "connect", connect)
    assert rig.plan() == workspace_plan.RETRY


@pytest.mark.parametrize("answer", [REFUSAL, GARBLED], ids=["refusal", "garbled"])
@pytest.mark.parametrize("before", [0, 2])
def test_a_broker_that_answered_no_or_badly_is_not_asked_again(
    rig: Rig, capsys: Any, answer: bytes, before: int
) -> None:
    """FALSIFIER: catch every ``BrokerError`` as no answer, and a refusal is asked for five minutes."""
    rig.serve(*[ANSWERS] * before, answer)
    assert rig.plan() == workspace_plan.REFUSED
    assert _line(capsys) == {"ok": False, "refused": "error_broker", "code": "error_broker"}


def test_an_answer_that_lacks_what_was_asked_for_is_not_asked_again(rig: Rig, capsys: Any) -> None:
    rig.serve(ANSWERS, ANSWERS, LACKING)
    assert rig.plan() == workspace_plan.REFUSED and _line(capsys)["code"] == "error_broker"


@pytest.mark.parametrize(("fault", "code"), [(SILENT, workspace_plan.RETRY), (REFUSAL, workspace_plan.REFUSED)])
def test_the_check_of_given_papers_goes_by_the_same_rule(rig: Rig, capsys: Any, fault: Any, code: int) -> None:
    rig.serve(fault)
    assert pbw.run_given(rig.seat.work_kind, ["f1"], "workrunner") == code


@pytest.mark.parametrize(
    ("fault", "unanswered", "words"),
    [
        (HALF, True, "broker returned no JSON"),
        (NOTHING, True, "broker refused: None: None"),
        (REFUSAL, False, "broker refused: not_allowed: no"),
        (GARBLED, False, "broker returned no JSON"),
    ],
)
def test_the_client_tells_the_two_apart_in_the_words_its_other_callers_already_read(
    rig: Rig, fault: bytes, unanswered: bool, words: str
) -> None:
    """tasks.handed_seat names its answer by these words."""
    rig.serve(fault)
    with pytest.raises(BrokerError) as got:
        BrokerClient(rig.path, timeout=WAIT_S).status("t")
    assert (isinstance(got.value, BrokerUnanswered), str(got.value)) == (unanswered, words)


class Clock:
    """``time`` for seat_calls: it moves only when slept."""

    now = 0.0

    def monotonic(self) -> float:
        return self.now

    def sleep(self, s: float) -> None:
        self.now += s


@pytest.fixture
def workspace(rig: Rig, monkeypatch: Any, capsys: Any, tmp_path: Path) -> tuple[seat_calls.RealSeat, Clock]:
    """The workspace's own seat client, its command run here in place of over ssh."""
    clock = Clock()
    monkeypatch.setattr(seat_calls, "time", clock)
    monkeypatch.setattr(seat_errors, "time", clock)
    made = seat_calls.RealSeat(
        "hermes-example", Path(__file__).resolve().parents[4], log=lambda _l: None, scratch=tmp_path / "rb"
    )

    def root(argv: list[str], stdin: bytes = b"") -> subprocess.CompletedProcess[bytes]:
        capsys.readouterr()
        rc = rig.plan()
        return subprocess.CompletedProcess(argv, rc, capsys.readouterr().out.encode(), b"")

    monkeypatch.setattr(made, "_root", root)
    return made, clock


def test_an_offer_check_goes_on_once_its_broker_answers(rig: Rig, workspace: Any) -> None:
    seat, clock = workspace
    rig.serve(SILENT, HALF, ANSWERS)
    got = seat("negotiation_plan", {"task": rig.task})
    assert got["ok"] and got["task_id"] == rig.task and 0 < clock.now < seat_errors.RESTART_S


def test_a_broker_that_never_answers_ends_the_check_inside_the_wait(rig: Rig, workspace: Any) -> None:
    """Bounded: the wait spent, the check is over (``read_ending`` a wait, so the slot's row ends failed and the next
    slot reads the same papers), never a loop."""
    seat, clock = workspace
    broker = rig.serve(NOTHING)
    got = seat("negotiation_plan", {"task": rig.task})
    assert got["ok"] is False and unreachable(got["error"])
    assert seat_errors.READ_TRIES < broker.asked <= 1 + len(seat_errors.RESTART_PAUSES)
    assert clock.now < seat_errors.RESTART_S
    assert read_ending("plan", got["error"]).startswith("continue:plan_seat_unreachable")


def test_a_refused_check_is_asked_once(rig: Rig, workspace: Any) -> None:
    seat, clock = workspace
    broker = rig.serve(REFUSAL)
    assert seat("negotiation_plan", {"task": rig.task}) == {"ok": False, "error": "refused:error_broker"}
    assert broker.asked == 1 and clock.now == 0
