"""The library keeper (stock_keeper.py) on an invented firm: the keeper's own seat scripts run here against a
fake Smokeball, write record and library writer (stock_world.py). Every name, id and word is invented."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("docx", reason="python-docx is the jobs venv's")
pytest.importorskip("jobs.firmbase.own_papers", reason="the jobs runner is the jobs venv's")

from workrunner_adapters import seat_stock, stock_keeper as K, stock_keeper_state as S
from workrunner_adapters.tests import stock_world as W


class Killed(BaseException):
    """The keeper killed mid-pass: nothing in the keeper catches it."""


class Clock:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t


def _keeper(world: W.World, seat: Any, dry: bool = False, **kw: Any) -> K.Keeper:
    return K.Keeper(seat, S.home(world.root / "wr", dry), dry=dry, log=lambda _m: None, **kw)


def _state(world: W.World) -> dict[str, Any]:
    return S.read_json(S.home(world.root / "wr") / "pass.json", {})


def _new_pass(world: W.World) -> None:
    """The last pass made old: the next run begins a new one."""
    path = S.home(world.root / "wr") / "pass.json"
    st = S.read_json(path, {})
    st.update(complete_at=1, started=0)
    S.write_json(path, st)


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> W.World:
    w = W.firm(tmp_path)
    monkeypatch.setattr(seat_stock, "CHUNK", 7)  # five listing chunks for thirty matters
    return w


def test_a_full_run_stocks_exactly_the_planned_picks(world: W.World, monkeypatch: pytest.MonkeyPatch) -> None:
    """FALSIFIER: without the keeper the library holds none of the attorneys' own finals. With it, the three newest
    finished briefs per signer and every memo of each responsible attorney are stocked; the drafts are not."""
    code = _keeper(world, W.seat(world, monkeypatch)).run()
    assert code == "ok", _state(world)
    assert set(world.submitted) == W.EXPECTED and len(world.submitted) == len(W.EXPECTED)
    assert {e["attorney"] for e in world.examples} == {a.casefold() for a in W.ATTORNEYS}
    assert all(e["source_matter_id"] for e in world.examples)
    st = _state(world)
    assert st["complete_at"] > 0 and not st["started"] and st["counts"]["planned"] == len(W.EXPECTED)


def test_a_second_pass_stocks_nothing_more(world: W.World, monkeypatch: pytest.MonkeyPatch) -> None:
    seat = W.seat(world, monkeypatch)
    _keeper(world, seat).run()
    _new_pass(world)
    before = len(world.submitted)
    assert _keeper(world, seat).run() == "ok"
    assert len(world.submitted) == before


def test_killed_mid_listing_resumes_without_listing_again(world: W.World, monkeypatch: pytest.MonkeyPatch) -> None:
    seat = W.seat(world, monkeypatch)
    n = {"listing": 0}

    def kill(op: str) -> None:
        n[op] = n.get(op, 0) + 1
        if op == "listing" and n["listing"] == 3:
            raise Killed

    world.kill = kill
    with pytest.raises(Killed):
        _keeper(world, seat).run()
    world.kill = lambda op: None
    assert _keeper(world, seat).run() == "ok"
    assert sorted(world.listed) == sorted(m["id"] for m in world.matters)  # each matter listed once
    assert set(world.submitted) == W.EXPECTED


def test_killed_mid_submitting_resumes_and_never_submits_twice(world: W.World, monkeypatch: pytest.MonkeyPatch) -> None:
    seat = W.seat(world, monkeypatch)
    n = {"submit": 0}

    def kill(op: str) -> None:
        if op == "submit":
            n["submit"] += 1
            if n["submit"] == 4:
                raise Killed  # the root writer has the fourth; the keeper died before it heard

    world.kill = kill
    with pytest.raises(Killed):
        _keeper(world, seat).run()
    world.kill = lambda op: None
    judged_before = world.calls.count("judge")
    assert _keeper(world, seat).run() == "ok"
    # every candidate's verdict was kept: the one judging call is the re-check of the three examples now held
    assert world.calls.count("judge") == judged_before + 1
    assert len(world.submitted) == len(set(world.submitted))  # the one in flight was not sent again
    assert set(world.submitted) == W.EXPECTED


def test_out_of_budget_is_running_and_the_next_run_finishes(world: W.World, monkeypatch: pytest.MonkeyPatch) -> None:
    seat, clock = W.seat(world, monkeypatch), Clock()
    real = seat.listing

    def slow(ids: list[str]) -> dict[str, Any]:
        clock.t += 500
        return real(ids)

    monkeypatch.setattr(seat, "listing", slow)
    assert _keeper(world, seat, clock=clock, budget_s=1200).run() == "running"
    assert not _state(world).get("complete_at") and _state(world)["started"]
    assert _keeper(world, seat, clock=clock, budget_s=10**6).run() == "ok"
    assert sorted(world.listed) == sorted(m["id"] for m in world.matters)


def test_a_fresh_pass_and_a_switch_off_make_no_seat_call(world: W.World, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = world.root / "repo"
    (repo / "operator" / "ops-machine").mkdir(parents=True)
    reg = repo / "operator" / "ops-machine" / "workspaces.json"
    monkeypatch.setenv("OPS_REPO", str(repo))

    def switch(on: bool | None) -> None:
        wr = {} if on is None else {"stock_keeper": on}
        reg.write_text(json.dumps({"workspaces": {"x": {"app": "ops-x", "seat_app": "hermes-x", "workrunner": wr}}}))

    seat = W.seat(world, monkeypatch)
    for off in (None, False):
        switch(off)
        assert K.keep(world.root / "wr", "hermes-x", False, 60, seat=seat) == "off"
        assert K.keep(world.root / "wr", "hermes-x", True, 60, seat=seat) == "off"
    assert world.calls == []
    switch(True)
    assert K.keep(world.root / "wr", "hermes-x", False, 10**6, seat=seat) == "ok"
    world.calls.clear()
    assert K.keep(world.root / "wr", "hermes-x", False, 10**6, seat=seat) == "fresh"
    assert world.calls == []


def test_a_failed_listing_keeps_old_rows_and_the_pass_is_not_complete(
    world: W.World, monkeypatch: pytest.MonkeyPatch
) -> None:
    seat = W.seat(world, monkeypatch)
    _keeper(world, seat).run()
    _new_pass(world)
    world.fail_listing = {"M02"}
    assert _keeper(world, seat).run() == "running"
    st = _state(world)
    assert st["counts"]["unlisted"] == 1 and st["started"] and st["complete_at"] == 1
    kept = S.read_json(S.home(world.root / "wr") / "listing" / "M02.json", {})
    assert {r["id"] for r in kept["rows"]} >= {"B10", "B11"}


def test_an_unreadable_roster_stops_before_anything(world: W.World, monkeypatch: pytest.MonkeyPatch) -> None:
    for roster in (None, b"{not json", json.dumps({"schema_version": 1, "attorneys": []}).encode()):
        world.roster = roster
        assert _keeper(world, W.seat(world, monkeypatch)).run() == "roster_unreadable"
    assert "listing" not in world.calls and world.submitted == []
    assert S.health_lines(world.root / "wr", True)[0] == "STOCKRUN 0 roster_unreadable"


def test_a_seat_that_takes_no_examples_stops_after_one(world: W.World, monkeypatch: pytest.MonkeyPatch) -> None:
    """The refusal's words are the overlay's (test_stock_keeper_state pins the mark to them)."""
    reason = f"this seat does not accept examples yet ({K.EXAMPLES_OFF_MARK} is off); nothing written"
    world.answer = lambda side: {"status": "rejected", "reasons": [reason]}
    assert _keeper(world, W.seat(world, monkeypatch)).run() == "examples_not_enforced"
    assert len(world.submitted) == 1
    assert S.read_json(S.home(world.root / "wr") / "submitted.json", {}) == {}  # tried again once switched on


def test_a_pending_submit_is_never_sent_again(world: W.World, monkeypatch: pytest.MonkeyPatch) -> None:
    world.answer = lambda side: {"status": "accepted_pending_install", "reasons": []}
    seat = W.seat(world, monkeypatch)
    _keeper(world, seat).run()
    first = list(world.submitted)
    _new_pass(world)
    assert _keeper(world, seat).run() == "ok"
    assert world.submitted == first and set(first) == W.EXPECTED  # held its slot; nothing more planned


def test_a_retired_file_is_never_stocked_again(world: W.World, monkeypatch: pytest.MonkeyPatch) -> None:
    world.superseded = [{"file_id": "OLD-COPY", "sha256": W.sha(world.blobs["B03"]), "retired": True}]
    _keeper(world, W.seat(world, monkeypatch)).run()
    assert "B03" not in world.submitted and "B00" in world.submitted  # the next newest took its place


def _operator_files(world: W.World) -> None:
    """OP1: a brief the Operator created on M01 (its own bytes); CPY: a copy it uploaded on M05 of the firm's B12."""
    world.add("M01", "OP1", "Mediation Brief final.docx", W.brief(W.ATTORNEYS[0], "op"), "2026-08-01T00:00:00Z", "U-op")
    world.add("M05", "CPY", "Mediation Brief copy.docx", world.blobs["B12"], "2026-08-02T00:00:00Z", "U-op")
    op = W.sha(world.blobs["OP1"])
    world.record([
        ("r1", "2026-07-01T00:00:00Z", "", {"phase": "result", "method": "POST", "path": "/matters/M01/documents/files", "returned_id": "OP1", "status": 200}),
        ("r2", "2026-07-01T00:00:01Z", op, {"phase": "result", "method": "PUT", "path": "/matters/M01/documents/files/OP1/content", "status": 200}),
        ("r3", "2026-07-02T00:00:00Z", "", {"phase": "result", "method": "POST", "path": "/matters/M05/documents/files", "returned_id": "CPY", "status": 200}),
        ("r4", "2026-07-02T00:00:01Z", W.sha(world.blobs["B12"]), {"phase": "result", "method": "PUT", "path": "/matters/M05/documents/files/CPY/content", "status": 200}),
    ])  # fmt: skip


