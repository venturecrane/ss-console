"""The check of one attempt, as a program of its own: it runs the flow until the flow has ended, looking again every
:data:`limits.CHECK_EVERY_S` while a reader works. It is one process from the first look to the last, so what code made
of a large matter's pages is made once. How it ended is in ``control/``, where the tick reads it.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

from control import flow
from control.workspace import home as hm
from control.workspace import limits, wiring


def run(setup: wiring.Setup, home: Path, attempt: str) -> flow.Ending:
    row: dict[str, Any] = hm.read_json(home / "row.json") or {}
    ports, parts = setup.ports_for(home), setup.parts_for(row)

    def look() -> flow.Ending:
        return flow.run(home, ports, setup.limits, attempt=attempt, row=row, parts=parts)

    while (got := look()).ending == flow.WAITING:
        setup.ports.clock.advance(limits.CHECK_EVERY_S)
    return got


def main() -> int:
    setup = wiring.live()
    if setup is None:
        return 1
    run(setup, Path(sys.argv[1]), sys.argv[2])
    return 0


if __name__ == "__main__":
    sys.exit(main())

__all__ = ["run"]
