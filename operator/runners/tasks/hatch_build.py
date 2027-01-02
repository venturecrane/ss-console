"""The wheel of the task runner also carries what a seat is shipped of ``document_deliverables`` and ``packs``, from the two
folders beside ``runners`` in the tree it is built from (``seat_shipped.py`` works out which files).

An editable install carries none: a workspace reads both from its checkout, which its programs put on the path
(``ops-machine/run``)."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

from hatchling.builders.hooks.plugin.interface import BuildHookInterface


class SeatShipped(BuildHookInterface):
    def initialize(self, version: str, build_data: dict[str, Any]) -> None:
        if version == "editable":
            return
        sys.path.insert(0, self.root)
        try:
            import seat_shipped
        finally:
            sys.path.remove(self.root)
        operator = Path(self.root).resolve().parents[1]
        seat = seat_shipped.walk(operator)
        if seat.missing:
            raise RuntimeError(f"the wheel would import what it does not hold, from {operator}: {sorted(seat.missing)}")
        build_data["force_include"].update({str(operator / name): name for name in seat.files})
