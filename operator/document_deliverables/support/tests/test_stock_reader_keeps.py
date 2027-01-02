"""The reader's keeps acted on side by side by kind, and the seat's slow reads made once (stock_reader_answer.lanes,
PassSeat, 2026-12-23). The seat here is a fake that records which keeps were inside it together; every name, id
and kind is invented."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from collections import defaultdict
from collections.abc import Callable
from typing import Any, cast

import pytest

pytest.importorskip("tasks.firmbase.own_papers", reason="the task runner is the tasks venv's")

from document_deliverables.library.keeper import library_find as F
from document_deliverables.library.keeper import stock_keeper_state as S
from document_deliverables.library.keeper import stock_reader as R
from document_deliverables.library.keeper import stock_reader_answer as A

ONE, OTHER = "complaint", "answer"  # two kinds every library holds a slot for
GUARD = 10.0  # a deadlock guard only: a wait that runs it out is a failure recorded, never a time measured
GRACE = 0.2  # how long a keep inside the seat leaves room for one that should not start to start; never asserted


def _cands(n: int) -> dict[str, dict[str, Any]]:
    return {f"F{i}": {"id": f"F{i}", "matter_id": f"M{i}", "sha256": f"{i:x}" * 64, "path": "/nowhere"}
            for i in range(1, n + 1)}  # fmt: skip


def _answer(items: list[dict[str, Any]]) -> str:
    return json.dumps({"type": "result", "result": json.dumps({"verdicts": items}), "total_cost_usd": 0.1})


def _keep(pid: str, kind: str, attorney: str = "Pat Example") -> dict[str, Any]:
    return {"id": pid, "verdict": "keep", "kind": kind, "why_code": "finished_paper", "attorney": attorney,
            "signed_as": attorney}  # fmt: skip


class _Inside:
    """A fake seat that records who was inside it together. Each keep may be held inside by ``hold[id]`` (a
    barrier two keeps must meet at, an event to wait on), so what ran side by side is seen by who met whom, not
    by how long anything took. A wait that runs out its guard is recorded in ``failed``."""

    def __init__(self, never: set[str] | None = None) -> None:
        self.never, self._lock = never or set(), threading.Lock()
        self.inside: set[str] = set()
        self.together: set[frozenset[str]] = set()  # every pair that was inside at once
        self.order: list[str] = []  # "in F1", "out F1", ... as they happened
        self.most, self.failed = 0, cast("list[str]", [])
        self.entered: defaultdict[str, threading.Event] = defaultdict(threading.Event)
        self.left: defaultdict[str, threading.Event] = defaultdict(threading.Event)
        self.hold: dict[str, Callable[[], None]] = {}

    def meet(self, barrier: threading.Barrier, who: str) -> None:
        try:
            barrier.wait(GUARD)
        except threading.BrokenBarrierError:
            self.failed.append(f"{who} was never inside the seat beside the keep it should have met")

    def until(self, event: threading.Event, what: str) -> None:
        if not event.wait(GUARD):
            self.failed.append(what)

    def keep(self, _seat: Any, _keeper: Path, cand: dict[str, Any], *_a: Any, **_k: Any) -> str:
        pid = cand["id"]
        with self._lock:
            self.together |= {frozenset({pid, o}) for o in self.inside}
            self.inside.add(pid)
            self.most = max(self.most, len(self.inside))
            self.order.append(f"in {pid}")
        self.entered[pid].set()
        self.hold.get(pid, lambda: None)()
        with self._lock:
            self.inside.discard(pid)
            self.order.append(f"out {pid}")
        self.left[pid].set()
        return "not_kept timeout no answer read" if pid in self.never else f"kept {_a[1]}"


def _apply(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, items: list[dict[str, Any]], seat: _Inside):
    keeper = S.home(tmp_path / "wr")
    monkeypatch.setattr(F, "keep", seat.keep)
    monkeypatch.setattr(A, "opaque", lambda _g: {f"P{i}": f"F{i}" for i in range(1, len(items) + 1)})
    return A.apply(keeper, object(), _cands(len(items)), _answer(items)), keeper


def test_one_kinds_keeps_stay_in_turn_and_another_kinds_runs_beside_them(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two keeps of one kind for one attorney (one slot) and one of another kind: the slot's two run one after the
    other in the answer's order, so the second's room check sees the first; the other kind's waits beside them.

    FALSIFIER: every keep ran in turn (F1 and F2 never meet inside the seat), or the slot's second keep began while
    its first was still inside (F3 met F1, which leaves it room to, waiting on nothing once F2 is out)."""
    seat, two = _Inside(), threading.Barrier(2)
    seat.hold["F2"] = lambda: seat.meet(two, "F2")

    def first() -> None:
        seat.meet(two, "F1")
        seat.until(seat.left["F2"], "the other kind's keep never finished")
        seat.entered["F3"].wait(GRACE)  # room for the slot's second keep to start too soon, had it a lane of its own

    seat.hold["F1"] = first
    items = [_keep("P1", ONE), _keep("P2", OTHER), _keep("P3", ONE)]
    out, keeper = _apply(tmp_path, monkeypatch, items, seat)
    assert seat.failed == []
    assert out == ("", 3, 0, 3)
    assert frozenset({"F1", "F2"}) in seat.together  # the other kind was inside beside the first
    assert frozenset({"F1", "F3"}) not in seat.together  # one slot: never inside together
    assert seat.order.index("out F1") < seat.order.index("in F3")  # and in the answer's order
    assert seat.most == A.KEEP_AT_ONCE
    judged = (R.state(keeper, time.time()) or {})["judged"]
    assert {t.split("|")[0] for t, v in judged.items() if v["said"].startswith("kept")} == {"F1", "F2", "F3"}


