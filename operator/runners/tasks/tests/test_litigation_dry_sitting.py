"""A litigation status list as a $0 DRY SITTING (document_deliverables/support/dry_sitting.py), end to end: the work
runner's own sitting (litigation_sitting.py) and the task runner's own task (``tasks litigate``), against the
REAL broker and the REAL kind on the seat side, with no seat write of any kind and no model call.

The seat underneath answers reads only (``_ReadOnlySeat``: any write it is asked raises, so a write that got
past the dry seat fails the test); the child runs in this process under the environment the sitting gives it
(``TASKS_SEAT=dry``, ``TASKS_MODEL_CLIENT=stub``, its data under the sitting's out folder), its Smokeball the
litigation testkit's tenant underneath the dry seat backend.

* with the saved reads of a past run of the list, the sitting reaches the dry filing: the workbooks are kept in
  ``<out>/filed/`` and read back from there, the delivery is the dry answer, and the ledger row never moved;
* with none, every read gets the reply that says nothing and the task holds on its own gates;
* the workspace's real kind data is copied, never written; no network is opened.

Every name, id and value here is invented."""

from __future__ import annotations

import hashlib
import io
import json
import socket
import sys
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

import datetime as dt

from litigation_testkit import LIBRARY, M1, LitSeat, ScriptedLit, make_inputs, make_task, matter_docs
from workspace_broker.tests import test_litigation_verbs as lv
from test_litigation_workspace import seat, _waiting  # noqa: F401 - pytest finds the imported fixture by name

from tasks import budget
from document_deliverables.seat.wire import seat as seat_mod
from document_deliverables.seat.wire import workspace_seat
from tasks.dry_seat import DRY_OUT_ENV, FILINGS, WRITES_LOG
from tasks.litigation import manifest
from tasks.litigation import workspace_task as wj
from tasks.litigation.run import LitigationRun
from document_deliverables.matter_file.papers import store as page_store
from document_deliverables.matter_file.paid import session as paid_session
from document_deliverables.support import dry_sitting
from document_deliverables.support import litigation_sitting as ls
from document_deliverables.seat.calls.seat_litigation import inputs_known

#: The seat's read-only ops a dry sitting may ask of it.
READS = {"envelope", "litigation_envelope", "litigation_inputs", "litigation_textcache", "litigation_state"}


class _ReadOnlySeat:
    """The seat's side for reads, answered by the seat's own commands in-process; any other op raises."""

    def __init__(self, work_kind: Any) -> None:
        self.work_kind, self.calls = work_kind, []
        self.probe = "/nonexistent/seat-probe.sh"
        self.layout = {"TASKS_PYTHON": "/opt/tasks/bin/python"}

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        self.calls.append(op)
        if op.endswith("envelope") and op != "litigation_envelope":
            return {"ok": False, "error": "not_queued"}  # every other kind's queue: not this task
        if op not in READS:
            raise AssertionError(f"a write reached the seat: {op}")
        task, by, dry = args.get("task", ""), "workrunner", bool(args.get("dry"))
        if op == "litigation_envelope":
            return {"ok": True, "task": json.loads((self.work_kind.queue / f"{task}.json").read_text())}
        try:
            if op == "litigation_inputs":
                return inputs_known(
                    wj.inputs(self.work_kind, task, by=by, with_state=bool(args.get("with_state")), dry=dry)
                )
            if op == "litigation_state":
                return wj.state(self.work_kind, task, by=by, dry=dry)
            with open(args["dest"], "wb") as out:
                return {"ok": True, "files": wj.textcache(self.work_kind, task, by=by, out=out, dry=dry)}
        except wj.Refused as exc:
            return {"ok": False, "error": "refused", "why": str(exc)}


def _tenant() -> LitSeat:
    t = LitSeat({M1: matter_docs()})
    real = t.list_files
    t.list_files = lambda mid: real(LIBRARY if mid == lv.LIBRARY else mid)  # type: ignore[method-assign]
    return t


