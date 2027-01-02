"""The litigation task as a $0 dry sitting's child runs it (``TASKS_SEAT=dry``, ``TASKS_MODEL_CLIENT=stub``):
the real task, the real filing and read-back, on a seat that takes reads and never a write, and a model client
that calls nothing.

* with the matter's saved reads laid (what a past run paid for), it reaches the filing: the workbooks are kept
  in the out folder, read back by hash from there, and the fake seat underneath received no write;
* with no saved reads, every call gets the reply that says nothing and the task holds on its own checks;
* no network is opened, and any path to a real model client raises.

Every name, number and date is invented (litigation_testkit.py).
"""

from __future__ import annotations

import datetime as dt
import json
import shutil
import socket
from pathlib import Path

import pytest

from litigation_testkit import M1, LitSeat, ScriptedLit, make_inputs, make_task, matter_docs
from document_deliverables.seat.wire import seat as seat_mod
from tasks.dry_seat import DRY_OUT_ENV, FILINGS, WRITES_LOG, DryRunSeat, open_dry
from tasks.litigation.run import LitigationRun
from document_deliverables.matter_file.paid import session
from document_deliverables.matter_file.paid.stub_client import PaidPathRefused, StubClient

TODAY = dt.date(2026, 10, 7)


@pytest.fixture(autouse=True)
def _pricing(tmp_path: Path, pricing_path: Path) -> None:
    (tmp_path / "pricing.json").write_text(pricing_path.read_text())


@pytest.fixture
def no_network(monkeypatch: pytest.MonkeyPatch) -> list[object]:
    """Every socket connection refused, and counted: a dry child that opened one would fail here."""
    tried: list[object] = []

    def refuse(self: socket.socket, address: object) -> None:
        tried.append(address)
        raise OSError("a dry child opened a network connection")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket.socket, "connect_ex", refuse)
    return tried


def _run(tmp_path: Path, task: str, seat: object, client: object) -> LitigationRun:
    return LitigationRun(
        make_task(tmp_path / task),
        inputs_dir=str(make_inputs(tmp_path / f"inputs-{task}")),
        pricing=str(tmp_path / "pricing.json"),
        state_dir=tmp_path / f"state-{task}",
        seat_factory=lambda: seat,
        client=client,
        log=lambda m: None,
        today=lambda: TODAY,
        readback_pause=0.0,
    )


def _saved_reads(tmp_path: Path) -> Path:
    """A past run's data folder: the task run once for real on its own fake seat and scripted model."""
    past = _run(tmp_path, "past", LitSeat({M1: matter_docs()}), ScriptedLit())
    assert past.run().verdict == "delivered"
    return tmp_path / "past" / "data"


def _lay_reads(saved: Path, task_data: Path) -> int:
    n = 0
    for read in sorted(saved.glob("m/*/read[123].json")):
        dest = task_data / read.relative_to(saved)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(read, dest)
        n += 1
    return n


def test_with_saved_reads_the_dry_child_reaches_the_filing_and_no_write_reaches_the_seat(tmp_path, no_network):
    saved = _saved_reads(tmp_path)
    make_task(tmp_path / "dry")
    assert _lay_reads(saved, tmp_path / "dry" / "data") >= 2
    fake, out = LitSeat({M1: matter_docs()}), tmp_path / "out"
    client = StubClient()
    v = _run(tmp_path, "dry", DryRunSeat(fake, out, slug="example-seat", probe="/x/seat-probe.sh"), client).run()
    assert v.verdict == "delivered", v.reason
    assert client.calls == [], "every read was served from the saved reads: no model was asked"
    # Nothing reached the seat underneath: no folder, no file.
    assert fake.created == [] and fake.sent == []
    # Every write logged as the command it would send; every filing kept with the sha256 the read-back proved.
    log = (out / WRITES_LOG).read_text().splitlines()
    assert any("<workspace_seat._FOLDER_SCRIPT>" in line for line in log)
    assert sum("<workspace_seat._ADD_SCRIPT>" in line for line in log) == len(v.files) >= 2
    filings = json.loads((out / FILINGS).read_text())
    assert [f["sha256"] for f in filings] == [f["sha256"] for f in v.files]
    assert sorted(p.name for p in (out / "filed").iterdir()) == sorted(f["kept"] for f in filings)
    assert no_network == []


def test_with_no_saved_reads_the_stages_hold_on_their_own_checks(tmp_path, no_network):
    fake, out = LitSeat({M1: matter_docs()}), tmp_path / "out"
    client = StubClient()
    v = _run(tmp_path, "dry", DryRunSeat(fake, out), client).run()
    assert v.verdict in ("held", "failed") and v.verdict != "delivered"
    assert client.calls, "the reads were asked, and each got the reply that says nothing"
    assert fake.created == [] and fake.sent == []
    assert not (out / "filed").exists()
    assert no_network == []


def test_a_second_matter_variation_files_nothing_on_the_seat_either(tmp_path, no_network):
    """A variation the fix was not built from: a list over a matter whose listing differs (one document fewer)."""
    docs = matter_docs()[:-1]
    fake, out = LitSeat({M1: docs}), tmp_path / "out"
    v = _run(tmp_path, "dry", DryRunSeat(fake, out), StubClient()).run()
    assert v.verdict != "delivered"
    assert fake.created == [] and fake.sent == []


def test_a_dry_connector_write_is_logged_and_never_sent(tmp_path):
    fake, out = LitSeat({M1: matter_docs()}), tmp_path / "out"
    dry = DryRunSeat(fake, out)
    assert dry.client.get("/staff")["value"]  # a read goes through
    assert dry.client.request("PATCH", f"/matters/{M1}", json={"x": 1}) == {}
    assert "PATCH" in (out / WRITES_LOG).read_text()


def test_the_stub_client_calls_no_network_and_refuses_any_other_path(no_network, monkeypatch):
    import anthropic

    for name in ("Anthropic", "AsyncAnthropic"):  # restored after: the stub shuts them for its whole process
        monkeypatch.setattr(anthropic, name, getattr(anthropic, name))
    monkeypatch.setenv(session.CLIENT_ENV, "stub")
    client = session.env_client()
    assert isinstance(client, StubClient)
    msg = client.messages.create(model="m", max_tokens=10, messages=[{"role": "user", "content": "x"}])
    assert msg.content[0].text == "" and msg.stop_reason == "end_turn" and msg.usage.output_tokens == 0
    with pytest.raises(PaidPathRefused):
        client.messages.count_tokens(model="m", messages=[])
    with pytest.raises(PaidPathRefused):  # the process's own SDK client is shut too
        anthropic.Anthropic(api_key="not-a-key")
    assert no_network == []


def test_the_dry_backend_needs_an_out_folder(tmp_path, monkeypatch):
    monkeypatch.setenv(seat_mod.SEAT_ENV, "dry")
    monkeypatch.delenv(DRY_OUT_ENV, raising=False)
    with pytest.raises(seat_mod.SeatError):
        seat_mod.open_seat("example-seat")
    monkeypatch.setenv(DRY_OUT_ENV, str(tmp_path / "out"))
    got = open_dry("example-seat", inner=LitSeat({M1: matter_docs()}))
    assert isinstance(got, DryRunSeat) and got.out == tmp_path / "out"
