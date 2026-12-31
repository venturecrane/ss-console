"""The task runner's seat-path defaults resolve to the values they always had.

The runner reads its tasks-family paths from the generated ``tasks.seat_layout``
(operator/contracts/seat-layout.yaml). Each row below is a default that was a
hand-written literal before the migration, with that literal: a regenerated
module or a wrong constant name changes a resolved value and fails here.
"""

from __future__ import annotations

from dataclasses import fields
from pathlib import Path
from typing import Any

import pytest

from tasks import arrivals, daemon, work_kind_proof_cli
from tasks.demand_work_kind import DemandWorkKind
from tasks.drafting_work_kind import DraftingWorkKind
from tasks import textcache
from tasks.litigation import manifest as litigation_manifest
from tasks.litigation_work_kind import LitigationWorkKind
from tasks.negotiation_work_kind import NegotiationWorkKind

# (resolved value, the literal it replaced), captured before the migration.
CONSTANTS = {
    "arrivals.DEFAULT_DATA_DIR": (arrivals.DEFAULT_DATA_DIR, "/opt/data/tasks"),
    "litigation.manifest.DEFAULT_DATA_DIR": (litigation_manifest.DEFAULT_DATA_DIR, "/opt/data/tasks"),
    "textcache.DEFAULT_DATA_DIR": (textcache.DEFAULT_DATA_DIR, "/opt/data/tasks"),
    "daemon.DEFAULT_RUN_DIR": (daemon.DEFAULT_RUN_DIR, "/run/smd-tasks"),
    "daemon.RUNNER_BIN": (daemon.RUNNER_BIN, "/opt/tasks/.venv/bin/tasks"),
    "work_kind_proof_cli.DEFAULT_RUN_DIR": (work_kind_proof_cli.DEFAULT_RUN_DIR, "/run/smd-tasks"),
}

# (kind class, the queue_dir default it replaced).
QUEUES: dict[str, tuple[Any, str]] = {
    "DemandWorkKind": (DemandWorkKind, "/run/smd-tasks/demand-queue"),
    "DraftingWorkKind": (DraftingWorkKind, "/run/smd-tasks/drafting-queue"),
    "LitigationWorkKind": (LitigationWorkKind, "/run/smd-tasks/litigation-queue"),
    "NegotiationWorkKind": (NegotiationWorkKind, "/run/smd-tasks/negotiation-queue"),
}


@pytest.mark.parametrize("name", sorted(CONSTANTS))
def test_a_constant_resolves_to_its_old_literal(name: str) -> None:
    value, literal = CONSTANTS[name]
    assert value == literal
    assert type(value) is str


@pytest.mark.parametrize("name", sorted(QUEUES))
def test_a_work_kind_queue_default_resolves_to_its_old_literal(name: str) -> None:
    work_kind, literal = QUEUES[name]
    (queue,) = [f for f in fields(work_kind) if f.name == "queue_dir"]
    assert queue.default_factory() == Path(literal)
