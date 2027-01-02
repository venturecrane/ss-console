"""``seat_negotiation state <row>``: one word for the row, and never a word for a seat that did not answer."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from document_deliverables.seat.calls import seat_calls, seat_negotiation as sn

REPO = Path(__file__).resolve().parents[4]
ROW = "01HZZZZZZZZZZZZZZZZZZZZZZZ"
LINE = ["state", ROW, "--seat-app", "hermes-example", "--repo", str(REPO), "--home", "/nowhere"]


def answering(monkeypatch, out: bytes) -> list[list[str]]:
    asked: list[list[str]] = []

    def root(self, argv, stdin=b"", timeout_s=0):
        asked.append(argv)
        return subprocess.CompletedProcess(argv, 0, out, b"")

    monkeypatch.setattr(seat_calls.RealSeat, "_root", root)
    monkeypatch.setattr(seat_calls.time, "sleep", lambda _s: None)
    return asked


@pytest.mark.parametrize("word", ["queued", "running", "delivered", "failed"])
def test_each_state_is_one_word(monkeypatch, capsys, word):
    asked = answering(monkeypatch, b'noise\n@@SEAT@@{"ok": true, "state": "%s"}\n' % word.encode())
    assert sn.main(LINE) == 0
    assert capsys.readouterr().out == f"{word}\n"
    assert len(asked) == 1 and asked[0][-1] == ROW


@pytest.mark.parametrize(
    "out", [b'@@SEAT@@{"ok": true, "state": null}\n', b'@@SEAT@@{"ok": true, "state": "other"}\n', b""]
)
def test_an_unknown_row_and_no_answer_exit_nonzero_and_print_nothing(monkeypatch, capsys, out):
    asked = answering(monkeypatch, out)
    assert sn.main(LINE) == 1
    assert capsys.readouterr().out == ""
    assert (len(asked) == 1) if out else (len(asked) >= seat_calls.READ_TRIES)  # no answer is asked again


def test_the_seats_script_reads_the_row_through_the_brokers_status(monkeypatch, capsys):
    from document_deliverables.seat.wire import broker_client
    from document_deliverables.seat.wire.seat_env import SOCKET_ENV

    monkeypatch.setenv(SOCKET_ENV, "/nowhere.sock")
    asked = []

    def request(self, payload):
        asked.append(payload)
        return {"ok": True, "job": {"task_id": ROW, "state": "running"} if payload["task_id"] == ROW else None}

    monkeypatch.setattr(broker_client.BrokerClient, "_request", request)
    for task, want in ((ROW, '"running"'), ("gone", "null")):
        monkeypatch.setattr("sys.argv", ["-c", task])
        exec(compile(sn.STATE_SCRIPT, "state", "exec"), {})  # noqa: S102 - the module's own constant, as the seat runs it
        assert capsys.readouterr().out == '@@SEAT@@{"ok": true, "state": %s}\n' % want
    assert asked[0] == {"action": "negotiation_task_status", "task_id": ROW}
