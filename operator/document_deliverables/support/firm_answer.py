"""A task's open question answered through the runner's own signal, and this workspace's switches as read.

``signal`` records an answer to the question a waiting task has open (document_deliverables/runs/core/signals.py ``answer``), applied
at the runner's next tick: the firm's library holding what was asked for (chron_waits.py ``answer_wait``).
``workrunner_settings`` and ``workrunner_switch`` read this workspace's own
``workrunner`` entry in ops-machine/workspaces.json.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from document_deliverables.runs.core import signals, store
from document_deliverables.runs.standins.clock import SystemClock


def workrunner_settings(repo: Path, seat_app: str) -> dict[str, Any]:
    """This workspace's ``workrunner`` entry in workspaces.json; {} when absent or unreadable."""
    try:
        doc = json.loads((repo / "operator" / "ops-machine" / "workspaces.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    for entry in (doc.get("workspaces") or {}).values() if isinstance(doc, dict) else ():
        if isinstance(entry, dict) and entry.get("seat_app") == seat_app:
            got = entry.get("workrunner")
            return got if isinstance(got, dict) else {}
    return {}


def workrunner_switch(repo: Path, seat_app: str, name: str) -> bool:
    """One of this workspace's switches: its entry in workspaces.json carries ``workrunner.<name>: true``;
    absent, false or unreadable is off."""
    return workrunner_settings(repo, seat_app).get(name) is True


def signal(
    home: Path,
    task_id: str,
    open_wait: tuple[int, int, str, float],
    value: str,
    *,
    source: str,
    state_dir: Path | None = None,
) -> None:
    """The open question answered through the runner's own signal; applied at its next tick."""
    runner_task, wait_id, code, _ = open_wait
    st = store.Store((state_dir or home / "state") / "state.db")
    try:
        signals.receive(
            st,
            task_id=runner_task,
            idem_key=f"seat:{task_id}:{source}:{wait_id}",  # a repeat is recorded a duplicate by the runner
            payload={"type": "answer", "code": code, "value": value, "wait": wait_id},
            now=SystemClock().now(),
        )
    finally:
        st.conn.close()


__all__ = ["signal", "workrunner_settings", "workrunner_switch"]
