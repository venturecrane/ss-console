"""A step whose work runs keep meeting the usage limit goes to help, once, instead of waiting forever.

Each case drives a made-up kind in-process on the manual clock: a deferral waits DEFER_USAGE_LIMIT_S,
so the clock is moved past each wait. The worker stand-in answers from a list per call key.
"""

from __future__ import annotations

import time
from pathlib import Path

from document_deliverables.runs.core import intake, store, work
from document_deliverables.runs.core.registry import Registry
from document_deliverables.runs.core.runner import Runner
from document_deliverables.runs.core.runtime import Runtime
from document_deliverables.runs.ports.worker import WorkerReply, WorkTask
from document_deliverables.runs.standins.clock import ManualClock
from document_deliverables.runs.standins.kit import standin_ports
from document_deliverables.runs.standins.worker import StandinWorker

KIND = """\
kind = "limited"
version = 1
plugin = "plugin.py"
max_attempts = 2
retry_backoff_s = 0
[cost]
cap_micros = 1000000
[[step]]
id = "work"
mode = "agent"
paid = true
model = "standin-model"
check = true
timeout_s = 60
"""

# KEYS work runs in order, each with no ceiling (the document task's shape).
PLUGIN = """\
from document_deliverables.runs.api import CheckVerdict, Done, Retry

def run_step(step_id, ctx):
    for key in KEYS:
        if not ctx.work(key, f"do {key}", reads=[], timeout_s=30)["ok"]:
            return Retry()
    return Done({"done": list(KEYS)})

def check_step(step_id, ctx, result):
    return CheckVerdict(ok=True)
"""

LIMIT = WorkerReply(ok=False, usage_micros=0, error_code="usage_limit")
OK = WorkerReply(ok=True, usage_micros=10)


class Harness:
    def __init__(self, tmp: Path, keys: tuple[str, ...], answers: dict[str, list[WorkerReply]]) -> None:
        (tmp / "kinds" / "limited").mkdir(parents=True)
        (tmp / "kinds" / "limited" / "kind.toml").write_text(KIND)
        (tmp / "kinds" / "limited" / "plugin.py").write_text(f"KEYS = {keys!r}\n" + PLUGIN)
        self.answers = answers
        self.runs: list[str] = []
        ports = standin_ports(tmp / "standins.db")
        ports.worker = StandinWorker(self._task)
        assert isinstance(ports.clock, ManualClock)
        self.clock = ports.clock
        self.st = store.Store(tmp / "state.db")
        registry = Registry([tmp / "kinds"])
        self.task_id = intake.submit(
            self.st, registry, kind="limited", inputs={}, routine_id="r", reply_to=None, now=self.clock.now()
        )
        self.runner = Runner(Runtime(self.st, registry, ports, tmp), slots=1)
        self.runner.start()

    def _task(self, task: WorkTask) -> WorkerReply:
        key = task["brief"].split()[-1]
        self.runs.append(key)
        queue = self.answers.get(key) or []
        return queue.pop(0) if queue else OK

    def drive(self) -> str:
        end = time.monotonic() + 30
        while time.monotonic() < end:
            self.runner.tick()
            if self.runner.sessions:
                self.runner.wait_io(0.05)
            elif self.runner.idle():
                break
        return str(store.task(self.st.conn, self.task_id)["state"])

    def wait_out(self, seconds: float = work.DEFER_USAGE_LIMIT_S) -> str:
        self.clock.advance(seconds)
        return self.drive()

    def help_codes(self) -> list[str]:
        rows = self.st.conn.execute("SELECT stop_code FROM help_requests WHERE job_id = ?", (self.task_id,))
        return [r[0] for r in rows]

    def deferrals(self) -> int:
        return int(
            self.st.conn.execute(
                "SELECT COUNT(*) FROM events WHERE job_id = ? AND type = 'step_deferred'", (self.task_id,)
            ).fetchone()[0]
        )

    def close(self) -> None:
        self.runner.close()


def test_a_document_step_that_meets_the_limit_twice_then_succeeds_finishes_with_no_help(tmp_path: Path) -> None:
    h = Harness(tmp_path, ("draft",), {"draft": [LIMIT, LIMIT]})
    try:
        assert h.drive() == "queued"
        assert h.wait_out() == "queued"
        assert h.wait_out() == "finished"
    finally:
        h.close()
    assert h.runs == ["draft", "draft", "draft"] and h.deferrals() == 2 and h.help_codes() == []


def test_the_fourth_usage_limit_in_a_row_goes_to_help_once(tmp_path: Path) -> None:
    h = Harness(tmp_path, ("draft",), {"draft": [LIMIT] * 10})
    try:
        assert h.drive() == "queued"
        for _ in range(work.MAX_USAGE_LIMIT_DEFERRALS - 2):
            assert h.wait_out() == "queued"
        assert h.wait_out() == "waiting_help"
        assert h.wait_out() == "waiting_help"  # nothing more is tried, nothing more is asked
    finally:
        h.close()
    assert h.runs == ["draft"] * work.MAX_USAGE_LIMIT_DEFERRALS
    assert h.deferrals() == work.MAX_USAGE_LIMIT_DEFERRALS - 1 and h.help_codes() == ["usage_limit"]


def test_a_usage_limit_three_hours_after_the_first_of_its_row_goes_to_help(tmp_path: Path) -> None:
    h = Harness(tmp_path, ("draft",), {"draft": [LIMIT] * 10})
    try:
        assert h.drive() == "queued"
        # No sitting for a long while (the seat was down): the second limit comes past the window.
        assert h.wait_out(work.USAGE_LIMIT_HELP_AFTER_S) == "waiting_help"
    finally:
        h.close()
    assert h.runs == ["draft", "draft"] and h.help_codes() == ["usage_limit"]


def test_a_successful_run_of_the_step_starts_the_count_again(tmp_path: Path) -> None:
    # Six limits in all, three before the first run succeeds and three after: never four in a row.
    h = Harness(tmp_path, ("first", "second"), {"first": [LIMIT] * 3, "second": [LIMIT] * 3})
    try:
        state = h.drive()
        for _ in range(6):
            assert state == "queued", h.help_codes()
            state = h.wait_out()
        assert state == "finished"
    finally:
        h.close()
    assert h.deferrals() == 6 and h.help_codes() == []
