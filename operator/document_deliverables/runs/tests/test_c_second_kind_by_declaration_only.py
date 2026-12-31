"""Gate 6: a new kind of work is added by one declaration and one plug-in, with no edit to the runner.

The kind lives only in tmp_path, beside the reference kinds; a job of it runs
to ``finished`` through the real runner (child processes, outbox, read-back).
Every file under operator/document_deliverables/runs/ hashes the same before and after, so
nothing in the runner was written to make it run.
"""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

from document_deliverables.runs.core import intake, store
from document_deliverables.runs.core.registry import Registry
from document_deliverables.runs.core.runner import Runner
from document_deliverables.runs.core.runtime import Runtime
from document_deliverables.runs.core.store import Store
from document_deliverables.runs.standins.kit import standin_ports

PKG = Path(__file__).resolve().parents[1]
REFERENCE_KINDS = PKG / "reference" / "kinds"
CACHES = {"__pycache__", ".pytest_cache", ".ruff_cache"}
DEADLINE_S = 60.0

KIND_TOML = """\
kind = "tally"
version = 1
plugin = "plugin.py"
max_attempts = 2
retry_backoff_s = 0

[inputs.words]
type = "str"

[cost]
cap_micros = 0

[effects.post_tally]
text = "post the count to an outside board"

[[step]]
id = "count"
mode = "code"
reads = ["words"]

[[step]]
id = "post"
mode = "code"
after = ["count"]
effects = ["post_tally"]
"""

PLUGIN = """\
from document_deliverables.runs.api import CheckVerdict, Done


def run_step(step_id, ctx):
    if step_id == "count":
        return Done({"count": len(ctx.inputs()["words"].split())})
    ctx.effect("post_tally", "board", {"count": ctx.result_of("count")["count"]})
    return Done({"posted": True})


def check_step(step_id, ctx, result):
    return CheckVerdict(ok=True)
"""


def tree_digest(root: Path) -> dict[str, str]:
    return {
        str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(root.rglob("*"))
        if p.is_file() and not CACHES.intersection(p.relative_to(root).parts) and p.suffix != ".pyc"
    }


def _run_to_end(rt: Runtime, task_id: int) -> str:
    runner = Runner(rt)
    runner.start()
    deadline = time.monotonic() + DEADLINE_S
    try:
        while time.monotonic() < deadline:
            runner.tick()
            state = str(store.task(rt.store.conn, task_id)["state"])
            if state in ("finished", "could_not", "stopped", "waiting_help") and runner.idle():
                return state
            runner.wait_io(0.02)
    finally:
        runner.close()
    raise AssertionError(f"job {task_id} did not end in {DEADLINE_S}s")


def test_a_new_kind_runs_with_no_edit_to_the_runner(tmp_path: Path) -> None:
    before = tree_digest(PKG)
    extra = tmp_path / "more-kinds"
    (extra / "tally").mkdir(parents=True)
    (extra / "tally" / "kind.toml").write_text(KIND_TOML, encoding="utf-8")
    (extra / "tally" / "plugin.py").write_text(PLUGIN, encoding="utf-8")

    registry = Registry([REFERENCE_KINDS, extra])
    assert registry.refused == [] and "tally" in registry.names() and "quick_answer" in registry.names()
    rt = Runtime(Store(tmp_path / "state.db"), registry, standin_ports(tmp_path / "standins.db"), tmp_path)
    task_id = intake.submit(
        rt.store,
        registry,
        kind="tally",
        inputs={"words": "one two three"},
        routine_id="r",
        reply_to="someone",
        now=rt.now(),
    )
    assert _run_to_end(rt, task_id) == "finished"

    acts = rt.store.conn.execute("SELECT verb, state, payload_json FROM effects WHERE act = 'act'").fetchall()
    assert [(a[0], a[1], json.loads(a[2])) for a in acts] == [("post_tally", "confirmed", {"count": 3})]
    told = [r[0] for r in rt.store.conn.execute("SELECT verb FROM effects WHERE act = 'tell' ORDER BY id")]
    assert told == ["got_it", "here_it_is"]
    rt.store.close()
    assert tree_digest(PKG) == before
