"""No test leaves a live held-reply sweeper behind (CI 2026-12-10, merge queue for #4508).

The reply plugin starts its sweeper thread at register, and it passes over the review folder every 30
seconds for the rest of the run. Its decisions and folder come from module state and the environment that
every later test shares, so a thread an earlier test left running could claim a later test's approved
review row and send it through its own, stale plugin instance: the review the test released was never
sent where the test looked (``test_lane_a_searched_turn_with_no_files_still_waits_for_review``: 0 sent).
A unit test drives a sweep itself (``_review_once``, ``run_sweep_once``); ``load_plugin`` gives every
loaded reply plugin a sweeper start that starts nothing.
"""

from __future__ import annotations

import threading

from shared import matter_file_review as rev
from tests.conftest import load_plugin


def _sweepers() -> set[int | None]:
    return {
        t.ident
        for t in threading.enumerate()
        if t.name == "smd-held-reply-sweeper" and t.is_alive()
    }


def test_a_loaded_reply_plugin_starts_no_live_sweeper_thread(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("SMD_HELD_REPLY_DB_PATH", str(tmp_path / "held.db"))
    monkeypatch.setenv(rev.REVIEW_DIR_ENV, str(tmp_path / "review"))
    before = _sweepers()
    mod = load_plugin("hermes-smd-reply")
    monkeypatch.setattr(mod, "_SWEEPER", None, raising=False)
    mod._start_held_release()
    assert _sweepers() - before == set()
