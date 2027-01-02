"""The overlay's task-family path constants resolve to the values they always had.

The overlay reads its task-family paths from the generated ``shared.seat_layout``
(operator/contracts/seat-layout.yaml). Each row is a constant that was a
hand-written literal before the migration, with that literal: a regenerated
module or a wrong constant name changes a resolved value and fails here.
"""

from __future__ import annotations

import pytest
from core.caretaker import bundle as installer
from core.caretaker import bundle_manifest as manifest
from core.caretaker import firm_inputs as applier
from core.caretaker import fleet_facts

# (resolved value, the literal it replaced), captured before the migration.
from shared import record_store, work_kind_proofs

# (resolved value, the literal it replaced), captured before the migration.
GOLDEN: dict[str, tuple[object, object]] = {
    "fleet_facts.DEFAULT_WORK_KIND_RUN_DIR": (
        fleet_facts.DEFAULT_WORK_KIND_RUN_DIR,
        "/run/smd-tasks",
    ),
    "lane_proofs.DEFAULT_DIR": (work_kind_proofs.DEFAULT_DIR, "/run/smd-tasks"),
    "record_store.RESERVED_PREFIXES": (
        record_store.RESERVED_PREFIXES,
        (
            "/opt/data/profiles",
            "/opt/data/attachment-spool",
            "/opt/data/smokeball-extract-cache",
            "/opt/data/.smd",
            "/opt/data/medchron",
            "/opt/data/jobs",
            "/opt/data/tasks",
        ),
    ),
    "applier.DEFAULT_VALIDATOR_PYTHON": (
        applier.DEFAULT_VALIDATOR_PYTHON,
        "/opt/tasks/.venv/bin/python",
    ),
    "installer._LINK_ROOTS": (installer._LINK_ROOTS, ("/usr/", "/opt/tasks/", "/opt/connectors/")),
    "manifest.TASKS.mounts": (
        manifest.TASKS.mounts,
        (("tasks", "/opt/tasks"), ("connectors/smokeball", "/opt/connectors/smokeball")),
    ),
}


@pytest.mark.parametrize("name", sorted(GOLDEN))
def test_a_constant_resolves_to_its_old_literal(name: str) -> None:
    value, literal = GOLDEN[name]
    assert value == literal
    assert type(value) is type(literal)
