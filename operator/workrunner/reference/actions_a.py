"""Script actions builder A fills: the client's system changing under a job."""

from __future__ import annotations

from typing import TYPE_CHECKING

from workrunner.reference.scenarios import schema

if TYPE_CHECKING:
    from workrunner.reference.harness import Driver


def source_changed(driver: Driver, action: schema.SourceChanged, index: int) -> None:
    """Add ``action.add_records`` to the doorway stand-in's records (target ``harness.SOURCE_TARGET``)."""
    raise NotImplementedError("builder A: actions_a.source_changed")
