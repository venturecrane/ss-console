"""The reader's keeps acted on side by side by kind, and the seat's slow reads made once (stock_reader_answer.lanes,
PassSeat, 2026-12-23). The seat here is a fake whose answers take time; every name, id and kind is invented."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("jobs.firmbase.own_papers", reason="the jobs runner is the jobs venv's")

from workrunner_adapters import library_find as F
from workrunner_adapters import stock_keeper_state as S
from workrunner_adapters import stock_reader as R
from workrunner_adapters import stock_reader_answer as A

ONE, OTHER = "complaint", "answer"  # two kinds every library holds a slot for
WAIT = 0.3  # the fake seat's answer to one keep


def _cands(n: int) -> dict[str, dict[str, Any]]:
    return {f"F{i}": {"id": f"F{i}", "matter_id": f"M{i}", "sha256": f"{i:x}" * 64, "path": "/nowhere"}
            for i in range(1, n + 1)}  # fmt: skip


def _answer(items: list[dict[str, Any]]) -> str:
    return json.dumps({"type": "result", "result": json.dumps({"verdicts": items}), "total_cost_usd": 0.1})


def _keep(pid: str, kind: str, attorney: str = "Pat Example") -> dict[str, Any]:
    return {"id": pid, "verdict": "keep", "kind": kind, "why_code": "finished_paper", "attorney": attorney,
            "signed_as": attorney}  # fmt: skip


class _Clock:
    """Each keep's start and end, and the most running at once."""

    def __init__(self, never: set[str] | None = None) -> None:
        self.spans: dict[str, tuple[float, float]] = {}
        self.never, self.now, self.most, self._lock = never or set(), 0, 0, threading.Lock()

    def keep(self, _seat: Any, _keeper: Path, cand: dict[str, Any], *_a: Any, **_k: Any) -> str:
        with self._lock:
            self.now += 1
            self.most = max(self.most, self.now)
        began = time.monotonic()
        time.sleep(WAIT * (3 if cand["id"] in self.never else 1))  # an answer that never comes: the wait's end
        with self._lock:
            self.now -= 1
        self.spans[cand["id"]] = (began, time.monotonic())
        return "not_kept timeout no answer read" if cand["id"] in self.never else f"kept {_a[1]}"


def _apply(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, items: list[dict[str, Any]], clock: _Clock):
    keeper = S.home(tmp_path / "wr")
    got = _cands(len(items))
    monkeypatch.setattr(F, "keep", clock.keep)
    ids = {f"P{i}": f"F{i}" for i in range(1, len(items) + 1)}
    monkeypatch.setattr(A, "opaque", lambda _g: ids)
    began = time.monotonic()
    out = A.apply(keeper, object(), got, _answer(items))
    return out, time.monotonic() - began, keeper


