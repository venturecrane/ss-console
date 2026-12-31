"""The hard limits on the size of the Coordinator and what it calls: small enough to be read whole. The three folders
beside it have none here: what a measured recipe runs on, the tools a request is worked with, and the pickup."""

from __future__ import annotations

from pathlib import Path

SYSTEM = Path(__file__).resolve().parents[2]
#: Never raised.
MODULE_LINES, ALL_LINES = 300, 4000
BESIDE = ("tests", "runs", "support", "pickup")


def _lines(path: Path) -> int:
    return len(path.read_text(encoding="utf-8").splitlines())


def _code() -> list[Path]:
    return sorted(p for p in SYSTEM.rglob("*.py") if p.relative_to(SYSTEM).parts[0] not in BESIDE)


def test_no_module_is_over_its_limit() -> None:
    over = {p.name: _lines(p) for p in _code() if _lines(p) > MODULE_LINES}
    assert over == {}


def test_the_whole_system_is_under_its_limit() -> None:
    sizes = {str(p.relative_to(SYSTEM)): _lines(p) for p in _code()}
    assert len(sizes) > 10
    assert sum(sizes.values()) <= ALL_LINES, sizes
