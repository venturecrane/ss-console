"""The hard limits on the size of the eight components: small enough to be read whole."""

from __future__ import annotations

from pathlib import Path

EIGHT = Path(__file__).resolve().parents[2]
#: Never raised. The total holds the save and reply of their own beside the ones they replace, until those are deleted.
MODULE_LINES, ALL_LINES = 300, 4000


def _lines(path: Path) -> int:
    return len(path.read_text(encoding="utf-8").splitlines())


def _code() -> list[Path]:
    tests = EIGHT / "tests"
    return sorted(p for p in EIGHT.rglob("*.py") if tests not in p.parents)


def test_no_module_is_over_its_limit() -> None:
    over = {p.name: _lines(p) for p in _code() if _lines(p) > MODULE_LINES}
    assert over == {}


def test_the_whole_system_is_under_its_limit() -> None:
    sizes = {str(p.relative_to(EIGHT)): _lines(p) for p in _code()}
    assert len(sizes) > 10
    assert sum(sizes.values()) <= ALL_LINES, sizes
