"""Fallback answers in a readiness replay (stub_worker ``fallback``, readiness_fallback.py), on invented kinds.

A step with no saved answer is exercised on the stub's generic reply and counted; a firm question is answered
with its first declared choice and the job goes on; a replay that used either is never a plain
``reached_filing``; a fallback exists only on the stub (refused with any other worker, and refused by the stand-in
outside a stub sitting); and a replay with fallbacks still sends the seat nothing but reads.
"""

from __future__ import annotations

import re
import sqlite3
import time
from pathlib import Path
from typing import Any

import pytest

from workrunner.core import intake, store
from workrunner.core.registry import Registry
from workrunner.core.runner import Runner
from workrunner.core.runtime import Runtime
from workrunner.standins.clock import SystemClock
from workrunner.standins.kit import standin_ports
from workrunner_adapters import dry_sitting, readiness_fallback, readiness_replay, readiness_sweep
from workrunner_adapters.readiness_finder import Saved
from workrunner_adapters.stub_worker import Answers, FallbackRefused, StubModel, StubWorker, stub_paths
from workrunner_adapters.tests.test_readiness_sweep import CHRON, KEPT, WorkspaceSeat, stand_in  # noqa: F401 - the fixture this file's tests ask for by name

KIND_TOML = """kind = "fb_invented"
version = 1
plugin = "plugin.py"
max_attempts = 1
retry_backoff_s = 0

[cost]
cap_micros = 1000000

[questions.which]
text = "which set?"
answer = "choice"
choices = ["first set", "second set"]

[[step]]
id = "pick"
mode = "code"
asks = ["which"]
timeout_s = 30

# New since the request: the old run never made this call, so it has no saved answer.
[[step]]
id = "draft"
mode = "agent"
paid = true
model = "standin-model"
after = ["pick"]
check = true
timeout_s = 30
"""
PLUGIN = """from workrunner.api import Ask, CheckVerdict, Done


def run_step(step_id, ctx):
    if step_id == "pick":
        got = ctx.answer("which")
        return Ask("which") if got is None else Done({"picked": got})
    reply = ctx.model("draft", {"brief": "draft it", "messages": []})
    return Done({"shape": sorted(reply.content), "picked": ctx.result_of("pick")["picked"]})


def check_step(step_id, ctx, result):
    return CheckVerdict(ok=isinstance(result, dict))
"""


def _pack(tmp: Path) -> Path:
    kind = tmp / "packs" / "fb_invented"
    kind.mkdir(parents=True)
    (kind / "kind.toml").write_text(KIND_TOML)
    (kind / "plugin.py").write_text(PLUGIN)
    return tmp / "packs"


def _run(tmp: Path, fallback: bool) -> tuple[str, list[dict[str, Any]], Answers, Path]:
    """The invented kind through the runner on the stub, a runner-only replay's way (readiness_replay)."""
    registry = Registry([_pack(tmp)])
    state = tmp / "state"
    state.mkdir()
    answers = Answers(None, strict=True, fallback=fallback)
    with stub_paths(answers):
        ports = standin_ports(state / "standins.db", clock=SystemClock())
        ports.worker, ports.model = StubWorker(answers), StubModel(answers)  # type: ignore[assignment]
        st = store.Store(state / "state.db")
        job = intake.submit(st, registry, kind="fb_invented", inputs={}, routine_id="readiness", reply_to=None,
                            now=SystemClock().now(), cost_cap_micros=1_000_000)  # fmt: skip
        runner = Runner(Runtime(st, registry, ports, state), slots=1)
        runner.start()
        try:
            questions = readiness_replay.drive_answering(runner, st, job, time.monotonic() + 60, registry, fallback)
        finally:
            runner.close()
        ending = str(store.job(st.conn, job)["state"])
    return ending, questions, answers, state / "state.db"


