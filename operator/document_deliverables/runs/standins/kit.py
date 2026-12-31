"""Every stand-in wired into one Ports, on one stand-in file. Used by the harness and the command line."""

from __future__ import annotations

from pathlib import Path

from document_deliverables.runs.ports.bundle import Ports
from document_deliverables.runs.ports.clock import Clock
from document_deliverables.runs.standins.clock import ManualClock
from document_deliverables.runs.standins.doorway import StandinDoorway
from document_deliverables.runs.standins.level import FixedLevel
from document_deliverables.runs.standins.library import StandinLibrary
from document_deliverables.runs.standins.model import StandinModel
from document_deliverables.runs.standins.people import StandinApprover, StandinClient, StandinHelper
from document_deliverables.runs.standins.responder import FileResponder
from document_deliverables.runs.standins.worker import StandinWorker

DEFAULT_CALL_MICROS = 100_000


def standin_ports(
    db: Path,
    *,
    level: str = "handles",
    receiver_lookup: bool = True,
    receiver_fault: str = "none",
    call_micros: int = DEFAULT_CALL_MICROS,
    clock: Clock | None = None,
) -> Ports:
    return Ports(
        responder=FileResponder(db),
        model=StandinModel(db, price_micros=call_micros),
        doorway=StandinDoorway(db, lookup=receiver_lookup, fault=receiver_fault),
        library=StandinLibrary(db),
        level=FixedLevel(level),
        clock=clock if clock is not None else ManualClock(db),
        client=StandinClient(db),
        approver=StandinApprover(db),
        helper=StandinHelper(db),
        worker=StandinWorker(),
    )
