"""The hard limits on the size of the Coordinator and what it calls: small enough to be read whole. The folders
beside it have none here: what a measured recipe runs on, the tools a request is worked with, the pickup, the reading
 of a matter's files, the Library's keeper, the calls to the seat with what a seat is shipped of them, the table of
 cost limits, shipped there too, the agent program a measured run starts, and the driver of a seat's queued task."""

from __future__ import annotations

import ast
from pathlib import Path

SYSTEM = Path(__file__).resolve().parents[2]
#: Never raised.
MODULE_LINES, ALL_LINES = 300, 4000
BESIDE = (
    "tests",
    "runs",
    "support",
    "pickup",
    "coordinator/limit",
    "library/by_hand",
    "library/keeper",
    "matter_file/papers",
    "matter_file/paid",
    "matter_file/stages",
    "seat/calls",
    "seat/wire",
    "worker",
    "coordinator/seat_task.py",
)


def _lines(path: Path) -> int:
    return len(path.read_text(encoding="utf-8").splitlines())


def _leads_elsewhere(path: Path) -> bool:
    """A pointer is the one module whose last statement is an ``if __name__`` with an ``else``."""
    body = ast.parse(path.read_text(encoding="utf-8")).body
    return bool(body) and isinstance(body[-1], ast.If) and bool(body[-1].orelse)


def _code() -> list[Path]:
    """Every module but those of a folder beside it, and the pointers moved ones leave (bin/tests/test_moved_pointers.py)."""
    beside = tuple(f"{name}/" for name in BESIDE)
    inside = ((p, f"{p.relative_to(SYSTEM).as_posix()}/") for p in SYSTEM.rglob("*.py"))
    own = (p for p, name in inside if not name.startswith(beside))
    return sorted(p for p in own if not _leads_elsewhere(p))


def test_no_module_is_over_its_limit() -> None:
    over = {p.name: _lines(p) for p in _code() if _lines(p) > MODULE_LINES}
    assert over == {}


def test_the_whole_system_is_under_its_limit() -> None:
    sizes = {str(p.relative_to(SYSTEM)): _lines(p) for p in _code()}
    assert len(sizes) > 10
    assert sum(sizes.values()) <= ALL_LINES, sizes