@pytest.fixture(autouse=True)
def _quick_readback(monkeypatch) -> None:
    from tasks.proof import readback

    monkeypatch.setattr(readback, "READBACK_PAUSE_SECONDS", 0.0)


@pytest.fixture
def no_network(monkeypatch: pytest.MonkeyPatch) -> list[object]:
    tried: list[object] = []

    def refuse(self: socket.socket, address: object) -> None:
        tried.append(address)
        raise OSError("a dry sitting opened a network connection")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket.socket, "connect_ex", refuse)
    return tried


def _child(tenant: LitSeat, pricing: Path, out: Path, monkeypatch, seen: dict[str, str]) -> Any:
    """``tasks litigate`` run in this process under the environment the dry sitting gives the child: its seat
    the REAL dry backend (opened by ``open_seat`` from that environment) over the tenant, its model client the
    one the environment names."""
    import anthropic
    from tasks import __main__ as tasks_main

    for name in ("Anthropic", "AsyncAnthropic"):  # the stub shuts these for its process: restored after the test
        monkeypatch.setattr(anthropic, name, getattr(anthropic, name))

    def run(argv: list[str], **kw: Any) -> Any:
        env = dict(kw["env"])
        seen.update({k: env[k] for k in (seat_mod.SEAT_ENV, paid_session.CLIENT_ENV, DRY_OUT_ENV,
                                          manifest.DATA_ENV, page_store.ENV)})  # fmt: skip
        env[budget.PRICING_ENV] = str(pricing)
        for k in (seat_mod.SEAT_ENV, paid_session.CLIENT_ENV, DRY_OUT_ENV, budget.PRICING_ENV, manifest.DATA_ENV,
                  page_store.ENV):  # fmt: skip
            monkeypatch.setenv(k, env[k])
        monkeypatch.setattr(workspace_seat, "WorkspaceSeat", lambda _slug, probe=None: tenant)
        assert argv[1:4] == ["-m", "tasks", "litigate"]
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = tasks_main.main(argv[3:])
        return SimpleNamespace(stdout=buf.getvalue(), returncode=code)

    return run


def _past_run(tmp_path: Path, pricing: Path) -> Path:
    """A past run of the list on this matter, for real on its own fake seat and model: its home keeps its reads."""
    home = tmp_path / "past-home"
    (tmp_path / "pricing.json").write_text(pricing.read_text())
    r = LitigationRun(
        make_task(home / ls.TASK),
        inputs_dir=str(make_inputs(tmp_path / "past-inputs")),
        pricing=str(tmp_path / "pricing.json"),
        state_dir=tmp_path / "past-state",
        seat_factory=lambda: LitSeat({M1: matter_docs()}),
        client=ScriptedLit(),
        log=lambda m: None,
        today=lambda: dt.date(2026, 10, 7),
        readback_pause=0.0,
    )
    assert r.run().verdict == "delivered"
    return home


def _tree(root: Path) -> dict[str, str]:
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}  # fmt: skip


def _real_data(tmp_path: Path) -> Path:
    """The workspace's own kind data, seeded as a workspace keeps it."""
    data = tmp_path / "workspace" / ls.DATA
    sd = data / "litigation" / "state"
    sd.mkdir(parents=True)
    (sd / ls.SEEDED).write_text('{"files": 0}')
    tc = data / "litigation" / "textcache"
    tc.mkdir(parents=True)
    (tc / ls.SEEDED).write_text('{"files": 0}')
    return data


