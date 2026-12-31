"""Every port the runner is given, as one bundle.

It lives with the ports, not in core, so a stand-in kit can build one without reaching into core.
"""

from __future__ import annotations

from dataclasses import dataclass

from document_deliverables.runs.ports.approver import Approver
from document_deliverables.runs.ports.client import ClientAnswers
from document_deliverables.runs.ports.clock import Clock
from document_deliverables.runs.ports.doorway import Doorway
from document_deliverables.runs.ports.helper import Helper
from document_deliverables.runs.ports.level import LevelPort
from document_deliverables.runs.ports.library import LibraryPort
from document_deliverables.runs.ports.model import Model
from document_deliverables.runs.ports.responder import Responder
from document_deliverables.runs.ports.worker import Worker


@dataclass
class Ports:
    responder: Responder
    model: Model
    doorway: Doorway
    library: LibraryPort
    level: LevelPort
    clock: Clock
    client: ClientAnswers
    approver: Approver
    helper: Helper
    worker: Worker
