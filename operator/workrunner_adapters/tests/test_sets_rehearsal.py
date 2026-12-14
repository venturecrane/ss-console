"""Recorded reads through the real decision, scored against the keys (workrunner_adapters/sets_rehearsal.py).

The reads in packs/law_ca/tests/fixtures/sets_reads/<model>/ were written once by agents on named models following
the briefs (work_order/briefs/sets_v1.txt, reply_v1.txt) on the invented cases' inputs, blind to the keys and to each
other, at $0 on any client key. Read A is Opus's recording, read B the cheaper model's; with only two recordings a
disagreement counts as the firm's question, so these are the worst a job would do. The pins (design of #4611 and
its routing amendment): wrong results 0; needless questions at most 5 of 59 requests (measured); holds after a clear answer 0
of 16; wrong reply routes 0; the firm's questions on replies at most 1. FALSIFIER: break a check in sets_decided or
reply_read (accept an item number as a new set, drop the strike) and the counts move.
"""

from __future__ import annotations

import json
from pathlib import Path


from workrunner_adapters import sets_rehearsal
from workrunner_adapters.sets_rehearsal import ReplayWorker

A, B = "opus", "sonnet"


def test_recorded_reads_on_the_reviewers_phrasings() -> None:
    got = sets_rehearsal.score_sets(sets_rehearsal.READS, A, B)
    assert got["missing"] == 0 and got["requests"] == 59 and got["answers"] == 16, got
    assert got["wrong"] == 0, got
    # An extra question costs one firm reply; wrong stays 0. Measured 5 of 59 on the 2026-12-13 recordings.
    assert got["needless_questions"] <= 5, got
    assert got["holds_after_answer"] == 0, got


def test_recorded_reply_reads() -> None:
    got = sets_rehearsal.score_replies(sets_rehearsal.READS, A, B)
    assert got["missing"] == 0 and got["replies"] == 34, got
    assert got["wrong_routes"] == 0, got
    assert got["questions"] <= 1, got


def test_the_replay_worker_serves_each_call_keys_recording(tmp_path: Path) -> None:
    rec = tmp_path / "rec"
    (rec / "reply_b").mkdir(parents=True)
    (rec / "reply_b" / "reply_read.json").write_text(json.dumps({"cells": []}))
    out = tmp_path / "out"
    out.mkdir()
    worker = ReplayWorker(rec)
    assert worker.metered is False
    got = worker.run("7:1:reply:reply:b:0123456789abcdef", {"out_dir": str(out)})  # type: ignore[typeddict-item]
    assert got.ok and [f["name"] for f in got.files] == ["reply_read.json"]
    assert json.loads((out / "reply_read.json").read_text()) == {"cells": []}
    none = worker.run("7:1:reply:reply:a:0123456789abcdef", {"out_dir": str(out)})  # type: ignore[typeddict-item]
    assert none.ok and none.files == []
