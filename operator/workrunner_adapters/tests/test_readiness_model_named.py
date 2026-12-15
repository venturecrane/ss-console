"""A work run saved before its step's model was named is still the same ask in a replay (2026-12-14).

#4600 (2026-12-13) put each paid step's model into every work run that named none, and a work run is hashed
with its request, so every run saved before then hashed apart from the same run asked today: the readiness sweep
ended every chronology candidate ``saved_answer_stale:sort`` with brief, reads, timeout and ceiling as saved. A
saved run that named no model now answers today's run when naming the model #4600 recorded as the default is the
only difference; anything else stays stale. Every call, file and id here is invented.
"""

from __future__ import annotations

import json
import sqlite3
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

from workrunner.core import hashing
from workrunner.core.work import WORK_RUN
from workrunner_adapters import readiness_sweep
from workrunner_adapters.chron_replay import Unreplayable
from workrunner_adapters.stub_worker import UNNAMED_RAN_ON, Answers, StubWorker

#: A drafting-shaped run, not the chronology's sort the fault was found on.
SAVED = {
    "brief": "Answer each numbered request from the matter's papers.",
    "reads": [{"name": "set.json", "sha256": "1" * 64, "size": 90}, {"name": "p1.png", "sha256": "2" * 64, "size": 7}],
    "timeout_s": 900,
    "max_cost_micros": 2_500_000,
}


def _state(tmp: Path, request: dict[str, Any] | None, *, keeps_requests: bool = True) -> Path:
    db = tmp / "home" / "state" / "state.db"
    db.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db)
    extra = ", request_json TEXT" if keeps_requests else ""
    conn.execute(f"CREATE TABLE calls (id INTEGER PRIMARY KEY, job_id INTEGER, call_key TEXT, request_hash TEXT, "
                 f"reply_json TEXT{extra})")  # fmt: skip
    wire = {"content": {"ok": True, "files": [], "result": {"n": 3}}, "usage": {WORK_RUN: True}}
    row = [1, "answers:set", hashing.request_hash(request or SAVED), json.dumps(wire)]
    if keeps_requests:
        conn.execute("INSERT INTO calls (job_id, call_key, request_hash, reply_json, request_json) VALUES (?,?,?,?,?)",
                     (*row, json.dumps(request or SAVED)))  # fmt: skip
    else:
        conn.execute("INSERT INTO calls (job_id, call_key, request_hash, reply_json) VALUES (?,?,?,?)", row)
    conn.commit()
    conn.close()
    return db


def _today(request: dict[str, Any]) -> str:
    return f"9:1:respond:answers:set:{hashing.request_hash(request)[:16]}"


def test_a_run_saved_before_its_model_was_named_is_served_exact(tmp_path: Path) -> None:
    answers = Answers(None, strict=True)
    answers.dbs = [_state(tmp_path, None)]
    today = {**SAVED, "model": UNNAMED_RAN_ON}
    picked = answers.pick(_today(today), work=True, model=UNNAMED_RAN_ON)
    assert picked is not None and picked[2]["content"]["result"] == {"n": 3}
    assert answers.counts == {"served_exact": 1}
    assert answers.report()["model_named_since_saved_by_step"] == {"respond": 1}
    line = {"ending": "delivered", "served": dict(answers.counts)}
    assert readiness_sweep.outcome(line, tmp_path) == {"outcome": "reached_filing"}


def test_the_stub_worker_matches_on_its_tasks_model(tmp_path: Path) -> None:
    answers = Answers(None, strict=True)
    answers.dbs = [_state(tmp_path, None)]
    task = {"out_dir": str(tmp_path / "out"), "model": UNNAMED_RAN_ON}
    reply = StubWorker(answers).run(_today({**SAVED, "model": UNNAMED_RAN_ON}), task)
    assert reply.ok and reply.result == {"n": 3}


@pytest.mark.parametrize(
    ("today", "model"),
    [
        ({**SAVED, "model": "claude-sonnet-5"}, "claude-sonnet-5"),  # the step moved to another model
        ({**SAVED, "model": UNNAMED_RAN_ON, "timeout_s": 901}, UNNAMED_RAN_ON),  # and asked another way too
        ({**SAVED, "model": UNNAMED_RAN_ON, "brief": "Other words."}, UNNAMED_RAN_ON),
        ({**SAVED, "model": UNNAMED_RAN_ON, "reads": SAVED["reads"][:1]}, UNNAMED_RAN_ON),
    ],
)
def test_any_other_difference_is_still_stale(tmp_path: Path, today: dict[str, Any], model: str) -> None:
    answers = Answers(None, strict=True)
    answers.dbs = [_state(tmp_path, None)]
    with pytest.raises(Unreplayable, match="saved_answer_stale:respond"):
        answers.pick(_today(today), work=True, model=model)
    assert not answers.model_named


def test_a_saved_run_that_named_a_model_is_matched_only_by_its_own_hash(tmp_path: Path) -> None:
    saved = {**SAVED, "model": "claude-sonnet-5"}
    answers = Answers(None, strict=True)
    answers.dbs = [_state(tmp_path, saved)]
    with pytest.raises(Unreplayable, match="saved_answer_stale:respond"):
        answers.pick(_today({**SAVED, "model": UNNAMED_RAN_ON}), work=True, model=UNNAMED_RAN_ON)
    assert answers.pick(_today(saved), work=True, model="claude-sonnet-5") is not None


def test_a_state_that_kept_no_requests_is_read_as_before(tmp_path: Path) -> None:
    answers = Answers(None, strict=True)
    answers.dbs = [_state(tmp_path, None, keeps_requests=False)]
    with pytest.raises(Unreplayable, match="saved_answer_stale:respond"):
        answers.pick(_today({**SAVED, "model": UNNAMED_RAN_ON}), work=True, model=UNNAMED_RAN_ON)
    assert answers.pick(_today(SAVED), work=True) is not None and answers.counts["served_exact"] == 1


def test_a_kind_whose_candidates_stop_on_a_changed_step_says_so_never_a_bare_untested(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A step that asks today what no saved answer covers cannot be tested at $0: the kind names the step that
    changed (the next real request is its test), never ``untested`` and never a pass."""
    from workrunner_adapters import readiness_quick
    from workrunner_adapters.tests.test_readiness_quick_reads import INPUTS, _quick

    stale = {"outcome": "not_replayable", "code": "saved_answer_stale:respond"}
    got, ran = _quick(monkeypatch, tmp_path, [stale, INPUTS, stale])
    assert ran == ["01J0", "01J1", "01J2"] and got["verdict"] == "step_changed_since_saved:respond"
    assert not readiness_sweep.passed({"kinds": {"memo": got}})
    got, _ran = _quick(monkeypatch, tmp_path, [INPUTS, INPUTS, INPUTS])  # no step changed: as before
    assert got["verdict"] == "untested"
    both = Counter({"saved_answer_stale:a": 1, "saved_answer_stale:b": 2})
    assert readiness_quick.changed_since_saved(both) == "step_changed_since_saved:b"
