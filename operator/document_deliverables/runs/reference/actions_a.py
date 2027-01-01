"""Script actions builder A fills: the client's system changing under a task."""

from __future__ import annotations

from typing import TYPE_CHECKING

from document_deliverables.runs.reference.scenarios import schema

if TYPE_CHECKING:
    from document_deliverables.runs.reference.harness import Driver


def source_changed(driver: Driver, action: schema.SourceChanged, index: int) -> None:
    """Add ``action.add_records`` to the doorway stand-in's records (target ``harness.SOURCE_TARGET``)."""
    # At call time the harness is loaded already; importing it at the top would be circular.
    from document_deliverables.runs.reference.harness import SOURCE_TARGET
    from document_deliverables.runs.standins.doorway import StandinDoorway

    doorway = driver.ports.doorway
    if not isinstance(doorway, StandinDoorway):
        raise TypeError("the harness changes the stand-in's records")
    doorway.seed_records(SOURCE_TARGET, action.add_records)
