"""Shared test helpers. Every test gets its own tmp_path for the runner's file, the stand-ins' file and the lock."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from document_deliverables.runs.core import intake, store
from document_deliverables.runs.core.registry import Registry
from document_deliverables.runs.core.runtime import Claim, Runtime
from document_deliverables.runs.core.store import Store
from document_deliverables.runs.standins.kit import standin_ports

KINDS = Path(__file__).resolve().parents[1] / "reference" / "kinds"
OPERATOR = Path(__file__).resolve().parents[3]


def make_runtime(
    state_dir: Path, *, level: str = "handles", receiver_lookup: bool = True, receiver_fault: str = "none"
) -> Runtime:
    kinds = state_dir / "kinds"
    if not kinds.exists():
        shutil.copytree(KINDS, kinds, ignore=shutil.ignore_patterns("__pycache__"))
    ports = standin_ports(
        state_dir / "standins.db", level=level, receiver_lookup=receiver_lookup, receiver_fault=receiver_fault
    )
    return Runtime(Store(state_dir / "state.db"), Registry([kinds]), ports, state_dir)


def submit(rt: Runtime, kind: str, inputs: dict[str, Any], *, reply_to: str | None = None, **kw: Any) -> int:
    return intake.submit(
        rt.store, rt.registry, kind=kind, inputs=inputs, routine_id="r", reply_to=reply_to, now=rt.now(), **kw
    )


def claim(rt: Runtime, task_id: int, *, cursor: str | None = None) -> Claim:
    """Claim a task by hand, optionally placing its cursor at a step first."""
    found = rt.registry.get(str(store.task(rt.store.conn, task_id)["kind"]))
    assert found is not None
    with rt.store.tx() as conn:
        if cursor is not None:
            conn.execute("UPDATE jobs SET cursor_step = ? WHERE id = ?", (cursor, task_id))
        epoch = store.transition(conn, task_id, "running", "claimed", now=rt.now(), bump_epoch=True)
    generation = int(store.task(rt.store.conn, task_id)["generation"])
    return Claim(task_id, epoch, generation, found.decl, found.dir)


def write_kind(kinds: Path, name: str, toml: str, plugin: str) -> None:
    (kinds / name).mkdir()
    (kinds / name / "kind.toml").write_text(toml)
    (kinds / name / "plugin.py").write_text(plugin)