def test_an_answer_that_never_comes_holds_up_only_its_own_kind(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Three keeps, one of each of three kinds, the seat never answering one: the other two are acted on and
    recorded while it waits, and it is left unconfirmed (not cached, read again), never counted kept. No more than
    two are ever inside the seat at once.

    VARIATION: not the case the fix was built from (two kinds, every answer coming)."""
    seat, two = _Inside(never={"F2"}), threading.Barrier(2)

    def first() -> None:
        seat.meet(two, "F1")
        seat.entered["F3"].wait(GRACE)  # room for a third to start beside two, had the cap let it

    def silent() -> None:
        seat.meet(two, "F2")
        seat.until(seat.left["F3"], "the third kind's keep waited on the silent one")  # it waits out the others

    seat.hold.update({"F1": first, "F2": silent})
    items = [_keep("P1", ONE), _keep("P2", "cross_complaint"), _keep("P3", OTHER)]
    out, keeper = _apply(tmp_path, monkeypatch, items, seat)
    assert seat.failed == []
    assert out == ("", 3, 0, 3)
    assert seat.most == 2 == A.KEEP_AT_ONCE  # two inside, the cap, never a third beside them
    assert frozenset({"F1", "F3"}) not in seat.together  # the third began only once one of the two was out
    assert frozenset({"F2", "F3"}) in seat.together  # and ran while the silent one still waited
    assert seat.order.index("out F3") < seat.order.index("out F2")
    judged = (R.state(keeper, time.time()) or {})["judged"]
    assert sorted(t.split("|")[0] for t in judged) == ["F1", "F3"]  # the unconfirmed one is read again


def test_new_and_unknown_kinds_keeps_are_never_inside_the_seat_together(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A keep of a new kind and one of an unknown kind share the one lane, so the open-kind cap counts the first
    before the second: they are never inside the seat at once, while a kind there is runs beside them.

    FALSIFIER: the new and unknown kinds given lanes of their own (the second would start while the first waits)."""
    seat, two = _Inside(), threading.Barrier(2)
    seat.hold["F3"] = lambda: seat.meet(two, "F3")

    def first() -> None:
        seat.meet(two, "F1")
        seat.until(seat.left["F3"], "the known kind's keep never finished")
        seat.entered["F2"].wait(GRACE)  # room for the unknown kind's keep to start too soon

    seat.hold["F1"] = first
    new = {**_keep("P1", "Notice Of Something Invented"), "new_kind_description": "an invented notice"}
    items = [new, _keep("P2", "Never A Kind"), _keep("P3", ONE)]
    out, _keeper = _apply(tmp_path, monkeypatch, items, seat)
    assert seat.failed == []
    assert out == ("", 3, 0, 3)
    assert frozenset({"F1", "F3"}) in seat.together
    assert frozenset({"F1", "F2"}) not in seat.together
    assert seat.order.index("out F1") < seat.order.index("in F2")


def test_nots_and_new_kinds_share_one_work_kind_and_unknown_kinds_join_it(tmp_path: Path) -> None:
    """The open-kind cap counts every not and every new kind's keep before it: they all keep one lane, in order;
    a keep of a kind there is takes its kind's lane whatever it is called in the answer."""
    keeper = S.home(tmp_path / "wr")
    new = {**_keep("P2", "Notice Of Something Invented"), "new_kind_description": "an invented notice"}
    notone = {"id": "P3", "verdict": "not", "kind": ONE, "why_code": "not_finished"}
    items = [_keep("P1", ONE), new, notone, _keep("P4", ONE.upper()), _keep("P5", "Never A Kind")]
    got = A.work_kinds(keeper, items)
    assert [[i["id"] for i in work_kind] for work_kind in got] == [["P1", "P4"], ["P2", "P3", "P5"]]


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


def _stop_told(seat: Any) -> threading.Event:
    """The stop ``library_find._side_by_side`` points a seat's ``stopping`` at (its Event's ``is_set``), to wait on
    with no clock; a seat whose ``stopping`` is not an Event's fails here, loudly."""
    told = getattr(seat.stopping, "__self__", None)
    assert isinstance(told, threading.Event), "the seat's stopping was not pointed at the pass's stop"
    return told


def _main_waits_on_the_pool() -> bool:
    """True once the main thread is parked waiting on the pool's results (a future's ``result`` or the module's
    ``wait``, under a threading wait), the moment a stop handed to another thread is the one it would not wake for. Looked at until
    it holds, :data:`GUARD` at most: a deadlock guard, never a time measured."""
    import concurrent.futures._base as base
    import sys

    main = threading.main_thread().ident
    for _ in range(int(GUARD / 0.001)):
        frame = sys._current_frames().get(main)  # the documented way to see another thread's frame
        if frame is not None and frame.f_code.co_filename == threading.__file__:
            while frame is not None and frame.f_code.co_filename != base.__file__:
                frame = frame.f_back
            if frame is not None and frame.f_code.co_name in {"result", "wait"}:  # not starting a thread in map
                return True
        time.sleep(0.001)
    return False


def _send_stop(to: str, failed: list[str]) -> None:
    """SIGTERM as ops-idle-stop or a release sends it: to the process, which the kernel may hand to any thread, or
    to this pool thread itself once the main thread waits on the pool, the case the kernel's choice can make and
    an unbroken wait does not wake for."""
    import os
    import signal

    if to == "process":
        os.kill(os.getpid(), signal.SIGTERM)
        return
    if not _main_waits_on_the_pool():
        failed.append("the main thread never came to wait on the pool")
    signal.pthread_kill(threading.get_ident(), signal.SIGTERM)


@pytest.mark.parametrize("to", ["process", "a pool thread"])
def test_a_stop_during_a_work_kinds_first_keep_starts_none_of_the_rest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, to: str
) -> None:
    """A stop (SIGTERM, raised as an exit by the reader's own handler) arriving while a lane's first keep waits on
    the seat: that keep ends with its own checks, the lane's other keeps are never made or submitted, nothing of
    theirs is cached, and the stop is raised. Sent to a pool thread, it is still seen while the keep waits.

    FALSIFIER: a lane acted on every item it held once it had begun, a stop seen only when a lane started; or the
    waiting thread waited once for every lane, so a stop the kernel handed a pool thread waited for the lanes."""
    import signal

    keeper, made, other_in, failed = S.home(tmp_path / "wr"), [], threading.Event(), []

    class Told:  # the seat a stop is told to: library_find._side_by_side points its ``stopping`` at the stop
        @staticmethod
        def stopping() -> bool:
            return False

    stock = type("Stock", (), {"seat": Told()})()

    def keep(_seat: Any, _keeper: Path, cand: dict[str, Any], *a: Any, **_k: Any) -> str:
        made.append(cand["id"])
        if cand["id"] == "F4":
            other_in.set()
        if cand["id"] == "F1":
            if not other_in.wait(GUARD):  # both lanes under way before the stop
                failed.append("the other kind's lane never began")
            stop = _stop_told(stock.seat)
            _send_stop(to, failed)
            if not stop.wait(GUARD):  # F1 ends only once the stop is seen, as a real keep's checks would
                failed.append(f"the stop sent to {to} was never seen while the keep waited")
        return f"kept {a[1]}"

    monkeypatch.setattr(F, "keep", keep)
    monkeypatch.setattr(A, "opaque", lambda _g: {f"P{i}": f"F{i}" for i in range(1, 5)})
    before = signal.signal(signal.SIGTERM, R._stopped)  # the handler ``stock_keeper reader`` installs
    try:
        items = [_keep("P1", ONE), _keep("P2", ONE), _keep("P3", ONE), _keep("P4", OTHER)]
        with pytest.raises(SystemExit):
            A.apply(keeper, stock, _cands(4), _answer(items))  # it returns only once every lane has ended
    finally:
        signal.signal(signal.SIGTERM, before)
    assert failed == []
    assert "F1" in made and "F2" not in made and "F3" not in made
    judged = (R.state(keeper, time.time()) or {}).get("judged") or {}
    assert not {t.split("|")[0] for t in judged} & {"F2", "F3"}


