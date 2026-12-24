"""The hard limits on the size of the eight components: small enough to be read whole."""

from __future__ import annotations

from pathlib import Path

EIGHT = Path(__file__).resolve().parents[2]
#: The total is what the eight components were when they shipped: set once, never raised.
MODULE_LINES, ALL_LINES = 300, 3200


def _lines(path: Path) -> int:
    return len(path.read_text(encoding="utf-8").splitlines())


def _code() -> list[Path]:
    tests = EIGHT / "tests"
    return sorted(p for p in EIGHT.rglob("*.py") if tests not in p.parents)


def test_no_plumbing_module_and_no_agents_tool_is_over_its_limit() -> None:
    held = [p for p in _code() if p.parent.name == "plumbing" or p == EIGHT / "tool.py"]
    assert EIGHT / "plumbing" / "__init__.py" in held
    assert {p.name: _lines(p) for p in held if _lines(p) > MODULE_LINES} == {}


def test_the_whole_system_is_under_its_limit() -> None:
    sizes = {str(p.relative_to(EIGHT)): _lines(p) for p in _code()}
    assert "coordinator.py" in sizes and not [n for n in sizes if n.startswith("tests")]
    assert sum(sizes.values()) <= ALL_LINES, sizes
