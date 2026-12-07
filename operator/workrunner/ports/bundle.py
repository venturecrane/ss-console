"""Every port the runner is given, as one bundle.

It lives with the ports, not in core, so a stand-in kit can build one without reaching into core.
"""

from __future__ import annotations

from dataclasses import dataclass

from workrunner.ports.approver import Approver
from workrunner.ports.client import ClientAnswers
from workrunner.ports.clock import Clock
from workrunner.ports.doorway import Doorway
from workrunner.ports.helper import Helper
from workrunner.ports.level import LevelPort
from workrunner.ports.library import LibraryPort
from workrunner.ports.model import Model
from workrunner.ports.responder import Responder
from workrunner.ports.worker import Worker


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
