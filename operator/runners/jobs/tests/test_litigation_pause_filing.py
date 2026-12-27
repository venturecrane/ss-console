"""The client pauses the Operator while a litigation run the seat queued is under way: the save the seat refuses is made
once after the resume, by the same run, and the firm is told once.

The real sitting, its real ``jobs litigate`` child, filing and seat commands; the practice system and the model are the
testkits' stand-ins. Every name and value is made up."""

from __future__ import annotations

import json
import time

import pytest

import test_litigation_reassign as reassign
from litigation_testkit import LIBRARY, ScriptedLit
from test_litigation_workspace_route import _in_process, _SeatOps, _tenant, _waiting, seat  # noqa: F401 - the seat fixture, which pytest finds by name
from test_pause_slots import stop

from jobs import filing, lane_proof, workspace_take
from jobs.workspace_seat import SeatPaused
from workrunner_adapters import litigation_sitting as ls, seat_take


class PausedOps(_SeatOps):
    """The seat's take as its command answers it: a pause with its code."""

    def __call__(self, op, args):
        try:
            return super().__call__(op, args)
        except workspace_take.Paused as exc:
            return {"ok": False, "error": f"take_{exc.code}", "code": exc.code}


@pytest.mark.parametrize("refused", ["create_folder", "add_file"])
def test_a_list_paused_as_it_is_saved_is_saved_once_after_and_never_ends_failed(
    seat, tmp_path, monkeypatch, pricing_path, refused
) -> None:
    """FALSIFIER: keep the send's intent row on a refused send, and the list is never sent; hand the run's failed word
    to the seat, and SMD is told to finish it by hand."""
    broker, lane, _db = seat
    jid = _waiting(seat)
    env = json.loads((lane.queue / f"{jid}.json").read_text())
    tenant, model = _tenant(), ScriptedLit()
    writes: list[str] = []
    naps: list[float] = []

    def guarded(name):
        real = getattr(tenant, name)

        def call(*a, **kw):
            if name == refused and not naps and not writes.count("refused"):
                stop(lane, "HARD_STOP")
            if lane_paused():
                writes.append("refused")
                raise SeatPaused
            writes.append(name)
            return real(*a, **kw)

        return call

    def lane_paused() -> bool:
        return lane_proof.seat_paused(lane)

    for name in ("create_folder", "add_file"):
        monkeypatch.setattr(tenant, name, guarded(name))

    def nap(s: float) -> None:
        naps.append(s)
        if len(naps) == 3:
            stop(lane, "OK")

    monkeypatch.setattr(seat_take, "time", type("T", (), {"sleep": staticmethod(nap), "monotonic": time.monotonic}))
    monkeypatch.setenv(seat_take.OWN_PROGRAM, f"{jid} litigation-1")
    ops = PausedOps(lane)
    children: list[int] = []  # the paid calls made before each start of the job
    inner = _in_process(tenant, model, pricing_path, monkeypatch)

    def run(argv, **kw):
        children.append(len(model.calls))
        return inner(argv, **kw)

    end = ls.run_litigation(jid, home=tmp_path / "wr" / jid, seat=ops, make_worker=lambda: None, cap_usd=30.0,
                            envelope=env, run=run, deadline=time.monotonic() + 3600)  # fmt: skip
    assert end == "delivered", end
    assert writes.count("refused") == 1 and len(naps) == 3
    assert len(children) == 2  # run again only once the seat says the pause is over
    assert children[1] == len(model.calls) > 0  # and nothing is read or paid for twice
    names = [filing.full_name(f) for f in tenant.list_files(LIBRARY)]
    assert len(names) == len(set(names)) == writes.count("add_file") > 0
    assert ops.calls.count("litigation_deliver") == 1
    assert broker.litigation._db.read(jid)["state"] == "delivered"


def test_a_reassignment_paused_between_two_cases_stops_there_and_goes_on_after(tmp_path) -> None:
    """The variation: another report, whose writes are changes to cases and tasks, not a file."""
    v = reassign.Vendor(reassign.world())
    real, tried, pause = v.request, [], {"after": 1}

    def request(method, path, **kw):
        if method != "GET":
            tried.append(path)
            if pause["after"] is not None and len(tried) > pause["after"]:
                raise SeatPaused
        return real(method, path, **kw)

    v.request = request
    r = reassign.make_run(tmp_path, v)
    said = reassign.verdict(r)
    assert ls._paused(said), said
    assert len(tried) == 2  # one landed, one refused: no other case is tried against a paused seat

    pause["after"] = None
    again = reassign.run_mod.ReassignRun(
        r.job.job_dir, inputs_dir=str(tmp_path / "inputs"), seat_factory=lambda: reassign.Seat(v), log=lambda m: None,
        poll_seconds=0.0, settle_seconds=0.0, write_pause=0.0, sleep=lambda s: None,
    )  # fmt: skip
    out = reassign.verdict(again)
    assert out["verdict"] == "delivered" and out["counts"]["cases_moved"] == 2
    assert tried.count(tried[0]) == 1  # what had landed is not written again


@pytest.mark.parametrize(
    "verdict",
    [{"verdict": "failed", "reason": "unexpected: SeatError at file: no payload"},
     {"verdict": "held", "reason": "gates: a matter was never read"}, {"verdict": "delivered"}],
)  # fmt: skip
def test_no_other_ending_is_read_as_a_pause(verdict) -> None:
    assert not ls._paused(verdict)
