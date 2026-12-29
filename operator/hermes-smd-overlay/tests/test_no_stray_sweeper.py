"""No test leaves a live held-reply sweeper behind (CI 2026-12-10, merge queue for #4508).

The reply plugin starts its sweeper thread at register, and it passes over the review folder every 30
seconds for the rest of the run. Its decisions and folder come from module state and the environment that
every later test shares, so a thread an earlier test left running could claim a later test's approved
review row and send it through its own, stale plugin instance: the review the test released was never
sent where the test looked (``test_lane_a_searched_turn_with_no_files_still_waits_for_review``: 0 sent).
A unit test drives a sweep itself (``_review_once``, ``run_sweep_once``); ``conftest.HELD_TIMER_THREADS``
keeps both timers from starting, by name, whoever loads the plugin.

The establishment plugin's rule-lapse sweeper is the same class (CI 2026-12-11 on #4512, #4546 and
#4552): ``register`` started it, and every 30 seconds it sent
``establish_pending`` to whichever test's fake broker was installed at the time, so a later test's
"nothing reached the broker" check failed on a request it never made.
"""

from __future__ import annotations

import threading

from shared import matter_file_review as rev
from tests.conftest import HELD, HELD_TIMER_THREADS, load_plugin
from tests.test_overlay_fanout import RecordingCtx, _load_umbrella


def _sweepers(name: str = "smd-held-reply-sweeper") -> set[int | None]:
    return {t.ident for t in threading.enumerate() if t.name == name and t.is_alive()}


def test_a_loaded_reply_plugin_starts_no_live_sweeper_thread(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("SMD_HELD_REPLY_DB_PATH", str(tmp_path / "held.db"))
    monkeypatch.setenv(rev.REVIEW_DIR_ENV, str(tmp_path / "review"))
    before = _sweepers()
    mod = load_plugin("hermes-smd-reply")
    monkeypatch.setattr(mod, "_SWEEPER", None, raising=False)
    mod._start_held_release()
    assert _sweepers() - before == set()


def test_registering_every_plugin_as_hermes_does_starts_no_live_timer(
    monkeypatch, tmp_path
) -> None:
    """``test_overlay_fanout`` loads the plugins as Hermes does. Each timer was asked for and held, so a
    renamed thread, which would start unseen, fails here."""
    monkeypatch.setenv("SMD_CUSTOMER_SLUG", "acme")
    monkeypatch.setenv("SMD_D1_AUDIT_BINDING", str(tmp_path / "audit.db"))
    monkeypatch.setenv("SMD_HELD_REPLY_DB_PATH", str(tmp_path / "held.db"))
    monkeypatch.setenv(rev.REVIEW_DIR_ENV, str(tmp_path / "review"))
    HELD.clear()
    _load_umbrella().register(RecordingCtx())
    assert set(HELD) == HELD_TIMER_THREADS
    assert not {t.name for t in threading.enumerate()} & HELD_TIMER_THREADS
