"""``seat_litigation state <row>``: one word for a run the seat queued, and never a word for a seat that did not
answer; and the note a request's build leaves on its record. Every value is invented."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from document_deliverables.plumbing import ready_made
from document_deliverables.support import seat_calls, seat_litigation as sl

REPO = Path(__file__).resolve().parents[4]
ROW = "01HZZZZZZZZZZZZZZZZZZZZZZZ"
LINE = ["state", ROW, "--seat-app", "hermes-example", "--repo", str(REPO), "--home", "/nowhere"]


def answering(monkeypatch, out: bytes, code: int = 0) -> list[list[str]]:
    asked: list[list[str]] = []

    def root(self, argv, stdin=b"", timeout_s=0):
        asked.append(argv)
        return subprocess.CompletedProcess(argv, code, out, b"")

    monkeypatch.setattr(seat_calls.RealSeat, "_root", root)
    monkeypatch.setattr(seat_calls.time, "sleep", lambda _s: None)
    return asked


@pytest.mark.parametrize(
    ("state", "word"),
    [
        ("queued", "queued"),
        ("running", "running"),
        ("delivered", "delivered"),
        ("failed", "failed"),
        ("held", "failed"),
    ],
)
def test_each_state_is_a_word_the_coordinator_knows_and_a_held_one_is_over(monkeypatch, capsys, state, word):
    """FALSIFIER: print ``held`` as it is, and a run the seat holds for SMD is started again until it is given up on."""
    asked = answering(monkeypatch, b'noise\n@@SEAT@@{"ok": true, "state": "%s"}\n' % state.encode())
    assert sl.main(LINE) == 0
    assert capsys.readouterr().out == f"{word}\n" and word in ready_made.GOING + ready_made.OVER
    assert len(asked) == 1 and asked[0][-1] == ROW


def test_every_state_the_ledger_has_is_a_word_here():
    from workspace_broker import litigation_ledger

    assert set(sl.ROW_WORDS) == set(litigation_ledger.STATES)


@pytest.mark.parametrize(
    "out", [b'@@SEAT@@{"ok": true, "state": null}\n', b'@@SEAT@@{"ok": true, "state": "other"}\n', b""]
)
def test_an_unknown_row_and_no_answer_exit_nonzero_and_print_nothing(monkeypatch, capsys, out):
    asked = answering(monkeypatch, out)
    assert sl.main(LINE) == 1
    assert capsys.readouterr().out == ""
    assert (len(asked) == 1) if out else (len(asked) >= seat_calls.READ_TRIES)  # no answer is asked again


def test_any_other_verb_is_refused(capsys):
    assert sl.main(["take", *LINE[1:]]) == 2 and capsys.readouterr().out == ""


def test_the_seats_script_reads_the_row_through_the_brokers_status(monkeypatch, capsys):
    from tasks import broker_client  # pyright: ignore[reportMissingImports] - the task runner
    from tasks.seat_env import SOCKET_ENV  # pyright: ignore[reportMissingImports] - the task runner

    monkeypatch.setenv(SOCKET_ENV, "/nowhere.sock")
    asked = []

    def request(self, payload):
        asked.append(payload)
        return {"ok": True, "job": {"task_id": ROW, "state": "running"} if payload["task_id"] == ROW else None}

    monkeypatch.setattr(broker_client.BrokerClient, "_request", request)
    for task, want in ((ROW, '"running"'), ("gone", "null")):
        monkeypatch.setattr("sys.argv", ["-c", task])
        exec(compile(sl.ROW_SCRIPT, "state", "exec"), {})  # noqa: S102 - the module's own constant, as the seat runs it
        assert capsys.readouterr().out == '@@SEAT@@{"ok": true, "state": %s}\n' % want
    assert [a["action"] for a in asked] == ["litigation_task_status"] * 2


def test_a_builds_note_is_the_seats_own_progress_line_with_its_counts(monkeypatch):
    from tasks.litigation import workspace_task  # pyright: ignore[reportMissingImports] - the task runner

    asked = answering(monkeypatch, b'{"ok": true}\n')
    seat = seat_calls.RealSeat("hermes-example", REPO, log=lambda _line: None)
    counts = {"matters_total": 3, "counts": {"late": 1}}
    assert seat("litigation_progress", {"task": ROW, "marker": "built", "cents": 700, "counts": counts})["ok"]
    assert seat("litigation_progress", {"task": ROW, "marker": "stopped", "cents": 0})["ok"]
    for argv in asked:
        assert argv[1:5] == ["-m", "tasks.litigation.workspace_task", "progress", ROW]
    assert asked[0][5:] == ["built", "--cents", "700", "--counts", json.dumps(counts), "--by", "workrunner"]
    assert asked[1][5:] == ["stopped", "--cents", "0", "--by", "workrunner"]
    assert workspace_task._counts(asked[0][9]) == counts  # as the seat reads it
