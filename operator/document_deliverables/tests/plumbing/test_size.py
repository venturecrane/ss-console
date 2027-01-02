"""The hard limits on the size of the Coordinator and what it calls: small enough to be read whole. The folders beside it
have none here: what a measured recipe runs on and its calls to the seat, the tools a request is worked with, the pickup,
and what a seat is shipped. A file that only points at where it moved is no code; its home is counted."""

from __future__ import annotations

from pathlib import Path

SYSTEM = Path(__file__).resolve().parents[2]
#: Never raised.
MODULE_LINES, ALL_LINES = 300, 4000
BESIDE = ("tests", "runs", "support", "pickup", "seat/calls", "seat/wire")
#: A pointer is this short and has what a type checker reads beside it (bin/tests/test_moved_pointers.py holds its form).
POINTER_BYTES = 600


def _lines(path: Path) -> int:
    return len(path.read_text(encoding="utf-8").splitlines())


def _code() -> list[Path]:
    ours = [p for p in SYSTEM.rglob("*.py") if not any(p.is_relative_to(SYSTEM / folder) for folder in BESIDE)]
    return sorted(p for p in ours if not (p.with_suffix(".pyi").is_file() and p.stat().st_size <= POINTER_BYTES))


def test_no_module_is_over_its_limit() -> None:
    over = {p.name: _lines(p) for p in _code() if _lines(p) > MODULE_LINES}
    assert over == {}


def test_the_whole_system_is_under_its_limit() -> None:
    sizes = {str(p.relative_to(SYSTEM)): _lines(p) for p in _code()}
    assert len(sizes) > 10
    assert sum(sizes.values()) <= ALL_LINES, sizes