def test_a_stop_a_pool_thread_takes_during_a_pull_is_seen_while_the_pull_runs(tmp_path: Path) -> None:
    """The pass's pull side by side (library_find.pull, two matters at once): SIGTERM handed to the thread running
    one matter's call is seen by the seat while that call still runs, the matters not begun are never pulled, and
    the stop is raised.

    VARIATION: not the case the fix was built from (the keeps' lanes, the stop sent to the process).
    FALSIFIER: the waiting thread waited once for every call, so the stop was run only once the call had ended."""
    import signal

    failed, second_in = cast("list[str]", []), threading.Event()

    class Seat:
        def __init__(self) -> None:
            self.matters: list[str] = []

        @staticmethod
        def stopping() -> bool:
            return False

        def __call__(self, _op: str, args: dict[str, Any]) -> dict[str, Any]:
            self.matters.append(args["matter_id"])
            stop = _stop_told(self)
            if args["matter_id"] == "MX1":
                second_in.set()
            if args["matter_id"] == "MX0":
                if not second_in.wait(GUARD):  # both calls in flight before the stop
                    failed.append("the second matter's pull never began")
                _send_stop("a pool thread", failed)
            if not stop.wait(GUARD):  # both calls in flight are held until the stop is seen, so none begins after
                failed.append(f"the stop was never seen while {args['matter_id']}'s pull ran")
            return {"ok": True, "sha256": {}}

    seat = Seat()
    picks = [{"id": f"P{m}", "matter_id": f"MX{m}"} for m in range(6)]
    before = signal.signal(signal.SIGTERM, R._stopped)
    try:
        with pytest.raises(SystemExit):
            F.pull(seat, picks, tmp_path / "pulled", set(), set(), at_once=2)
    finally:
        signal.signal(signal.SIGTERM, before)
    assert failed == []
    assert sorted(seat.matters) == ["MX0", "MX1"]  # the two in flight at the stop, none begun after it
    assert seat.stopping() is False  # the seat's own check is put back