def _sit(seat, tmp_path, monkeypatch, pricing_path, answers: Path | None) -> tuple[str, dict, _ReadOnlySeat, Path]:
    broker, work_kind, _db = seat
    jid = _waiting(seat)
    before = broker.litigation._db.read(jid)
    out, real = tmp_path / "out", _real_data(tmp_path)
    tree = _tree(real)
    seen: dict[str, str] = {}
    monkeypatch.setattr(ls, "run_child", _with_run(_child(_tenant(), pricing_path, out, monkeypatch, seen)))
    ops = _ReadOnlySeat(work_kind)
    argv = [jid, "--dry", "--seat-app", "hermes-example", "--repo", ".", "--out", str(out),
            "--litigation-data-from", str(real)]  # fmt: skip
    if answers is not None:
        argv += ["--answers-from", str(answers)]
    line = dry_sitting.run(dry_sitting.build_parser().parse_args(argv), ops, lambda: None)
    assert broker.litigation._db.read(jid) == before, "the ledger row never moved: nothing was written to it"
    assert all(op in READS or op.endswith("envelope") for op in ops.calls)
    assert _tree(real) == tree, "the workspace's own lane data was copied, never written"
    assert seen[seat_mod.SEAT_ENV] == "dry" and seen[paid_session.CLIENT_ENV] == "stub"
    assert seen[DRY_OUT_ENV] == str(out)
    for k in (manifest.DATA_ENV, page_store.ENV):
        assert Path(seen[k]).resolve().is_relative_to(out.resolve()), k
    return jid, line, ops, out


def _with_run(run: Any) -> Any:
    real = ls.run_child

    def run_child(home, jd, task_id, probe, timeout_s, _run, doors=None):
        return real(home, jd, task_id, probe, timeout_s, run, doors)

    return run_child


def test_with_saved_reads_the_dry_sitting_reaches_the_dry_filing(seat, tmp_path, monkeypatch, pricing_path, no_network):
    past = _past_run(tmp_path, pricing_path)
    jid, line, ops, out = _sit(seat, tmp_path, monkeypatch, pricing_path, answers=past)
    assert line["ending"] == "delivered", line
    lit = line["child_job"]
    assert lit["data"] == "copied" and lit["reads_laid"] >= 2 and lit["verdict"] == "delivered"
    filings = json.loads((out / FILINGS).read_text())
    assert lit["child_filed"] == len(filings) >= 2 and line["filed"] == len(filings)
    assert sorted(p.name for p in (out / "filed").iterdir()) == sorted(f["kept"] for f in filings)
    log = (out / WRITES_LOG).read_text()
    assert "litigation_take" not in ops.calls and "litigation_deliver" not in ops.calls
    assert "workspace_task take" in log and "workspace_task deliver" in log and "<workspace_seat._ADD_SCRIPT>" in log
    verdict = json.loads((out / dry_sitting.LITIGATION_VERDICT).read_text())
    assert verdict["verdict"] == "delivered" and [f["sha256"] for f in verdict["files"]] == [
        f["sha256"] for f in filings
    ]
    assert no_network == []


def test_with_no_saved_reads_the_stages_hold_on_their_own_checks(seat, tmp_path, monkeypatch, pricing_path, no_network):
    jid, line, ops, out = _sit(seat, tmp_path, monkeypatch, pricing_path, answers=None)
    assert line["ending"].startswith("could_not:"), line
    assert line["child_job"]["verdict"] == "held" and line["child_job"]["reads_laid"] == 0
    assert not (out / "filed").exists()
    assert no_network == []


def test_a_dry_read_of_a_task_never_taken_is_refused_to_anyone_but_the_workspace(seat) -> None:
    _broker, work_kind, _db = seat
    jid = _waiting(seat)
    with pytest.raises(wj.Refused):
        wj.inputs(work_kind, jid, by="workrunner")  # without --dry a task not taken is never read
    assert wj.inputs(work_kind, jid, by="workrunner", dry=True)["ok"] is True
    with pytest.raises(wj.Refused):
        wj.inputs(work_kind, jid, by="somebody-else", dry=True)
    with pytest.raises(wj.Refused):
        wj.inputs(work_kind, "01KTJ0BX00000000000000ZZZZ", by="workrunner", dry=True)


def test_a_dry_litigation_task_never_runs_outside_its_out_folder(tmp_path) -> None:
    from document_deliverables.support import litigation_dry

    with pytest.raises(litigation_dry.OutsideScratch):
        litigation_dry.lay_scratch(tmp_path / "elsewhere" / "job", tmp_path / "out", None, None)
