"""A code step keeps and reads back a file up to the work file's ceiling; it crosses the pipe in pieces.

The end-to-end case runs the runner in a child process on a made-up kind whose one code step keeps a
file larger than one piece and reads it back. The runner-side cases call the Ctx handlers directly.
"""

from __future__ import annotations

import base64
import json
import secrets
import subprocess
import sys
from pathlib import Path

import pytest

from document_deliverables.runs.core import kept, steps
from document_deliverables.runs.core.runtime import CtxRefused, Runtime, StepRun
from document_deliverables.runs.ports.kept import MAX_KEPT_BYTES, MAX_WORK_FILE_BYTES, PIECE_BYTES
from document_deliverables.runs.tests._support import claim, submit

OPERATOR = Path(__file__).resolve().parents[3]

KIND = """\
kind = "big_keep"
version = 1
plugin = "plugin.py"
max_attempts = 1
retry_backoff_s = 0
[cost]
cap_micros = 1000
[[step]]
id = "make"
mode = "code"
timeout_s = 60
"""

PLUGIN = """\
import hashlib
from document_deliverables.runs.api import CheckVerdict, Done

def run_step(step_id, ctx):
    data = bytes(range(256)) * (SIZE // 256) + b"tail"
    ref = ctx.keep("exhibits.pdf", data)
    back = ctx.kept(ref)
    return Done({"size": ref["size"], "same": back == data, "sha": ref["sha256"] == hashlib.sha256(data).hexdigest()})

def check_step(step_id, ctx, result):
    return CheckVerdict(ok=True)
"""

RUN = """\
import json, sys, time
from pathlib import Path
from document_deliverables.runs.core import intake, store
from document_deliverables.runs.core.registry import Registry
from document_deliverables.runs.core.runner import Runner
from document_deliverables.runs.core.runtime import Runtime
from document_deliverables.runs.standins.clock import SystemClock
from document_deliverables.runs.standins.kit import standin_ports

tmp = Path(sys.argv[1])
st = store.Store(tmp / "state.db")
registry = Registry([tmp / "kinds"])
intake.submit(st, registry, kind="big_keep", inputs={}, routine_id="r", reply_to=None, now=SystemClock().now())
runner = Runner(Runtime(st, registry, standin_ports(tmp / "standins.db", clock=SystemClock()), tmp), slots=1)
runner.start()
end = time.monotonic() + 60
while time.monotonic() < end and str(store.task(st.conn, 1)["state"]) in ("queued", "running"):
    runner.tick()
    if runner.sessions:
        runner.wait_io(0.05)
runner.close()
row = st.conn.execute("SELECT result_json FROM step_results WHERE job_id = 1").fetchone()
print(json.dumps({"state": str(store.task(st.conn, 1)["state"]), "result": json.loads(row[0]) if row else None}))
"""


def test_a_code_step_may_keep_what_a_work_run_may_leave() -> None:
    assert MAX_KEPT_BYTES == MAX_WORK_FILE_BYTES
    assert PIECE_BYTES < MAX_KEPT_BYTES


def test_a_code_step_keeps_and_reads_back_a_file_larger_than_one_piece(tmp_path: Path) -> None:
    size = 2 * PIECE_BYTES + 1000 * 256  # three pieces, the last one short
    (tmp_path / "kinds" / "big_keep").mkdir(parents=True)
    (tmp_path / "kinds" / "big_keep" / "kind.toml").write_text(KIND)
    (tmp_path / "kinds" / "big_keep" / "plugin.py").write_text(f"SIZE = {size}\n" + PLUGIN)
    done = subprocess.run(  # noqa: S603 - argv is the interpreter and a literal script; no shell
        [sys.executable, "-c", RUN, str(tmp_path)],
        cwd=OPERATOR,
        env={"PYTHONPATH": str(OPERATOR)},
        capture_output=True,
        text=True,
        check=False,
    )
    out = json.loads(done.stdout.strip().splitlines()[-1])
    assert out == {"state": "finished", "result": {"size": size + 4, "same": True, "sha": True}}, done.stderr
    task_dir = tmp_path / "kept" / "1"
    assert [p.stat().st_size for p in task_dir.iterdir()] == [size + 4]  # no part left beside it


def _run(rt: Runtime) -> StepRun:
    task = submit(rt, "lookup", {"wanted": "w", "turns": ["finish"], "note": "n"})
    return steps.begin_attempt(rt, claim(rt, task), "survey")


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def test_a_single_message_over_one_piece_is_refused(rt: Runtime) -> None:
    with pytest.raises(CtxRefused, match="one piece"):
        kept.ctx_keep(rt, _run(rt), "a.bin", _b64(b"x" * (PIECE_BYTES + 1)))