def test_one_kinds_keeps_stay_in_turn_and_another_kinds_runs_beside_them(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two keeps of one kind for one attorney (one slot) and one of another kind: the slot's two run one after the
    other in the answer's order, so the second's room check sees the first; the other kind's waits beside them.

    FALSIFIER: every keep ran in turn, each waiting out the seat's answer before the next began, so a pass's acts
    took the sum of every keep's wait."""
    clock = _Clock()
    items = [_keep("P1", ONE), _keep("P2", OTHER), _keep("P3", ONE)]
    out, took, keeper = _apply(tmp_path, monkeypatch, items, clock)
    assert out == ("", 3, 0, 3)
    assert clock.spans["F1"][1] <= clock.spans["F3"][0]  # one slot: in the answer's order, never overlapping
    assert clock.spans["F2"][0] < clock.spans["F1"][1]  # the other kind began while the first waited
    assert clock.most == A.KEEP_AT_ONCE
    assert took < 2.6 * WAIT  # two waits and a little, not three
    judged = (R.state(keeper, time.time()) or {})["judged"]
    assert {t.split("|")[0] for t, v in judged.items() if v["said"].startswith("kept")} == {"F1", "F2", "F3"}


def test_an_answer_that_never_comes_holds_up_only_its_own_kind(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Three keeps, one of each of three kinds, the seat never answering one: the other two are acted on and
    recorded while it waits, and it is left unconfirmed (not cached, read again), never counted kept.

    VARIATION: not the case the fix was built from (two kinds, every answer coming)."""
    clock = _Clock(never={"F2"})
    items = [_keep("P1", ONE), _keep("P2", "cross_complaint"), _keep("P3", OTHER)]
    out, took, keeper = _apply(tmp_path, monkeypatch, items, clock)
    assert out == ("", 3, 0, 3)
    assert clock.most <= A.KEEP_AT_ONCE
    assert clock.spans["F3"][1] <= clock.spans["F2"][1]  # the third finished while the silent one still waited
    assert took < 4 * WAIT  # in turn: 1 + 3 + 1 waits
    judged = (R.state(keeper, time.time()) or {})["judged"]
    assert sorted(t.split("|")[0] for t in judged) == ["F1", "F3"]  # the unconfirmed one is read again


def test_nots_and_new_kinds_share_one_lane_and_unknown_kinds_join_it(tmp_path: Path) -> None:
    """The open-kind cap counts every not and every new kind's keep before it: they all keep one lane, in order;
    a keep of a kind there is takes its kind's lane whatever it is called in the answer."""
    keeper = S.home(tmp_path / "wr")
    new = {**_keep("P2", "Notice Of Something Invented"), "new_kind_description": "an invented notice"}
    notone = {"id": "P3", "verdict": "not", "kind": ONE, "why_code": "not_finished"}
    items = [_keep("P1", ONE), new, notone, _keep("P4", ONE.upper()), _keep("P5", "Never A Kind")]
    got = A.lanes(keeper, items)
    assert [[i["id"] for i in lane] for lane in got] == [["P1", "P4"], ["P2", "P3", "P5"]]


class _Seat:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self.roster_ok, self.whose = False, {"M1": None}

    def roster(self) -> dict[str, Any]:
        self.calls.append("roster")
        return {"ok": True, "names": ["Pat Example"]} if self.roster_ok else {"ok": False, "error": "x"}

    def responsible(self, matter_id: str) -> str | None:
        self.calls.append(f"whose {matter_id}")
        return self.whose.get(matter_id, "Pat Example")

    def ledger(self) -> dict[str, Any]:
        self.calls.append("ledger")
        return {"ok": True}


def test_the_roster_and_a_matters_attorney_are_read_once_and_a_failed_read_again() -> None:
    """Read once for the answer: the roster, and each matter's responsible attorney; a read that failed is read
    again, and the ledger, which every keep's room check needs as it is, goes to the seat every time."""
    seat = _Seat()
    p = A.PassSeat(seat)
    assert not p.roster()["ok"] and not p.roster()["ok"]
    seat.roster_ok = True
    assert p.roster()["ok"] and p.roster()["ok"]
    assert p.responsible("M1") is None and p.responsible("M1") is None
    assert p.responsible("M2") == "Pat Example" and p.responsible("M2") == "Pat Example"
    p.ledger()
    p.ledger()
    assert seat.calls == ["roster", "roster", "roster", "whose M1", "whose M1", "whose M2", "ledger", "ledger"]


def test_a_pass_records_its_keeps_and_its_apply_seconds_even_when_the_acts_fail(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``apply`` is written when the acts end, however they end, so a pass that broke mid-act still leaves its
    seconds for the next one's plan."""
    keeper = S.home(tmp_path / "wr")
    S.write_json(keeper / R.STATE, {"lifetime_usd": 0.0})

    def broken(*_a: Any, **_k: Any) -> Any:
        raise RuntimeError("the seat went away")

    monkeypatch.setattr(A, "apply", broken)
    secs: dict[str, float] = {"pull": 1.0, "model": 2.0}
    with pytest.raises(RuntimeError):
        R._acts(keeper, time.time(), object(), {}, "", secs)
    got = (R.state(keeper, time.time()) or {})[R.STEP_S]
    assert set(got) == {"pull", "model", "apply"} and got["apply"] >= 0


def test_a_stop_during_a_lanes_first_keep_starts_none_of_the_rest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A stop (SIGTERM, raised as an exit) arriving while a lane's first keep waits on the seat: that keep ends
    with its own checks, the lane's other keeps are never made or submitted, nothing of theirs is cached, and the
    stop is raised.

    FALSIFIER: a lane acted on every item it held once it had begun, a stop seen only when a lane started."""
    import os
    import signal

    keeper, made = S.home(tmp_path / "wr"), []

    def keep(_seat: Any, _keeper: Path, cand: dict[str, Any], *a: Any, **_k: Any) -> str:
        made.append(cand["id"])
        if cand["id"] == "F1":
            time.sleep(WAIT / 3)  # both lanes under way before the stop
            os.kill(os.getpid(), signal.SIGTERM)
        time.sleep(WAIT)
        return f"kept {a[1]}"

    def stopped(_n: int, _f: Any) -> None:
        raise SystemExit(143)

    monkeypatch.setattr(F, "keep", keep)
    monkeypatch.setattr(A, "opaque", lambda _g: {f"P{i}": f"F{i}" for i in range(1, 5)})
    before = signal.signal(signal.SIGTERM, stopped)
    try:
        items = [_keep("P1", ONE), _keep("P2", ONE), _keep("P3", ONE), _keep("P4", OTHER)]
        with pytest.raises(SystemExit):
            A.apply(keeper, object(), _cands(4), _answer(items))
    finally:
        signal.signal(signal.SIGTERM, before)
    time.sleep(3 * WAIT)  # long enough for the lane to have gone on, had it gone on
    assert "F1" in made and "F2" not in made and "F3" not in made
    judged = (R.state(keeper, time.time()) or {}).get("judged") or {}
    assert not {t.split("|")[0] for t in judged} & {"F2", "F3"}
