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
from workrunner_adapters.stub_worker import SUCCESSORS, UNNAMED_RAN_ON, Answers, StubWorker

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


# ---- a step moved to its model's successor (2026-12-22: Opus and Sonnet 5.5 steps moved to 5.6) ----------------
# The pair below is read from replay_models.toml, so these tests hold whatever pair is listed there; the unrelated
# pair is invented and never listed.
OLD, NEW = next(iter(SUCCESSORS.items()))
UNRELATED = ("claude-invented-1", "claude-invented-2")


def _direct_state(tmp: Path, request: dict[str, Any]) -> Path:
    db = tmp / "home" / "state" / "state.db"
    db.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE calls (id INTEGER PRIMARY KEY, job_id INTEGER, call_key TEXT, request_hash TEXT, "
                 "reply_json TEXT, request_json TEXT)")  # fmt: skip
    wire = {"content": [{"type": "text", "text": "seven"}], "usage": {"input_tokens": 3}}
    conn.execute("INSERT INTO calls (job_id, call_key, request_hash, reply_json, request_json) VALUES (?,?,?,?,?)",
                 (1, "answers:set", hashing.request_hash(request), json.dumps(wire), json.dumps(request)))  # fmt: skip
    conn.commit()
    conn.close()
    return db


def test_a_run_saved_on_a_model_serves_todays_ask_on_its_successor(tmp_path: Path) -> None:
    answers = Answers(None, strict=True)
    answers.dbs = [_state(tmp_path, {**SAVED, "model": OLD})]
    picked = answers.pick(_today({**SAVED, "model": NEW}), work=True, model=NEW)
    assert picked is not None and picked[2]["content"]["result"] == {"n": 3}
    assert answers.counts == {"served_exact": 1}
    assert answers.report()["served_across_model_successor_by_step"] == {"respond": 1}
    assert "model_named_since_saved_by_step" not in answers.report()


def test_an_unnamed_run_serves_todays_ask_on_the_successor_of_the_model_it_ran_on(tmp_path: Path) -> None:
    to = SUCCESSORS[UNNAMED_RAN_ON]
    answers = Answers(None, strict=True)
    answers.dbs = [_state(tmp_path, None)]
    assert answers.pick(_today({**SAVED, "model": to}), work=True, model=to) is not None
    assert answers.report()["served_across_model_successor_by_step"] == {"respond": 1}


@pytest.mark.parametrize(
    "today",
    [
        {**SAVED, "model": NEW, "timeout_s": 901},
        {**SAVED, "model": NEW, "brief": "Other words."},
        {**SAVED, "model": NEW, "reads": SAVED["reads"][:1]},
    ],
)
def test_a_successor_with_any_other_difference_is_still_stale(tmp_path: Path, today: dict[str, Any]) -> None:
    answers = Answers(None, strict=True)
    answers.dbs = [_state(tmp_path, {**SAVED, "model": OLD})]
    with pytest.raises(Unreplayable, match="saved_answer_stale:respond"):
        answers.pick(_today(today), work=True, model=NEW)
    assert not answers.successor


def test_an_unlisted_model_pair_is_still_stale(tmp_path: Path) -> None:
    assert UNRELATED[0] not in SUCCESSORS
    answers = Answers(None, strict=True)
    answers.dbs = [_state(tmp_path, {**SAVED, "model": UNRELATED[0]})]
    with pytest.raises(Unreplayable, match="saved_answer_stale:respond"):
        answers.pick(_today({**SAVED, "model": UNRELATED[1]}), work=True, model=UNRELATED[1])
    assert not answers.successor


def test_a_direct_call_saved_on_a_model_is_served_exact_on_its_successor(tmp_path: Path) -> None:
    saved = {"model": OLD, "max_tokens": 50, "messages": [{"role": "user", "content": "how many?"}]}
    answers = Answers(None, strict=True)
    answers.dbs = [_direct_state(tmp_path, saved)]
    assert answers.pick(_today({**saved, "model": NEW}), work=False) is not None
    assert answers.counts == {"served_exact": 1}
    assert answers.report()["served_across_model_successor_by_step"] == {"respond": 1}
    other = Answers(None, strict=True)
    other.dbs = [_direct_state(tmp_path / "b", {**saved, "model": UNRELATED[0]})]
    other.pick(_today({**saved, "model": UNRELATED[1]}), work=False)
    assert other.counts == {"served_changed": 1} and not other.successor
