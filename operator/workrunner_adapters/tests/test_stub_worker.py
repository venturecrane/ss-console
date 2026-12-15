"""The stub worker: a dry sitting that runs every code step, check and the dry filing with no paid call.

A job is first run for real by the seat driver on the fake seat with the fake agent program, which leaves its
home with recorded answers, as a workspace keeps them. The fake agent program is then removed and the network
shut: the stub sitting runs the same request on those answers alone and reaches the dry filing; without them,
each session is answered empty and the kind's own checks hold it. Every paid path raises while a stub sitting
runs and is back after; a metered workspace refuses a real agent for a dry sitting.
"""

from __future__ import annotations

import argparse
import os
import socket
import sqlite3
import sys
from pathlib import Path
from typing import Any

import pytest

from workrunner_adapters import direct_model, dry_sitting, seat_job, worker_cli, wrapper_api
from workrunner_adapters.stub_worker import Answers, PaidPathRefused, StubModel, StubWorker, stub_paths
from workrunner_adapters.tests.test_rehearse_job import FAKE
from workrunner_adapters.tests.test_seat_job import JOB, FakeSeat
from workrunner_adapters.worker_cli import CliWorker


def _recorded(tmp: Path) -> Path:
    """A delivered job's home on the fake workspace, then no agent program left to run."""
    (tmp / "fake.py").write_text(FAKE)
    os.environ["FAKE_MODE"] = "ok"
    try:
        end = seat_job.run_job(JOB, home_root=tmp / "workrunner", seat=FakeSeat(),
                               make_worker=lambda: CliWorker(f"{sys.executable} {tmp / 'fake.py'} {tmp}"), cap_usd=20.0)  # fmt: skip
    finally:
        del os.environ["FAKE_MODE"]
    assert end == "delivered"
    (tmp / "fake.py").unlink()
    return tmp / "workrunner" / JOB


def _args(out: Path, answers_from: Path | None) -> argparse.Namespace:
    a = dry_sitting.build_parser().parse_args(
        [JOB, "--dry", "--seat-app", "hermes-x", "--repo", "/nowhere", "--out", str(out)]
    )
    a.answers_from = str(answers_from) if answers_from else None
    return a


@pytest.fixture
def no_network(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    tried: list[Any] = []

    def connect(self: socket.socket, address: Any) -> None:
        tried.append(address)
        raise OSError("no network in a stub sitting")

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket.socket, "connect_ex", connect)
    return tried


def test_the_default_dry_worker_is_the_stub() -> None:
    assert _args(Path("/o"), None).worker == "stub"


def test_a_stub_sitting_on_saved_answers_reaches_the_dry_filing_with_no_call(
    tmp_path: Path, no_network: list[Any]
) -> None:
    home = _recorded(tmp_path)
    seat = FakeSeat()
    line = dry_sitting.run_with_worker(_args(tmp_path / "dry", home), seat)
    assert line["ending"] == "delivered" and line["filed"] == 1, line
    assert line["stub"]["served_exact"] + line["stub"].get("served_changed", 0) >= 2
    assert "stubbed" not in line["stub"] and no_network == []
    assert set(seat.ops) <= dry_sitting.READ_OPS | {"drafting_levers"}, seat.ops  # no write reached the seat
    assert (tmp_path / "dry" / "filed" / "Responses SI 1.docx").read_bytes() == b"PK fake word file"


def test_without_saved_answers_each_step_is_answered_empty_and_the_kind_holds_it(
    tmp_path: Path, no_network: list[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path / "nohome"))  # no ~/workrunner/<job> to find
    line = dry_sitting.run_with_worker(_args(tmp_path / "dry", None), FakeSeat())
    assert not str(line["ending"]).startswith("delivered"), line  # the kind's own checks refused an empty run
    assert line["stub"]["answers_held"] == 0 and line["stub"]["stubbed"] >= 1 and no_network == []
    assert not (tmp_path / "dry" / "filed").exists()


def test_every_paid_path_raises_in_a_stub_sitting_and_is_back_after(tmp_path: Path, no_network: list[Any]) -> None:
    answers = Answers(None)
    with stub_paths(answers):
        with pytest.raises(PaidPathRefused):
            worker_cli.walled(deadline=0.0)
        with pytest.raises(PaidPathRefused):
            worker_cli.CliWorker(None)
        assert wrapper_api.WrapperClient().ready() is False
        with pytest.raises(PaidPathRefused):
            wrapper_api.WrapperClient().messages.create(model="m", messages=[])
        port, route = direct_model.for_workspace(tmp_path, ["facts", "vision"])
        assert isinstance(port, StubModel) and route["direct"] and route["batch"]  # the batch round is planned
        replies = port.call_many([("1:1:pages:facts:a:0000aaaa", {}), ("1:1:pages:facts:b:0000bbbb", {})])
        assert [r.cost_micros for r in replies] == [0, 0] and replies[0].content["text"] == ""
        assert isinstance(seat_job.standin_ports(tmp_path / "s.db").model, StubModel)
    assert worker_cli.CliWorker is CliWorker and answers.counts["stubbed"] == 2 and no_network == []
    assert not isinstance(seat_job.standin_ports(tmp_path / "t.db").model, StubModel)


def test_a_stub_session_writes_the_saved_files(tmp_path: Path) -> None:
    home = _recorded(tmp_path)
    answers = Answers(home)
    conn = sqlite3.connect(home / "state" / "state.db")
    (key,) = conn.execute("SELECT call_key FROM calls WHERE step = 'draft' LIMIT 1").fetchone()
    conn.close()
    reply = StubWorker(answers).run(f"9:1:draft:{key}:ffff", {"out_dir": str(tmp_path / "out")})
    assert reply.ok and reply.usage_micros == 0 and (tmp_path / "out" / "result.json").is_file()
    assert answers.counts == {"served_changed": 1}


def test_a_metered_workspace_refuses_a_real_agent_for_a_dry_sitting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    wrapper = tmp_path / "wrapper"
    wrapper.write_text("#!/bin/sh\necho 'usage: workrunner-agent <in> <out> <budget_usd> <timeout_s>'\nexit 2\n")
    wrapper.chmod(0o755)
    monkeypatch.setenv("HOME", str(tmp_path))  # no tool secrets file: the wrapper's answer alone refuses
    monkeypatch.setenv("SMD_OPS_WORKSPACE_MARKER", str(tmp_path / "no-marker"))
    monkeypatch.setattr(worker_cli, "WALLED_AGENT", (str(wrapper),))
    for worker in ("subscription", "walled"):
        argv = [JOB, "--dry", "--seat-app", "hermes-x", "--repo", "/nowhere", "--out", str(tmp_path / worker)]
        with pytest.raises(SystemExit, match="refused"):
            dry_sitting.main([*argv, "--worker", worker])
