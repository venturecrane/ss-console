"""Script actions builder C fills: drains, restarts on a new kind version, a removed kind, a planted defect.

``driver.kinds_dir`` is the row's private copy of the reference kinds, so a
change here never touches the real ones; ``driver.restart()`` closes the
runner and starts a fresh one on the same directory (D20).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from workrunner.reference.scenarios import schema

if TYPE_CHECKING:
    from workrunner.reference.harness import Driver


def plant_defect(driver: Driver, defect: str) -> None:
    """Before the runner starts: rewrite ``driver.kinds_dir / driver.row.kind / "kind.toml"`` with ``defect``."""
    raise NotImplementedError(f"builder C: actions_c.plant_defect ({defect})")


def drain(driver: Driver, action: schema.Drain, index: int) -> None:
    """Ask for a drain; the runner pauses the running step and stays down until RestartWithKindVersion (D20)."""
    raise NotImplementedError("builder C: actions_c.drain")


def restart_with_kind_version(driver: Driver, action: schema.RestartWithKindVersion, index: int) -> None:
    """Rewrite the row's kind to ``action.version`` (``resumes_from``, ``drops_steps``), then ``driver.restart()``."""
    raise NotImplementedError("builder C: actions_c.restart_with_kind_version")


def remove_kind(driver: Driver, action: schema.RemoveKind, index: int) -> None:
    """Remove the row's kind declaration from ``driver.kinds_dir`` and let the registry see it gone."""
    raise NotImplementedError("builder C: actions_c.remove_kind")
