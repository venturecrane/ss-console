"""Each lane daemon's tick asks the broker to end hand-over rows past their deadline
(``tasks/handover_tick.py``; workspace_broker/handover.py ``sweep``): the seat keeps the clock,
whether or not the firm's workspace or smd-ops is alive."""

from __future__ import annotations

from types import SimpleNamespace

from tasks import handover_tick
from tasks.broker_client import BrokerError

from test_upload_daemon import _daemon


class _Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def _d(ask):
    return SimpleNamespace(clock=_Clock(), broker=SimpleNamespace(handover_sweep=ask))


def test_the_sweep_is_asked_at_most_once_a_minute() -> None:
    calls: list[int] = []
    d = _d(lambda: calls.append(1) or {"ok": True, "ended": []})
    assert handover_tick.sweep(d) is True
    d.clock.now += handover_tick.SWEEP_SECONDS - 1
    assert handover_tick.sweep(d) is False
    d.clock.now += 2
    assert handover_tick.sweep(d) is True
    assert calls == [1, 1]


def test_a_work_kind_wrapper_s_client_is_asked() -> None:
    calls: list[int] = []
    wrapped = SimpleNamespace(client=SimpleNamespace(handover_sweep=lambda: calls.append(1)))
    assert handover_tick.sweep(SimpleNamespace(clock=_Clock(), broker=wrapped)) is True
    assert calls == [1]


def test_a_refused_or_unreachable_broker_never_stops_the_tick() -> None:
    def refuse():
        raise BrokerError("broker socket: gone")

    assert handover_tick.sweep(_d(refuse)) is True
    assert handover_tick.sweep(SimpleNamespace(clock=_Clock(), broker=SimpleNamespace())) is False


def test_a_work_kind_daemons_loop_asks_for_the_sweep_after_each_tick(tmp_path) -> None:
    """FALSIFIER: take the call out of ``Daemon.run_forever`` (``sweeps.after_tick``) and no row on the seat
    ever reaches its deadline. A tick alone sends nothing new: its broker traffic is what it was."""
    d, broker = _daemon(tmp_path)
    calls: list[int] = []
    broker.handover_sweep = lambda: calls.append(1) or {"ok": True, "ended": []}
    d.tick()
    assert calls == []
    turns = iter([False, True])
    d.run_forever(lambda: next(turns, True), 0)
    assert calls == [1]
