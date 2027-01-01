"""One of each background loop to a process, however often the plugins load (2026-12-31).

A gateway start registers every plugin twice, the second time as fresh modules (the activation hook's forced reload).
Each load started its own loops, so two learning loops took one email and the second filed "could not be read" while
the first was still reading it.

FALSIFIER: on the parent commit the second load starts every one of these loops again, the held-reply sweeper
included, whose guard was a name in the module the reload replaces.
"""

from __future__ import annotations

import sys
import threading
from types import SimpleNamespace

import pytest

from shared import matter_file_review as rev
from shared import plugin_loops
from tests.conftest import HELD_TIMER_THREADS, load_plugin
from tests.test_held_replies import _enqueue
from tests.test_overlay_fanout import RecordingCtx, _load_umbrella
from tests.test_review_exit_once import _held

COUNTS = SimpleNamespace(touched=0)


class Running:
    """A thread that says it runs and never does: its loop is the test's to drive."""

    started: list[str] = []

    def __init__(self, *, target, name, daemon):
        self.name = name

    def start(self) -> None:
        self.started.append(self.name)

    def is_alive(self) -> bool:
        return self.name in self.started


@pytest.fixture
def loops(monkeypatch):
    """No loop is running yet, and none that starts does anything."""
    monkeypatch.setattr(Running, "started", [])
    monkeypatch.setattr(plugin_loops, "Thread", Running)
    monkeypatch.setattr(plugin_loops, "_THREADS", {})
    monkeypatch.setattr(plugin_loops, "_SWEEPS", {})
    return Running.started


def _as_hermes_reloads() -> None:
    """Nothing of the plugins' own is left from the load before; ``shared`` is."""
    for name in [n for n in sys.modules if n.startswith("hermes_plugins.")]:
        del sys.modules[name]
    _load_umbrella().register(RecordingCtx())


def test_a_forced_reload_starts_no_loop_again_and_hands_each_to_the_new_plugin(
    loops, monkeypatch, tmp_path
) -> None:
    """Every loop any plugin starts at register, found by watching them start and not from a list."""
    monkeypatch.setenv("SMD_CUSTOMER_SLUG", "acme")
    monkeypatch.setenv("SMD_D1_AUDIT_BINDING", str(tmp_path / "audit.db"))
    monkeypatch.setenv("SMD_HELD_REPLY_DB_PATH", str(tmp_path / "held.db"))
    monkeypatch.setenv(rev.REVIEW_DIR_ENV, str(tmp_path / "review"))
    elsewhere: list[str] = []
    real = threading.Thread.start
    monkeypatch.setattr(threading.Thread, "start", lambda t: (elsewhere.append(t.name), real(t))[1])
    _as_hermes_reloads()
    first = dict(plugin_loops._SWEEPS)
    assert set(loops) == HELD_TIMER_THREADS and len(loops) == len(HELD_TIMER_THREADS)
    _as_hermes_reloads()
    _as_hermes_reloads()
    assert set(loops) == HELD_TIMER_THREADS and len(loops) == len(HELD_TIMER_THREADS)
    now = plugin_loops._SWEEPS
    assert set(now) == set(first) and all(now[name] is not first[name] for name in first)
    assert not set(elsewhere) & HELD_TIMER_THREADS


def test_a_reload_in_the_middle_of_a_pass_lets_it_finish_and_the_next_is_the_new_plugins() -> None:
    """On a real thread. The new plugin's pass never overlaps the old one's."""
    name, did = "test-loop-reload", []
    inside, go, over = threading.Event(), threading.Event(), threading.Event()

    def old():
        inside.set()
        assert go.wait(10)
        did.append("old")
        return COUNTS

    def new():
        did.append("new")
        over.set()
        threading.Event().wait()  # the rest of the run: this thread does nothing more

    thread = plugin_loops.start(name, old, 0.001, label="test")
    assert inside.wait(10)
    assert plugin_loops.start(name, new, 0.001, label="test") is thread
    assert did == [] and plugin_loops.running(name)
    go.set()
    assert over.wait(10)
    assert did == ["old", "new"]
    assert [t.name for t in threading.enumerate()].count(name) == 1


def test_a_failed_pass_does_not_end_the_loop() -> None:
    again, passes = threading.Event(), []

    def sweep():
        passes.append(1)
        if len(passes) == 1:
            raise RuntimeError("the broker is down")
        again.set()
        threading.Event().wait()

    plugin_loops.start("test-loop-fails", sweep, 0.001, label="test")
    assert again.wait(10)


def test_a_reload_leaves_what_the_running_sweeper_is_sending(loops, monkeypatch, tmp_path) -> None:
    """A row in the middle of its exit is a death only before any sweeper runs. FALSIFIER: the reload's own look at
    the start failed both of these and paged, while the first load's sweeper was sending them."""
    monkeypatch.setenv("SMD_HELD_REPLY_DB_PATH", str(tmp_path / "held.db"))
    monkeypatch.setenv(rev.REVIEW_DIR_ENV, str(tmp_path / "review"))
    first = load_plugin("hermes-smd-reply")
    first._start_held_release()
    reply = _enqueue(first._HELD_STORE)
    assert first._HELD_STORE.claim(reply) and rev.claim_exit(_held(message_id="m-sending"))
    before = first._HELD_STORE.get(reply)["status"]
    second, pages = load_plugin("hermes-smd-reply"), []
    monkeypatch.setattr(second, "_notify_hold", lambda **kw: pages.append(kw))
    second._start_held_release()
    assert second._HELD_STORE.get(reply)["status"] == before and pages == []
    assert rev.rows()[0]["status"] == rev.STATUS_REVIEW
    assert loops == ["smd-held-reply-sweeper"]
    assert plugin_loops._SWEEPS["smd-held-reply-sweeper"] is second._sweep_once