def test_a_new_step_with_no_saved_answer_is_exercised_and_counted(tmp_path: Path) -> None:
    ending, questions, answers, db = _run(tmp_path, fallback=True)
    assert ending == "finished"  # the question answered, the new step run on the generic reply, its check judging
    assert [{k: v for k, v in q.items() if k != "at"} for q in questions] == [
        {"step": "question:which", "shape": "choice", "picked": "first_choice", "asked_by": "pick"}
    ]
    assert all(isinstance(q["at"], float) for q in questions)  # when it was answered: a later failure is judged by it
    assert sum(answers.fallbacks.values()) == 1 and answers.counts["fallback"] == 1 and not answers.missing
    conn = sqlite3.connect(db)
    try:
        values = [row[0] for row in conn.execute("SELECT payload_json FROM signals WHERE type = 'answer'")]
    finally:
        conn.close()
    assert len(values) == 1 and '"first set"' in values[0]  # the first declared choice, nothing else
    counted = readiness_fallback.counted(dict(answers.fallbacks), questions)
    assert counted["n"] == 2 and counted["steps"]["question:which"] == 1


def test_without_fallbacks_the_same_job_stops_on_its_question(tmp_path: Path) -> None:
    ending, questions, _answers, _db = _run(tmp_path, fallback=False)
    assert ending == "waiting_client" and questions == []


def test_a_replay_that_used_a_fallback_has_its_own_verdict_never_reached_filing(tmp_path: Path) -> None:
    line = {"ending": "delivered", "fallback_steps": {"n": 2, "steps": {"draft": 1, "question:which": 1}}}
    assert readiness_sweep.outcome(line, tmp_path) == {"outcome": readiness_sweep.WITH_FALLBACKS}
    assert readiness_sweep.outcome({"ending": "delivered"}, tmp_path) == {"outcome": "reached_filing"}
    load = {"state": "loaded"}
    by_source = {"workspace_home": {"replayed": 2, "reached_filing": 1, readiness_sweep.WITH_FALLBACKS: 1}}
    assert readiness_sweep.verdict(load, by_source, True) == readiness_sweep.WITH_FALLBACKS
    report = {"kinds": {"memo": {"verdict": readiness_sweep.WITH_FALLBACKS}}}
    assert not readiness_sweep.passed(report)


def test_a_fallback_is_refused_off_the_stub(tmp_path: Path) -> None:
    argv = ["J1", "--dry", "--seat-app", "hermes-x", "--repo", ".", "--out", str(tmp_path / "o"),
            "--worker", "walled", "--fallback-answers"]  # fmt: skip
    with pytest.raises(SystemExit, match="fallback-answers refused"):
        dry_sitting.main(argv)
    with pytest.raises(SystemExit, match="fallback-answers refused"):
        dry_sitting.run(dry_sitting.build_parser().parse_args(argv), WorkspaceSeat(), lambda: None)
    # The stand-in itself: outside a stub sitting (every paid path shut) no fallback is ever made.
    with pytest.raises(FallbackRefused):
        Answers(None, strict=True, fallback=True).pick("1:1:draft:never:ffff", work=False)
    with pytest.raises(FallbackRefused):
        readiness_fallback.answer_open(tmp_path, "J1", Registry([]))


def test_a_fallback_answer_holds_no_client_shaped_value() -> None:
    from workrunner.core.declaration import AnswerSpec

    for shape in ("text", "attachment_or_text"):
        value, how = readiness_fallback.value_of(AnswerSpec(shape)) or ("", "")
        assert how == "placeholder" and not re.search(r"\d|@", value)
    assert readiness_fallback.value_of(AnswerSpec("choice", ("alpha", "beta"))) == ("alpha", "first_choice")
    assert readiness_fallback.value_of(AnswerSpec("choice")) is None
    assert readiness_fallback.value_of(None) is None  # a question that declares no answer goes on to SMD


class ReadOnlySeat(WorkspaceSeat):
    """The fake seat, recording every op it receives."""

    def __init__(self) -> None:
        super().__init__()
        self.received: list[str] = []

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        self.received.append(op)
        return super().__call__(op, args)


@pytest.mark.usefixtures("stand_in")
def test_a_replay_with_fallbacks_still_sends_the_seat_nothing_but_reads(tmp_path: Path) -> None:
    seat = ReadOnlySeat()
    s = Saved(KEPT, CHRON, "seat_envelope", False, 0.0)
    got = readiness_sweep.replay_one(s, tmp_path / "r", seat, 300.0, tmp_path / "no-lane-data", fallback=True)
    assert got["fallback_steps"]["n"] >= 1, got  # the chronology's steps were answered by fallback, counted
    assert got["outcome"] != "reached_filing"
    assert seat.received and all(op in dry_sitting.READ_OPS for op in seat.received), seat.received
