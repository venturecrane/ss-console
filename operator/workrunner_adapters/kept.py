"""How a model adapter reads a kept file named in a request: the frame's own checked reader, never a glob.

A request carries only kept-file references (D26). An adapter that must show a
page to its model reads the bytes here, outside the loop, for the job the call
belongs to; the job id is the first field of the call's idem key.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from workrunner.core.kept import read_kept
from workrunner.core.spend import parse_call_idem_key

# (the call's idem key, a kept-file reference) -> the bytes. Refuses another job's reference.
KeptReader = Callable[[str, dict[str, Any]], bytes]


def kept_reader(state_dir: Path) -> KeptReader:
    def read(idem_key: str, ref: dict[str, Any]) -> bytes:
        return read_kept(state_dir, parse_call_idem_key(idem_key)[0], ref)

    return read
