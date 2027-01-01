"""The task child the release-pause process test runs (``test_release_drain_process.py``).

It is the host matrix child (``host_matrix_child.py``): the REAL ``tasks.__main__``
with the kind's own subcommand arms the real stop checkpoints, maps the real
``StopRequested`` to exit 76 and writes the real verdict. Only the work before
the verdict is this walk: four stages, two of them paid. A paid call is a line
in ``calls.jsonl`` (no model is called, nothing costs); a stage done is saved
in the task dir, and a later attempt skips it, the way the kinds' own state
files do. The real checkpoint (``stop_request.check``) runs before each stage,
where the chronology driver and the drafting run check (medchron/driver.py,
drafting/run.py ``_stage``).

The test steers one pause through ``<run dir>/drain-control/mode.json``:
``{"at": "boundary"|"inflight", "stage": "<stage>"}``. At that point the child
writes ``<at>-<stage>`` and waits for ``go`` (the test writes it once the kind of work
has asked the task to pause). ``boundary`` waits after the stage is saved;
``inflight`` waits inside the paid call, which then completes and is saved.
Once ``go`` exists the walk never waits again (a resumed attempt runs through).
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import host_matrix_child as hm

STAGES = ("pull", "read", "compose", "file")
PAID = frozenset({"read", "compose"})
WAIT_SECONDS = 30.0


def _control(task_dir: Path) -> Path:
    return task_dir.parent.parent / "drain-control"


def _hold(ctl: Path, at: str, stage: str) -> None:
    try:
        mode = json.loads((ctl / "mode.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    if (ctl / "go").exists() or mode.get("at") != at or mode.get("stage") != stage:
        return
    (ctl / f"{at}-{stage}").write_text("1")
    end = time.monotonic() + WAIT_SECONDS
    while not (ctl / "go").exists():
        if time.monotonic() > end:
            raise SystemExit(9)
        time.sleep(0.05)


def walk(task_dir: Path, work_kind: str) -> None:
    from tasks import stop_request

    ctl = _control(task_dir)
    ctl.mkdir(exist_ok=True)
    saved = task_dir / "walk.json"
    done = json.loads(saved.read_text(encoding="utf-8")) if saved.exists() else []
    for stage in STAGES:
        if stage in done:
            continue
        stop_request.check(stage)
        if stage in PAID:
            _hold(ctl, "inflight", stage)
            with (ctl / "calls.jsonl").open("a", encoding="utf-8") as fh:
                fh.write(json.dumps({"work_kind": work_kind, "stage": stage}) + "\n")
        done.append(stage)
        saved.write_text(json.dumps(done), encoding="utf-8")
        _hold(ctl, "boundary", stage)


if __name__ == "__main__":
    hm._before = walk
    sys.exit(hm.main())