def test_pieces_out_of_order_are_refused_and_leave_no_part(rt: Runtime) -> None:
    run, part = _run(rt), secrets.token_hex(16)
    assert kept.ctx_keep_piece(rt, run, part, 0, _b64(b"abc")) == 3
    with pytest.raises(CtxRefused, match="in order"):
        kept.ctx_keep_piece(rt, run, part, 5, _b64(b"def"))
    with pytest.raises(CtxRefused, match="in order"):
        kept.ctx_keep(rt, run, "a.bin", _b64(b"def"), part, 7)
    assert list((rt.state_dir / "kept" / str(run.task_id)).iterdir()) == []
    with pytest.raises(CtxRefused, match="in order"):  # a later piece of a part never begun
        kept.ctx_keep_piece(rt, run, secrets.token_hex(16), 3, _b64(b"x"))
    with pytest.raises(CtxRefused, match="32 hex"):
        kept.ctx_keep_piece(rt, run, "../escape", 0, _b64(b"x"))


def test_a_keep_past_the_ceiling_is_refused_with_the_ceiling_named(
    rt: Runtime, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(kept, "MAX_KEPT_BYTES", 5)
    run, part = _run(rt), secrets.token_hex(16)
    kept.ctx_keep_piece(rt, run, part, 0, _b64(b"abc"))
    with pytest.raises(CtxRefused, match="a kept file is at most 5 bytes"):
        kept.ctx_keep(rt, run, "a.bin", _b64(b"def"), part, 3)
    assert list((rt.state_dir / "kept" / str(run.task_id)).iterdir()) == []


def test_a_piece_read_is_refused_for_another_task_and_for_a_changed_size(rt: Runtime) -> None:
    mine, other, part = _run(rt), _run(rt), secrets.token_hex(16)
    kept.ctx_keep_piece(rt, mine, part, 0, _b64(b"abc"))
    ref = kept.ctx_keep(rt, mine, "a.bin", _b64(b"def"), part, 3)
    assert base64.b64decode(kept.ctx_kept(rt, mine, dict(ref), 2)) == b"cdef"
    with pytest.raises(CtxRefused, match="kept no file"):
        kept.ctx_kept(rt, other, dict(ref), 0)
    with pytest.raises(CtxRefused, match="no longer matches"):
        kept.ctx_kept(rt, mine, {**ref, "size": 7}, 0)


def test_keep_file_keeps_from_the_attempts_scratch_and_refuses_a_link_or_a_path(rt: Runtime, tmp_path: Path) -> None:
    run = _run(rt)
    folder = Path(kept.ctx_scratch(rt, run))
    (folder / "big.bin").write_bytes(b"made on disk")
    ref = kept.ctx_keep_file(rt, run, "exhibit.pdf", "big.bin")
    assert ref["size"] == 12 and base64.b64decode(kept.ctx_kept(rt, run, dict(ref))) == b"made on disk"

    outside = tmp_path / "secret.txt"
    outside.write_bytes(b"not the step's")
    (folder / "link.bin").symlink_to(outside)
    with pytest.raises(CtxRefused, match="could not be stored"):
        kept.ctx_keep_file(rt, run, "x", "link.bin")
    for name in ("../state.db", "", ".."):
        with pytest.raises(CtxRefused, match="scratch folder"):
            kept.ctx_keep_file(rt, run, "x", name)

    kept.drop_scratch(rt.state_dir, run.task_id)
    assert not folder.exists() and outside.exists()


def test_keep_file_refuses_a_file_over_the_ceiling_by_its_size(rt: Runtime, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(kept, "MAX_KEPT_BYTES", 5)
    run = _run(rt)
    (Path(kept.ctx_scratch(rt, run)) / "big.bin").write_bytes(b"123456")
    with pytest.raises(CtxRefused, match="a kept file is at most 5 bytes"):
        kept.ctx_keep_file(rt, run, "x", "big.bin")
    assert not (rt.state_dir / "kept" / str(run.task_id)).exists() or not any(
        (rt.state_dir / "kept" / str(run.task_id)).iterdir()
    )


def test_a_new_attempt_gets_an_empty_scratch_folder(rt: Runtime) -> None:
    first = _run(rt)
    (Path(kept.ctx_scratch(rt, first)) / "left.bin").write_bytes(b"x")
    second = steps.begin_attempt(rt, first.claim, "survey")
    assert list(Path(kept.ctx_scratch(rt, second)).iterdir()) == []
    assert [p.name for p in (rt.state_dir / "scratch" / str(first.task_id)).iterdir()] == [str(second.attempt_id)]