def test_an_operator_file_is_refused_and_when_held_is_stockbad(world: W.World, monkeypatch: pytest.MonkeyPatch) -> None:
    """FALSIFIER: the Operator's own brief is the newest on M01; stocked, our words become the attorney's voice."""
    _operator_files(world)
    key = W.ATTORNEYS[0].casefold()
    world.examples = [
        {"file_id": "OP1", "sha256": W.sha(world.blobs["OP1"]), "kind": "mediation_brief", "attorney": key,
         "set_type": None, "source_matter_id": "M01", "size": 10, "accepted_at": "x"},
        {"file_id": "CPY", "sha256": W.sha(world.blobs["B12"]), "kind": "mediation_brief", "attorney": "x",
         "set_type": None, "source_matter_id": "M05", "size": 10, "accepted_at": "x"},
    ]  # fmt: skip
    assert _keeper(world, W.seat(world, monkeypatch)).run() == "ok"
    assert "OP1" not in world.submitted and "CPY" not in world.submitted
    verdicts = S.read_json(S.home(world.root / "wr") / "verdicts.json", {})
    assert verdicts["mediation_brief|OP1|v-OP1"]["code"] == "operator_paper"
    lines = S.health_lines(world.root / "wr", True)
    assert "STOCKBAD mediation_brief OP1 operator_created" in lines
    assert not any(" CPY " in ln for ln in lines)  # the firm's own bytes, copied: not the Operator's words


def test_dry_writes_nothing_real_and_submits_nothing(world: W.World, monkeypatch: pytest.MonkeyPatch) -> None:
    code = _keeper(world, W.seat(world, monkeypatch), dry=True).run()
    assert code == "ok" and world.submitted == []
    assert not S.home(world.root / "wr").exists()
    dry = S.read_json(S.home(world.root / "wr", dry=True) / "pass.json", {})
    assert dry["counts"]["planned"] == len(W.EXPECTED)


def test_purge_and_probe_a_matter(world: W.World, monkeypatch: pytest.MonkeyPatch) -> None:
    _keeper(world, W.seat(world, monkeypatch)).run()
    _keeper(world, W.seat(world, monkeypatch), dry=True).run()
    wr = world.root / "wr"
    assert S.probe(wr, "M02")
    assert K.main(["probe", str(wr), "--matter", "M02"]) == 1
    assert K.main(["purge", str(wr), "--matter", "M02"]) == 0
    assert S.probe(wr, "M02") == [] and S.probe(wr, "M01")
